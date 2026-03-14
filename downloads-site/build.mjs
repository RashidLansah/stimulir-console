import fs from 'node:fs/promises';
import path from 'node:path';

function parseArgs(argv) {
  const out = {};
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (!a.startsWith('--')) continue;
    const key = a.slice(2);
    const value = argv[i + 1];
    out[key] = value;
    i += 1;
  }
  return out;
}

function escapeHtml(input) {
  return String(input || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const exp = Math.min(Math.floor(Math.log(n) / Math.log(1024)), units.length - 1);
  const value = n / (1024 ** exp);
  const digits = exp === 0 ? 0 : value >= 100 ? 0 : value >= 10 ? 1 : 2;
  return `${value.toFixed(digits)} ${units[exp]}`;
}

function toIso(ts) {
  try {
    const d = new Date(ts);
    if (Number.isNaN(d.getTime())) return '';
    return d.toISOString();
  } catch {
    return '';
  }
}

function formatDate(ts) {
  const iso = toIso(ts);
  if (!iso) return 'Unknown';
  return iso.slice(0, 10);
}

function parseLatestMacPath(latestMacYml) {
  if (!latestMacYml) return '';
  const dmg = String(latestMacYml).match(/^\s*-\s*url:\s*(.+\.dmg)\s*$/mi);
  if (dmg) {
    return dmg[1].trim().replace(/^['"]|['"]$/g, '');
  }
  const m = String(latestMacYml).match(/^path:\s*(.+)\s*$/m);
  if (!m) return '';
  return m[1].trim().replace(/^['"]|['"]$/g, '');
}

function normalizeLatestMeta(input) {
  if (!input || typeof input !== 'object') return null;
  const key = String(input.key || input.Key || '').trim();
  const sizeRaw = input.size ?? input.Size ?? input.ContentLength ?? input.Content_Length;
  const lastModified = String(input.lastModified || input.LastModified || '').trim();
  const size = typeof sizeRaw === 'number' ? sizeRaw : Number(sizeRaw || 0);
  if (!key) return null;
  return {
    key,
    size: Number.isFinite(size) ? size : 0,
    lastModified,
  };
}

function pickLatestDmg(objects, preferredKey) {
  const dmgs = objects
    .filter((o) => typeof o.key === 'string' && o.key.toLowerCase().endsWith('.dmg'))
    .filter((o) => typeof o.size === 'number' && o.size > 0);

  if (preferredKey) {
    const match = dmgs.find((d) => d.key === preferredKey);
    if (match) return match;
  }

  dmgs.sort((a, b) => (b.lastModified || '').localeCompare(a.lastModified || '') || (b.size - a.size));
  return dmgs[0] || null;
}

function inferMacBuildFlavor(key) {
  const k = String(key || '').toLowerCase();
  if (!k) return 'macOS';
  if (k.includes('universal')) return 'Universal';
  if (k.includes('arm64') || k.includes('aarch64') || k.includes('apple')) return 'Apple Silicon';
  if (k.includes('x64') || k.includes('intel') || k.includes('amd64')) return 'Intel';
  return 'Universal';
}

function extractReleaseVersion(release) {
  const raw = String(release?.tag_name || release?.name || '').trim();
  if (!raw) return '';
  const match = raw.match(/v?\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?/);
  return match ? match[0].replace(/^v/, '') : raw.replace(/^v/, '');
}

function inferVariantId(key) {
  const flavor = inferMacBuildFlavor(key).toLowerCase();
  if (flavor === 'apple silicon') return 'apple-silicon';
  if (flavor === 'intel') return 'intel';
  return 'universal';
}

function variantTitle(variantId) {
  if (variantId === 'apple-silicon') return 'Apple Silicon';
  if (variantId === 'intel') return 'Intel';
  return 'Universal';
}

function variantBlurb(variantId) {
  if (variantId === 'apple-silicon') return 'Best for M-series Macs.';
  if (variantId === 'intel') return 'For Intel-based Macs.';
  return 'Runs across Apple Silicon and Intel.';
}

function variantOrder(variantId) {
  if (variantId === 'universal') return 0;
  if (variantId === 'apple-silicon') return 1;
  if (variantId === 'intel') return 2;
  return 9;
}

function isNewerObject(a, b) {
  const aDate = toIso(a?.lastModified || '');
  const bDate = toIso(b?.lastModified || '');
  if (aDate && bDate && aDate !== bDate) return aDate > bDate;
  return Number(a?.size || 0) >= Number(b?.size || 0);
}

function buildVariantObjects(objects, latestMeta) {
  const variants = new Map();
  const candidates = [
    ...objects.filter((o) => typeof o.key === 'string' && o.key.toLowerCase().endsWith('.dmg')),
    ...(latestMeta ? [latestMeta] : []),
  ].filter((candidate) => candidate && candidate.key);

  for (const candidate of candidates) {
    const variantId = inferVariantId(candidate.key);
    const existing = variants.get(variantId);
    if (!existing || isNewerObject(candidate, existing)) {
      variants.set(variantId, candidate);
    }
  }

  return Array.from(variants.entries())
    .map(([variantId, file]) => ({
      variantId,
      key: file.key,
      size: file.size,
      lastModified: file.lastModified,
      title: variantTitle(variantId),
      blurb: variantBlurb(variantId),
    }))
    .sort((a, b) => variantOrder(a.variantId) - variantOrder(b.variantId));
}

function buildHtml(params) {
  const { latestDmg, variants, release } = params;

  const preferredFlavor = latestDmg ? inferMacBuildFlavor(latestDmg.key) : 'Universal';
  const updatedAt = latestDmg?.lastModified ? formatDate(latestDmg.lastModified) : 'Unknown';
  const dmgHref = latestDmg ? escapeHtml(encodeURI(`/${latestDmg.key}`)) : '';
  const releaseVersion = extractReleaseVersion(release);
  const releaseVersionLabel = releaseVersion ? `v${releaseVersion}` : 'Version unavailable';
  const variantCards = variants.length > 0
    ? variants
        .map((variant) => {
          const isRecommended = latestDmg && variant.key === latestDmg.key;
          return `
            <article class="variant${isRecommended ? ' variant--recommended' : ''}">
              <div class="variant__top">
                <div>
                  <div class="variant__title">${escapeHtml(variant.title)}</div>
                  <div class="variant__blurb">${escapeHtml(variant.blurb)}</div>
                </div>
                ${isRecommended ? '<span class="variant__badge">Recommended</span>' : ''}
              </div>
              <div class="variant__meta">
                <span>${escapeHtml(formatBytes(variant.size))}</span>
                <span aria-hidden="true">&middot;</span>
                <span>Updated ${escapeHtml(formatDate(variant.lastModified))}</span>
              </div>
              <a class="variant__button" href="${escapeHtml(encodeURI(`/${variant.key}`))}" download>Download ${escapeHtml(variant.title)}</a>
            </article>`;
        })
        .join('')
    : `
      <article class="variant variant--empty">
        <div class="variant__title">No DMG available</div>
        <div class="variant__blurb">The release bucket does not currently expose a macOS build.</div>
      </article>`;

  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1" />
    <title>Stimulir Downloads</title>
    <meta name="description" content="Download the Stimulir Console desktop app for macOS." />
    <style>
      :root {
        --bg: #f6f3ee;
        --bg-strong: #efe7dc;
        --surface: rgba(255, 255, 255, 0.82);
        --surface-strong: rgba(255, 255, 255, 0.94);
        --ink: #101826;
        --muted: #5e6b7f;
        --line: rgba(16, 24, 38, 0.10);
        --line-strong: rgba(16, 24, 38, 0.16);
        --primary: #c9a07a;
        --primary-ink: #23170d;
        --shadow-soft: 0 18px 48px rgba(16, 24, 38, 0.08);
        --shadow-strong: 0 26px 72px rgba(16, 24, 38, 0.12);
        --radius-xl: 28px;
        --radius-lg: 22px;
        --radius-md: 16px;
      }
      * { box-sizing: border-box; }
      html, body { min-height: 100%; }
      body {
        margin: 0;
        color: var(--ink);
        font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        background:
          radial-gradient(1100px 520px at 15% 0%, rgba(201, 160, 122, 0.22), rgba(201, 160, 122, 0) 60%),
          radial-gradient(900px 500px at 100% 8%, rgba(255, 199, 125, 0.18), rgba(255, 199, 125, 0) 58%),
          linear-gradient(180deg, #faf7f2 0%, var(--bg) 48%, #f1ede7 100%);
      }
      a { color: inherit; text-decoration: none; }
      .page {
        max-width: 1180px;
        margin: 0 auto;
        padding: 28px 20px 72px;
      }
      .topbar {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        margin-bottom: 26px;
      }
      .brand {
        display: inline-flex;
        align-items: center;
        gap: 14px;
      }
      .brand__icon {
        width: 42px;
        height: 42px;
        border-radius: 14px;
        background: rgba(255,255,255,0.86);
        border: 1px solid rgba(16,24,38,0.06);
        box-shadow: 0 12px 28px rgba(16,24,38,0.08);
      }
      .brand__label {
        display: flex;
        flex-direction: column;
        gap: 2px;
      }
      .brand__name {
        font-size: 14px;
        font-weight: 800;
        letter-spacing: 0.08em;
        text-transform: uppercase;
      }
      .brand__sub {
        font-size: 13px;
        color: var(--muted);
      }
      .topbar__pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 11px 14px;
        border-radius: 999px;
        border: 1px solid var(--line);
        background: rgba(255,255,255,0.72);
        box-shadow: 0 8px 22px rgba(16,24,38,0.05);
        color: var(--muted);
        font-size: 13px;
      }
      .hero {
        position: relative;
        overflow: hidden;
        padding: 28px;
        border-radius: var(--radius-xl);
        border: 1px solid var(--line);
        background: linear-gradient(180deg, rgba(255,255,255,0.92), rgba(255,255,255,0.74));
        box-shadow: var(--shadow-strong);
      }
      .hero::before {
        content: "";
        position: absolute;
        inset: 0;
        background:
          radial-gradient(480px 240px at 0% 0%, rgba(201,160,122,0.18), transparent 75%),
          radial-gradient(420px 220px at 100% 0%, rgba(255,183,0,0.16), transparent 78%);
        pointer-events: none;
      }
      .hero__inner {
        position: relative;
        display: grid;
        grid-template-columns: minmax(0, 1.1fr) minmax(280px, 0.9fr);
        gap: 22px;
        align-items: stretch;
      }
      .hero__left {
        display: flex;
        gap: 22px;
        min-width: 0;
      }
      .hero__app {
        width: 112px;
        min-width: 112px;
        height: 112px;
        border-radius: 28px;
        background: var(--surface-strong);
        border: 1px solid rgba(16,24,38,0.08);
        display: flex;
        align-items: center;
        justify-content: center;
        box-shadow: 0 20px 44px rgba(16,24,38,0.10);
      }
      .hero__app img {
        width: 74px;
        height: 74px;
        object-fit: contain;
      }
      .eyebrow {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        padding: 7px 11px;
        border-radius: 999px;
        border: 1px solid rgba(16,24,38,0.08);
        background: rgba(255,255,255,0.78);
        color: var(--muted);
        font-size: 12px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.08em;
      }
      h1 {
        margin: 16px 0 0;
        font-size: clamp(36px, 6vw, 60px);
        line-height: 0.98;
        letter-spacing: -0.05em;
      }
      .hero__lede {
        max-width: 670px;
        margin: 16px 0 0;
        color: var(--muted);
        font-size: 17px;
        line-height: 1.55;
      }
      .hero__ctaRow {
        display: flex;
        flex-wrap: wrap;
        gap: 14px;
        align-items: center;
        margin-top: 22px;
      }
      .downloadButton {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 10px;
        min-height: 58px;
        padding: 0 22px;
        border-radius: 16px;
        border: 1px solid rgba(16,24,38,0.14);
        background: linear-gradient(180deg, #d9b18c 0%, var(--primary) 100%);
        box-shadow: 0 18px 34px rgba(201,160,122,0.34);
        color: var(--primary-ink);
        font-size: 16px;
        font-weight: 800;
        letter-spacing: -0.02em;
      }
      .downloadButton:hover { transform: translateY(-1px); filter: brightness(1.01); }
      .downloadButton--disabled {
        background: rgba(255,255,255,0.88);
        box-shadow: none;
        color: var(--muted);
        cursor: not-allowed;
      }
      .downloadMeta {
        color: var(--muted);
        font-size: 13px;
        line-height: 1.45;
      }
      .hero__facts {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 12px;
        margin-top: 20px;
      }
      .fact {
        padding: 14px;
        border-radius: 16px;
        border: 1px solid var(--line);
        background: rgba(255,255,255,0.70);
      }
      .fact__label {
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: var(--muted);
      }
      .fact__value {
        margin-top: 7px;
        font-size: 19px;
        font-weight: 800;
        letter-spacing: -0.03em;
      }
      .hero__right {
        display: flex;
      }
      .panel {
        width: 100%;
        padding: 20px;
        border-radius: 22px;
        border: 1px solid var(--line);
        background: rgba(247,243,236,0.86);
        box-shadow: inset 0 1px 0 rgba(255,255,255,0.7);
      }
      .panel__eyebrow {
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: var(--muted);
      }
      .panel__title {
        margin-top: 10px;
        font-size: 22px;
        font-weight: 800;
        letter-spacing: -0.04em;
      }
      .panel__list {
        margin: 16px 0 0;
        padding: 0;
        list-style: none;
        display: grid;
        gap: 12px;
      }
      .panel__item {
        padding: 12px 0;
        border-top: 1px solid rgba(16,24,38,0.08);
      }
      .panel__item:first-child { border-top: 0; padding-top: 0; }
      .panel__item strong {
        display: block;
        font-size: 14px;
        margin-bottom: 4px;
      }
      .panel__item span {
        color: var(--muted);
        font-size: 13px;
        line-height: 1.5;
      }
      .section {
        margin-top: 22px;
        padding: 22px;
        border-radius: var(--radius-xl);
        border: 1px solid var(--line);
        background: rgba(255,255,255,0.70);
        box-shadow: var(--shadow-soft);
      }
      .section__header {
        display: flex;
        align-items: end;
        justify-content: space-between;
        gap: 12px;
        margin-bottom: 16px;
      }
      .section__kicker {
        font-size: 12px;
        font-weight: 700;
        letter-spacing: 0.08em;
        text-transform: uppercase;
        color: var(--muted);
      }
      .section__title {
        margin: 6px 0 0;
        font-size: 30px;
        font-weight: 800;
        letter-spacing: -0.04em;
      }
      .section__blurb {
        color: var(--muted);
        font-size: 14px;
      }
      .variants {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 14px;
      }
      .variant {
        display: flex;
        flex-direction: column;
        gap: 14px;
        padding: 18px;
        border-radius: 20px;
        border: 1px solid var(--line);
        background: rgba(255,255,255,0.72);
        min-height: 220px;
      }
      .variant--recommended {
        border-color: rgba(201,160,122,0.48);
        background: linear-gradient(180deg, rgba(255,255,255,0.90), rgba(250,244,236,0.86));
        box-shadow: 0 14px 34px rgba(201,160,122,0.18);
      }
      .variant--empty {
        min-height: 0;
      }
      .variant__top {
        display: flex;
        align-items: start;
        justify-content: space-between;
        gap: 12px;
      }
      .variant__title {
        font-size: 22px;
        font-weight: 800;
        letter-spacing: -0.04em;
      }
      .variant__blurb {
        margin-top: 6px;
        color: var(--muted);
        font-size: 14px;
        line-height: 1.5;
      }
      .variant__badge {
        display: inline-flex;
        align-items: center;
        padding: 7px 10px;
        border-radius: 999px;
        background: rgba(201,160,122,0.16);
        color: #875f39;
        font-size: 11px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.08em;
        white-space: nowrap;
      }
      .variant__meta {
        display: inline-flex;
        flex-wrap: wrap;
        gap: 8px;
        color: var(--muted);
        font-size: 13px;
      }
      .variant__button {
        margin-top: auto;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        min-height: 48px;
        padding: 0 16px;
        border-radius: 14px;
        border: 1px solid var(--line-strong);
        background: var(--surface-strong);
        font-size: 14px;
        font-weight: 800;
        letter-spacing: -0.01em;
      }
      .variant__button:hover { border-color: rgba(201,160,122,0.45); }
      .notes {
        display: grid;
        grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 14px;
        margin-top: 18px;
      }
      .note {
        padding: 16px;
        border-radius: 18px;
        border: 1px solid var(--line);
        background: rgba(255,255,255,0.56);
      }
      .note strong {
        display: block;
        font-size: 14px;
        margin-bottom: 6px;
      }
      .note span {
        display: block;
        color: var(--muted);
        font-size: 13px;
        line-height: 1.5;
      }
      footer {
        margin-top: 18px;
        color: var(--muted);
        font-size: 12px;
      }
      @media (max-width: 1020px) {
        .hero__inner { grid-template-columns: 1fr; }
        .variants, .notes { grid-template-columns: 1fr; }
      }
      @media (max-width: 760px) {
        .page { padding: 18px 14px 44px; }
        .topbar { flex-direction: column; align-items: start; margin-bottom: 18px; }
        .hero { padding: 20px; }
        .hero__left { flex-direction: column; gap: 16px; }
        .hero__app { width: 88px; min-width: 88px; height: 88px; border-radius: 22px; }
        .hero__app img { width: 58px; height: 58px; }
        .hero__facts { grid-template-columns: 1fr; }
        .section { padding: 18px; }
        .section__title { font-size: 24px; }
      }
    </style>
  </head>
  <body>
    <div class="page">
      <header class="topbar">
        <div class="brand">
          <img class="brand__icon" src="/icon-128.png" alt="Stimulir" />
          <div class="brand__label">
            <div class="brand__name">Stimulir</div>
            <div class="brand__sub">Desktop downloads</div>
          </div>
        </div>
        <div class="topbar__pill">macOS desktop · ${escapeHtml(releaseVersionLabel)}</div>
      </header>

      <section class="hero">
        <div class="hero__inner">
          <div>
            <div class="hero__left">
              <div class="hero__app">
                <img src="/icon-128.png" alt="Stimulir app icon" />
              </div>
              <div>
                <div class="eyebrow">Stimulir Console</div>
                <h1>Download the desktop app.</h1>
                <p class="hero__lede">
                  Install Stimulir for macOS and run finance, engineering, and growth workflows from the desktop app without detouring through release pages.
                </p>
                <div class="hero__ctaRow">
                  ${latestDmg
                    ? `<a class="downloadButton" href="${dmgHref}" download>Download for macOS</a>`
                    : `<div class="downloadButton downloadButton--disabled">No macOS build available</div>`}
                  <div class="downloadMeta">
                    ${latestDmg
                      ? `${escapeHtml(releaseVersionLabel)} · ${escapeHtml(preferredFlavor)} build · ${escapeHtml(formatBytes(latestDmg.size))} · updated ${escapeHtml(updatedAt)}`
                      : 'Latest DMG is not available in the release bucket.'}
                  </div>
                </div>
                <div class="hero__facts">
                  <div class="fact">
                    <div class="fact__label">Version</div>
                    <div class="fact__value">${escapeHtml(releaseVersionLabel)}</div>
                  </div>
                  <div class="fact">
                    <div class="fact__label">Recommended build</div>
                    <div class="fact__value">${escapeHtml(preferredFlavor)}</div>
                  </div>
                  <div class="fact">
                    <div class="fact__label">Package</div>
                    <div class="fact__value">DMG</div>
                  </div>
                  <div class="fact">
                    <div class="fact__label">Updated</div>
                    <div class="fact__value">${escapeHtml(updatedAt)}</div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <aside class="hero__right">
            <div class="panel">
              <div class="panel__eyebrow">Install notes</div>
              <div class="panel__title">What to expect</div>
              <ul class="panel__list">
                <li class="panel__item">
                  <strong>Direct install</strong>
                  <span>Download the DMG, drag Stimulir into Applications, and launch from your Mac.</span>
                </li>
                <li class="panel__item">
                  <strong>One destination</strong>
                  <span>This page stays focused on the current app binary and the build you should install.</span>
                </li>
                <li class="panel__item">
                  <strong>Build choices</strong>
                  <span>Use Universal by default, or choose Apple Silicon or Intel below if you need a specific build.</span>
                </li>
              </ul>
            </div>
          </aside>
        </div>
      </section>

      <section class="section" aria-labelledby="available-builds">
        <div class="section__header">
          <div>
            <div class="section__kicker">Available builds</div>
            <h2 id="available-builds" class="section__title">Choose your macOS build</h2>
          </div>
          <div class="section__blurb">Default to Universal unless you need a hardware-specific download.</div>
        </div>
        <div class="variants">${variantCards}</div>
        <div class="notes">
          <div class="note">
            <strong>Universal first</strong>
            <span>The Universal build is the safest default and works across Apple Silicon and Intel Macs.</span>
          </div>
          <div class="note">
            <strong>Fresh binary only</strong>
            <span>Use this page for the current macOS installer without detouring through other product surfaces.</span>
          </div>
          <div class="note">
            <strong>Clean install path</strong>
            <span>The landing page stays intentionally narrow: choose a build, install the app, and launch it.</span>
          </div>
        </div>
      </section>

      <footer>
        Stimulir Console desktop downloads for macOS.
      </footer>
    </div>
  </body>
</html>`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const latestMacPath = args.latestMac;
  const latestMetaPath = args.latestMeta;
  const outPath = args.out;

  if (!outPath) {
    throw new Error('Usage: node downloads-site/build.mjs --out <index.html> [--latestMeta <latest-meta.json>] [--latestMac <latest-mac.yml>] [--objects <objects.json>]');
  }

  let objects = [];
  if (args.objects) {
    const rawObjects = JSON.parse(await fs.readFile(args.objects, 'utf8'));
    const contents = Array.isArray(rawObjects?.Contents) ? rawObjects.Contents : [];
    objects = contents.map((o) => ({
      key: String(o.Key || ''),
      size: typeof o.Size === 'number' ? o.Size : Number(o.Size || 0),
      lastModified: typeof o.LastModified === 'string' ? o.LastModified : '',
    })).filter((o) => o.key);
  }

  let latestMacYml = '';
  if (latestMacPath) {
    try {
      latestMacYml = await fs.readFile(latestMacPath, 'utf8');
    } catch {
      latestMacYml = '';
    }
  }

  let latestMeta = null;
  if (latestMetaPath) {
    try {
      latestMeta = normalizeLatestMeta(JSON.parse(await fs.readFile(latestMetaPath, 'utf8')));
    } catch {
      latestMeta = null;
    }
  }

  let release = null;
  if (args.release) {
    try {
      release = JSON.parse(await fs.readFile(args.release, 'utf8'));
    } catch {
      release = null;
    }
  }

  const preferredDmgKey = parseLatestMacPath(latestMacYml);
  const latestDmg = latestMeta || pickLatestDmg(objects, preferredDmgKey);
  const variants = buildVariantObjects(objects, latestMeta);

  const html = buildHtml({ latestDmg, variants, release });
  await fs.mkdir(path.dirname(outPath), { recursive: true });
  await fs.writeFile(outPath, html, 'utf8');
}

main().catch((err) => {
  // eslint-disable-next-line no-console
  console.error(err);
  process.exit(1);
});
