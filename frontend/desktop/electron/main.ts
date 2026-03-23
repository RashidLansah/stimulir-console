import { app, BrowserWindow, Notification, ipcMain } from 'electron'
import path from 'path'
import { startMemoryProcess, stopMemoryProcess, openTunnel, closeTunnel, getState as getMemoryLinkState } from './memory-link'
import { ensureLatestBinary, checkForUpdate, isBinaryInstalled, getInstalledVersion } from './memory-updater'

const STIMULIR_APP_NAME = 'Stimulir'

// Handle creating/removing shortcuts on Windows when installing/uninstalling.
if (require('electron-squirrel-startup')) {
  app.quit()
}

try {
  app.setName(STIMULIR_APP_NAME)
  if (process.platform === 'darwin') {
    app.setAboutPanelOptions({
      applicationName: STIMULIR_APP_NAME,
    })
  }
} catch {
  // Best-effort app identity normalization for macOS menu bar and About panel.
}

let mainWindow: BrowserWindow | null = null

const createWindow = () => {
  // Create the browser window.
  mainWindow = new BrowserWindow({
    width: 1200,
    height: 800,
    title: STIMULIR_APP_NAME,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      nodeIntegration: false,
      contextIsolation: true,
    },
  })

  // Load the index.html of the app.
  const devServerUrl = process.env.VITE_DEV_SERVER_URL || (!app.isPackaged ? 'http://127.0.0.1:5174' : undefined)
  if (devServerUrl) {
    mainWindow.loadURL(devServerUrl)
  } else {
    mainWindow.loadFile(path.join(__dirname, '../dist/index.html'))
  }

  mainWindow.webContents.on('page-title-updated', (event) => {
    event.preventDefault()
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setTitle(STIMULIR_APP_NAME)
    }
  })

  // Open the DevTools.
  // mainWindow.webContents.openDevTools()
}

ipcMain.on('stimulir:os-notify', (_evt, payload: any) => {
  try {
    const title = String(payload?.title || 'Stimulir')
    const body = String(payload?.body || '')
    const deepLinkPath = typeof payload?.deepLinkPath === 'string' ? payload.deepLinkPath : ''
    const notificationId = typeof payload?.notificationId === 'string' ? payload.notificationId : ''

    if (!Notification.isSupported()) {
      if (deepLinkPath && mainWindow) {
        mainWindow.webContents.send('stimulir:navigate', deepLinkPath)
      }
      return
    }

    const n = new Notification({ title, body })
    n.on('click', () => {
      if (mainWindow) {
        mainWindow.show()
        mainWindow.focus()
        if (notificationId) {
          mainWindow.webContents.send('stimulir:open-notification', { notificationId, deepLinkPath })
        } else if (deepLinkPath) {
          mainWindow.webContents.send('stimulir:navigate', deepLinkPath)
        }
      }
    })
    n.show()
  } catch {
    // ignore
  }
})

// This method will be called when Electron has finished
// initialization and is ready to create browser windows.
app.on('ready', () => {
  createWindow()
  // Auto-start hybrie-memory in the background
  startMemoryProcess().then((ok) => {
    if (ok) console.log('[stimulir] hybrie-memory started on port 3100')
    else console.log('[stimulir] hybrie-memory not available — will use cloud fallback')
  }).catch(() => {})
})

// Quit when all windows are closed, except on macOS.
app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow()
  }
})

// ── Stimulir Link: local hybrie-memory lifecycle ────────────────────────

ipcMain.handle('desktop:memory-link-start', async () => {
  // Ensure binary is installed/updated before starting
  const ready = await ensureLatestBinary()
  if (!ready) return { success: false, error: 'binary_not_available', state: getMemoryLinkState() }
  const started = await startMemoryProcess()
  return { success: started, state: getMemoryLinkState() }
})

ipcMain.handle('desktop:memory-link-connect', async (_evt, payload: any) => {
  const apiBaseUrl = String(payload?.apiBaseUrl || '').trim()
  const token = String(payload?.token || '').trim()
  const businessProfileId = String(payload?.businessProfileId || '').trim()
  if (!apiBaseUrl || !token || !businessProfileId) {
    return { success: false, error: 'missing_params' }
  }
  openTunnel({ apiBaseUrl, token, businessProfileId })
  return { success: true, state: getMemoryLinkState() }
})

ipcMain.handle('desktop:memory-link-disconnect', async () => {
  closeTunnel()
  return { success: true, state: getMemoryLinkState() }
})

ipcMain.handle('desktop:memory-link-stop', async () => {
  stopMemoryProcess()
  return { success: true, state: getMemoryLinkState() }
})

ipcMain.handle('desktop:memory-link-status', async () => {
  return {
    ...getMemoryLinkState(),
    binaryInstalled: isBinaryInstalled(),
    installedVersion: getInstalledVersion(),
  }
})

ipcMain.handle('desktop:memory-link-check-update', async () => {
  return await checkForUpdate()
})

ipcMain.handle('desktop:memory-link-ensure-binary', async () => {
  const ready = await ensureLatestBinary()
  return { success: ready, version: getInstalledVersion() }
})

app.on('before-quit', () => {
  stopMemoryProcess()
})
