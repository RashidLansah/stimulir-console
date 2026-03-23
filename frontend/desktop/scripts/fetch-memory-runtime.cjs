#!/usr/bin/env node
/**
 * Downloads the hybrie-memory binary for the current platform from GitHub releases.
 * Used during `electron:dist` to bundle the binary inside the app.
 *
 * Usage:
 *   node scripts/fetch-memory-runtime.cjs [--version v0.1.0]
 *
 * Downloads to: electron/memory-runtime/hybrie-memory
 */

const https = require('https');
const fs = require('fs');
const path = require('path');
const { pipeline } = require('stream/promises');

const REPO = 'stimulir/hybrie-memory';
const OUTPUT_DIR = path.join(__dirname, '..', 'electron', 'memory-runtime');
const BINARY_NAME = 'hybrie-memory';

function getPlatformSuffix() {
  const arch = process.arch; // 'arm64' | 'x64'
  const platform = process.platform; // 'darwin' | 'linux'

  if (platform === 'darwin' && arch === 'arm64') return 'darwin-aarch64';
  if (platform === 'darwin' && arch === 'x64') return 'darwin-x86_64';
  if (platform === 'linux' && arch === 'x64') return 'linux-x86_64';

  console.error(`Unsupported platform: ${platform}-${arch}`);
  process.exit(1);
}

async function fetchJson(url) {
  return new Promise((resolve, reject) => {
    https.get(url, { headers: { 'User-Agent': 'stimulir-build', Accept: 'application/vnd.github.v3+json' } }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        return fetchJson(res.headers.location).then(resolve, reject);
      }
      let data = '';
      res.on('data', (chunk) => (data += chunk));
      res.on('end', () => {
        try { resolve(JSON.parse(data)); } catch (e) { reject(e); }
      });
      res.on('error', reject);
    }).on('error', reject);
  });
}

async function downloadFile(url, dest) {
  return new Promise((resolve, reject) => {
    const follow = (u) => {
      const mod = u.startsWith('https') ? https : require('http');
      mod.get(u, { headers: { 'User-Agent': 'stimulir-build' } }, (res) => {
        if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
          return follow(res.headers.location);
        }
        if (res.statusCode !== 200) {
          reject(new Error(`Download failed: ${res.statusCode}`));
          return;
        }
        const stream = fs.createWriteStream(dest);
        res.pipe(stream);
        stream.on('finish', () => { stream.close(); resolve(); });
        stream.on('error', reject);
      }).on('error', reject);
    };
    follow(url);
  });
}

async function main() {
  const versionArg = process.argv.find((a, i) => process.argv[i - 1] === '--version');

  let release;
  if (versionArg) {
    const tag = versionArg.startsWith('v') ? versionArg : `v${versionArg}`;
    release = await fetchJson(`https://api.github.com/repos/${REPO}/releases/tags/${tag}`);
  } else {
    release = await fetchJson(`https://api.github.com/repos/${REPO}/releases/latest`);
  }

  if (!release || !release.assets) {
    console.error('Could not fetch release info. Skipping memory-runtime bundling.');
    console.error('The app will download hybrie-memory on first launch instead.');
    return;
  }

  const suffix = getPlatformSuffix();
  const assetName = `${BINARY_NAME}-${suffix}`;
  const asset = release.assets.find((a) => a.name === assetName);

  if (!asset) {
    console.error(`No asset found for ${assetName} in release ${release.tag_name}`);
    console.error('Available assets:', release.assets.map((a) => a.name).join(', '));
    console.error('The app will download hybrie-memory on first launch instead.');
    return;
  }

  fs.mkdirSync(OUTPUT_DIR, { recursive: true });
  const destPath = path.join(OUTPUT_DIR, BINARY_NAME);

  console.log(`Downloading ${assetName} from ${release.tag_name}...`);
  await downloadFile(asset.browser_download_url, destPath);
  fs.chmodSync(destPath, 0o755);

  // Write version file
  const version = (release.tag_name || '').replace(/^v/, '');
  fs.writeFileSync(path.join(OUTPUT_DIR, '.version'), version, 'utf-8');

  console.log(`✓ hybrie-memory v${version} (${suffix}) installed to ${OUTPUT_DIR}`);
}

main().catch((err) => {
  console.error('fetch-memory-runtime failed:', err.message);
  console.error('The app will download hybrie-memory on first launch instead.');
});
