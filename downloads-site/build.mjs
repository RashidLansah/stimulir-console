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

function parseLatestMacPath(latestMacYml) {
  if (!latestMacYml) return '';
  const m = String(latestMacYml).match(/^path:\s*(.+)\s*$/m);
  if (!m) return '';
  return m[1].trim().replace(/^['"]|['"]$/g, '');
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

function buildHtml(params) {
  const {
    objects,
    latestDmg,
    release,
    repo,
  } = params;

  const releaseName = release?.name || release?.tag_name || '';
  const releaseUrl = release?.html_url || (repo ? `https://github.com/${repo}/releases` : '');
  const releaseBody = typeof release?.body === 'string' ? release.body.trim() : '';
  const releasePublishedAt = release?.published_at ? toIso(release.published_at) : '';

  const sorted = [...objects]
    .filter((o) => o.key && !o.key.endsWith('/'))
    .filter((o) => !['index.html', 'icon-128.png'].includes(o.key))
    .sort((a, b) => (b.lastModified || '').localeCompare(a.lastModified || ''));

  const filesRows = sorted.map((o) => {
    const key = escapeHtml(o.key);
    const size = escapeHtml(formatBytes(o.size));
    const lastModified = escapeHtml(o.lastModified ? toIso(o.lastModified) : '');
    const href = escapeHtml(encodeURI(`/${o.key}`));
    return `
      <a class="file" href="${href}">
        <div class="file__name">${key}</div>
        <div class="file__meta">${size}${lastModified ? ` &middot; ${lastModified.slice(0, 10)}` : ''}</div>
      </a>`;
  }).join('\n');

  const dmgCta = latestDmg
    ? `<a class="cta" href="${escapeHtml(encodeURI(`/${latestDmg.key}`))}" download>
        <span class="cta__label">Download for macOS</span>
        <span class="cta__meta">${escapeHtml(formatBytes(latestDmg.size))} &middot; ${escapeHtml(inferMacBuildFlavor(latestDmg.key))} DMG</span>
      </a>`
    : `<div class="cta cta--disabled">
        <span class="cta__label">Download for macOS</span>
        <span class="cta__meta">No DMG found in bucket</span>
      </div>`;

  const changelogBlock = releaseUrl
    ? `
      <section class="card" id="changelog">
        <div class="card__header">
          <h2>Changelog</h2>
          <a class="link" href="${escapeHtml(releaseUrl)}" target="_blank" rel="noreferrer">View all releases</a>
        </div>
        ${releaseName ? `<div class="release__title">${escapeHtml(releaseName)}</div>` : ''}
        ${releasePublishedAt ? `<div class="release__date">Published ${escapeHtml(releasePublishedAt.slice(0, 10))}</div>` : ''}
        ${releaseBody ? `<pre class="release__body">${escapeHtml(releaseBody.slice(0, 3000))}</pre>` : `<div class="release__empty">No release notes found.</div>`}
      </section>`
    : '';

  return `<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width,initial-scale=1" />
    <title>Stimulir Downloads</title>
    <meta name="description" content="Download the Stimulir Console desktop app for macOS." />
    <style>
      :root {
        --bg0: #fff7ed;
        --bg1: #fffaf5;
        --ink: #0f172a;
        --muted: #475569;
        --card: rgba(255,255,255,0.78);
        --card-border: rgba(15,23,42,0.10);
        --accent: #FFB700;
        --accent-ink: #1f2937;
        --shadow: 0 18px 44px rgba(15, 23, 42, 0.10);
        --radius: 18px;
      }
      * { box-sizing: border-box; }
      body {
        margin: 0;
        color: var(--ink);
        font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, Helvetica, Arial;
        background: radial-gradient(1000px 700px at 20% 10%, #ffe8c7 0%, rgba(255, 232, 199, 0) 55%),
                    radial-gradient(900px 640px at 85% 15%, #ffd89a 0%, rgba(255, 216, 154, 0) 60%),
                    linear-gradient(180deg, var(--bg0), var(--bg1));
        min-height: 100vh;
      }
      a { color: inherit; text-decoration: none; }
      .wrap {
        max-width: 1060px;
        margin: 0 auto;
        padding: 28px 18px 56px;
      }
      header {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        margin-bottom: 18px;
      }
      .brand {
        display: flex;
        align-items: center;
        gap: 12px;
        min-width: 0;
      }
      .brand img {
        width: 34px;
        height: 34px;
        border-radius: 10px;
        background: rgba(255,255,255,0.8);
        box-shadow: 0 6px 16px rgba(15,23,42,0.08);
      }
      .brand__text { min-width: 0; }
      .brand__name {
        font-weight: 800;
        letter-spacing: -0.02em;
        font-size: 14px;
        text-transform: uppercase;
      }
      .brand__sub {
        margin-top: 2px;
        font-size: 13px;
        color: var(--muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        border: 1px solid var(--card-border);
        padding: 9px 12px;
        border-radius: 999px;
        background: rgba(255,255,255,0.7);
        box-shadow: 0 8px 24px rgba(15,23,42,0.06);
        color: var(--muted);
        font-size: 13px;
      }
      .grid {
        display: grid;
        grid-template-columns: 1.15fr 0.85fr;
        gap: 16px;
        align-items: start;
      }
      @media (max-width: 920px) {
        .grid { grid-template-columns: 1fr; }
        header { flex-direction: column; align-items: flex-start; }
      }
      .hero {
        border: 1px solid var(--card-border);
        border-radius: var(--radius);
        background: var(--card);
        box-shadow: var(--shadow);
        padding: 18px;
        overflow: hidden;
        position: relative;
      }
      .hero:before {
        content: "";
        position: absolute;
        inset: -2px;
        background: linear-gradient(135deg, rgba(255,183,0,0.28), rgba(201,160,122,0.18), rgba(255,255,255,0));
        opacity: 0.9;
        filter: blur(24px);
        pointer-events: none;
      }
      .hero > * { position: relative; }
      h1 {
        margin: 0;
        font-size: 28px;
        letter-spacing: -0.03em;
        line-height: 1.15;
      }
      .lede {
        margin: 10px 0 0;
        color: var(--muted);
        font-size: 14px;
        line-height: 1.45;
      }
      .cta {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 14px;
        margin-top: 16px;
        padding: 14px 14px;
        border-radius: 16px;
        background: linear-gradient(180deg, #ffd466, var(--accent));
        border: 1px solid rgba(15,23,42,0.14);
        box-shadow: 0 18px 34px rgba(255, 183, 0, 0.22);
      }
      .cta:hover { filter: brightness(1.02); transform: translateY(-1px); }
      .cta__label { font-weight: 900; letter-spacing: -0.02em; }
      .cta__meta { font-size: 12px; color: rgba(31,41,55,0.75); white-space: nowrap; }
      .cta--disabled { background: rgba(255,255,255,0.65); box-shadow: none; }
      .cta--disabled .cta__meta { color: var(--muted); }
      .cards {
        display: grid;
        gap: 16px;
      }
      .card {
        border: 1px solid var(--card-border);
        border-radius: var(--radius);
        background: rgba(255,255,255,0.78);
        box-shadow: 0 10px 26px rgba(15, 23, 42, 0.07);
        padding: 16px;
      }
      .card__header {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 14px;
        margin-bottom: 10px;
      }
      h2 {
        margin: 0;
        font-size: 14px;
        letter-spacing: 0.01em;
        text-transform: uppercase;
        color: rgba(15,23,42,0.78);
      }
      .link { color: rgba(15,23,42,0.70); font-size: 13px; }
      .link:hover { text-decoration: underline; }
      .files {
        display: grid;
        gap: 10px;
      }
      .file {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
        gap: 12px;
        padding: 12px 12px;
        border-radius: 14px;
        border: 1px solid rgba(15,23,42,0.10);
        background: rgba(255,255,255,0.6);
      }
      .file:hover { border-color: rgba(15,23,42,0.18); background: rgba(255,255,255,0.72); }
      .file__name {
        font-weight: 700;
        font-size: 13px;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }
      .file__meta {
        font-size: 12px;
        color: var(--muted);
        white-space: nowrap;
      }
      .release__title {
        font-weight: 800;
        margin-bottom: 4px;
      }
      .release__date {
        font-size: 12px;
        color: var(--muted);
        margin-bottom: 10px;
      }
      .release__body {
        white-space: pre-wrap;
        word-break: break-word;
        font-size: 12px;
        line-height: 1.45;
        padding: 12px;
        border-radius: 14px;
        border: 1px solid rgba(15,23,42,0.10);
        background: rgba(255,255,255,0.64);
        margin: 0;
        max-height: 360px;
        overflow: auto;
      }
      .release__empty {
        font-size: 13px;
        color: var(--muted);
      }
      footer {
        margin-top: 18px;
        color: rgba(71,85,105,0.9);
        font-size: 12px;
      }
      footer a { text-decoration: underline; }
    </style>
  </head>
  <body>
    <div class="wrap">
      <header>
        <div class="brand">
          <img src="/icon-128.png" alt="Stimulir" />
          <div class="brand__text">
            <div class="brand__name">Stimulir</div>
            <div class="brand__sub">Console downloads</div>
          </div>
        </div>
        <div class="pill">
          <span>macOS desktop</span>
          <span aria-hidden="true">&middot;</span>
          <a class="link" href="#files">All files</a>
        </div>
      </header>

      <div class="grid">
        <section class="hero">
          <h1>Stimulir Console for macOS</h1>
          <p class="lede">
            Download the latest ${latestDmg ? escapeHtml(inferMacBuildFlavor(latestDmg.key)) : 'Universal'} build.
          </p>
          ${dmgCta}
          <footer>
            Having trouble? Grab the full list of builds, or check <a href="/latest-mac.yml">latest-mac.yml</a> for auto-update metadata.
          </footer>
        </section>

        <div class="cards">
          ${changelogBlock}
          <section class="card" id="files">
            <div class="card__header">
              <h2>All files</h2>
              ${repo ? `<a class="link" href="https://github.com/${escapeHtml(repo)}/releases" target="_blank" rel="noreferrer">GitHub Releases</a>` : ''}
            </div>
            <div class="files">${filesRows || '<div class="release__empty">No artifacts found.</div>'}</div>
          </section>
        </div>
      </div>
    </div>
  </body>
</html>`;
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  const objectsPath = args.objects;
  const latestMacPath = args.latestMac;
  const releasePath = args.release;
  const outPath = args.out;
  const repo = args.repo || '';

  if (!objectsPath || !outPath) {
    throw new Error('Usage: node downloads-site/build.mjs --objects <objects.json> --out <index.html> [--latestMac <latest-mac.yml>] [--release <release.json>] [--repo owner/repo]');
  }

  const rawObjects = JSON.parse(await fs.readFile(objectsPath, 'utf8'));
  const contents = Array.isArray(rawObjects?.Contents) ? rawObjects.Contents : [];
  const objects = contents.map((o) => ({
    key: String(o.Key || ''),
    size: typeof o.Size === 'number' ? o.Size : Number(o.Size || 0),
    lastModified: typeof o.LastModified === 'string' ? o.LastModified : '',
  })).filter((o) => o.key);

  let latestMacYml = '';
  if (latestMacPath) {
    try {
      latestMacYml = await fs.readFile(latestMacPath, 'utf8');
    } catch {
      latestMacYml = '';
    }
  }

  let release = {};
  if (releasePath) {
    try {
      release = JSON.parse(await fs.readFile(releasePath, 'utf8'));
    } catch {
      release = {};
    }
  }

  const preferredDmgKey = parseLatestMacPath(latestMacYml);
  const latestDmg = pickLatestDmg(objects, preferredDmgKey);

  const html = buildHtml({ objects, latestDmg, release, repo });
  await fs.mkdir(path.dirname(outPath), { recursive: true });
  await fs.writeFile(outPath, html, 'utf8');
}

main().catch((err) => {
  // eslint-disable-next-line no-console
  console.error(err);
  process.exit(1);
});
