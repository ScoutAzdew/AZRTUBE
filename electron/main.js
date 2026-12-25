// AZRTUBE desktop (Windows / macOS) - Electron main process
// İşleyiş:
//  1) Yanına gömülü akış sunucusu (PyInstaller ile paketlenmiş server.py) varsa onu başlatır,
//     sağlık kontrolü başarılı olunca uygulamayı http://127.0.0.1:8765 üzerinden açar.
//  2) Sunucu yoksa/başlamazsa arayüzü dosya olarak açar (Piped üzerinden sunucusuz mod).
const { app, BrowserWindow, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');

let mainWindow = null;
let serverProc = null;

function bundledServerBinary() {
  const exeName = process.platform === 'win32' ? 'server.exe' : 'server';
  const candidates = [
    // electron-builder extraResources -> <uygulama>/resources/server/server(.exe)
    path.join(process.resourcesPath || '', 'server', exeName),
    // geliştirme modu: sidecar/server/server(.exe)
    path.join(__dirname, '..', 'sidecar', 'server', exeName),
  ];
  return candidates.find((p) => fs.existsSync(p)) || null;
}

function waitForHealth(timeoutMs) {
  return new Promise((resolve) => {
    const started = Date.now();
    const attempt = () => {
      const req = http.get('http://127.0.0.1:8765/api/health', (res) => {
        res.resume();
        resolve(res.statusCode === 200);
      });
      req.on('error', () => {
        if (Date.now() - started > timeoutMs) resolve(false);
        else setTimeout(attempt, 400);
      });
      req.setTimeout(1500, () => req.destroy(new Error('timeout')));
    };
    attempt();
  });
}

async function ensureStreamServer() {
  if (await waitForHealth(1200)) return true; // kullanici kendi BASLAT.bat sunucusunu calistirmiş olabilir
  const binary = bundledServerBinary();
  if (!binary) return false;
  try {
    serverProc = spawn(binary, [], { stdio: 'ignore', windowsHide: true });
    serverProc.on('error', () => {});
  } catch (_) {
    return false;
  }
  return waitForHealth(20000);
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 840,
    minWidth: 380,
    minHeight: 600,
    title: 'AZRTUBE',
    autoHideMenuBar: true,
    backgroundColor: '#000000',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });

  if (await ensureStreamServer()) {
    mainWindow.loadURL('http://127.0.0.1:8765');
  } else {
    mainWindow.loadFile(path.join(__dirname, '..', 'index.html'));
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(createWindow);

app.on('activate', () => {
  if (BrowserWindow.getAllWindows().length === 0) createWindow();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') app.quit();
});

app.on('before-quit', () => {
  if (serverProc) {
    try { serverProc.kill(); } catch (_) {}
    serverProc = null;
  }
});
