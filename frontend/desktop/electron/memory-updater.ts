/**
 * Auto-updater for hybrie-memory binary.
 *
 * Checks GitHub releases for the latest version, downloads the
 * platform-appropriate binary to ~/.stimulir/bin/hybrie-memory.
 */

import path from 'path'
import os from 'os'
import fs from 'fs'
import { pipeline } from 'stream/promises'
import { createWriteStream } from 'fs'

const STIMULIR_HOME = path.join(os.homedir(), '.stimulir')
const BIN_DIR = path.join(STIMULIR_HOME, 'bin')
const BINARY_NAME = 'hybrie-memory'
const BINARY_PATH = path.join(BIN_DIR, BINARY_NAME)
const VERSION_FILE = path.join(BIN_DIR, '.hybrie-memory-version')
const GITHUB_REPO = 'stimulir/hybrie-memory'
const GITHUB_API = `https://api.github.com/repos/${GITHUB_REPO}/releases/latest`

function getPlatformAssetSuffix(): string {
  const arch = os.arch()  // 'arm64' | 'x64'
  const platform = os.platform() // 'darwin' | 'linux'

  if (platform === 'darwin' && arch === 'arm64') return 'darwin-aarch64'
  if (platform === 'darwin' && arch === 'x64') return 'darwin-x86_64'
  if (platform === 'linux' && arch === 'x64') return 'linux-x86_64'

  throw new Error(`Unsupported platform: ${platform}-${arch}`)
}

export interface UpdateCheckResult {
  updateAvailable: boolean
  currentVersion: string | null
  latestVersion: string | null
  assetUrl: string | null
}

export async function checkForUpdate(): Promise<UpdateCheckResult> {
  const currentVersion = getInstalledVersion()

  try {
    const res = await fetch(GITHUB_API, {
      headers: { Accept: 'application/vnd.github.v3+json' },
    })
    if (!res.ok) return { updateAvailable: false, currentVersion, latestVersion: null, assetUrl: null }

    const release = await res.json() as { tag_name: string; assets: Array<{ name: string; browser_download_url: string }> }
    const latestVersion = release.tag_name.replace(/^v/, '')

    if (currentVersion === latestVersion) {
      return { updateAvailable: false, currentVersion, latestVersion, assetUrl: null }
    }

    const suffix = getPlatformAssetSuffix()
    const asset = release.assets.find((a) => a.name === `${BINARY_NAME}-${suffix}`)
    if (!asset) {
      console.warn(`[memory-updater] No asset found for ${suffix}`)
      return { updateAvailable: false, currentVersion, latestVersion, assetUrl: null }
    }

    return { updateAvailable: true, currentVersion, latestVersion, assetUrl: asset.browser_download_url }
  } catch (err) {
    console.error('[memory-updater] Update check failed:', err)
    return { updateAvailable: false, currentVersion, latestVersion: null, assetUrl: null }
  }
}

export async function downloadAndInstall(assetUrl: string, version: string): Promise<boolean> {
  try {
    fs.mkdirSync(BIN_DIR, { recursive: true })

    const tempPath = `${BINARY_PATH}.downloading`

    console.log(`[memory-updater] Downloading ${assetUrl}...`)
    const res = await fetch(assetUrl)
    if (!res.ok || !res.body) {
      console.error('[memory-updater] Download failed:', res.status)
      return false
    }

    const fileStream = createWriteStream(tempPath)
    // @ts-ignore - ReadableStream to Node stream
    await pipeline(res.body as any, fileStream)

    // Make executable
    fs.chmodSync(tempPath, 0o755)

    // Atomic rename
    fs.renameSync(tempPath, BINARY_PATH)

    // Write version file
    fs.writeFileSync(VERSION_FILE, version, 'utf-8')

    console.log(`[memory-updater] Installed hybrie-memory v${version}`)
    return true
  } catch (err) {
    console.error('[memory-updater] Install failed:', err)
    // Clean up temp file
    try { fs.unlinkSync(`${BINARY_PATH}.downloading`) } catch { /* ignore */ }
    return false
  }
}

export function getInstalledVersion(): string | null {
  try {
    return fs.readFileSync(VERSION_FILE, 'utf-8').trim() || null
  } catch {
    return null
  }
}

export function isBinaryInstalled(): boolean {
  return fs.existsSync(BINARY_PATH)
}

/**
 * Ensure hybrie-memory is installed and up to date.
 * Returns true if binary is ready to use.
 */
export async function ensureLatestBinary(): Promise<boolean> {
  const check = await checkForUpdate()

  if (!check.updateAvailable && isBinaryInstalled()) {
    console.log(`[memory-updater] hybrie-memory v${check.currentVersion} is current`)
    return true
  }

  if (check.assetUrl && check.latestVersion) {
    return await downloadAndInstall(check.assetUrl, check.latestVersion)
  }

  // No update available and no binary — can't proceed
  return isBinaryInstalled()
}
