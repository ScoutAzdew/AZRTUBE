// AZRTUBE desktop (Windows / macOS) - Electron main process
// İşleyiş:
//  1) Pəncərə dərhal yüngül "yüklənir" ekranı ilə açılır (boş qara ekran gözlənilmir).
//  2) Yanına gömülü akış sunucusu (PyInstaller ile paketlenmiş server.py) başladılır,
//     sağlık kontrolü başarılı olunca uygulama http://127.0.0.1:8765 üzerinden açılır.
//  3) Sunucu yoksa/başlamazsa arayüzü dosya olarak açar (Invidious rejimi).
const { app, BrowserWindow, shell } = require('electron');
const path = require('path');
const fs = require('fs');
const http = require('http');
const { spawn } = require('child_process');

let mainWindow = null;
let serverProc = null;

const LOADING_HTML =
  '<!doctype html><html><head><meta charset="utf-8"><style>' +
  'html,body{height:100%;margin:0;background:#000;color:#f5f5f7;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;overflow:hidden}' +
  '.wrap{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px}' +
  '.ring{width:42px;height:42px;border-radius:50%;border:3px solid rgba(255,255,255,.16);border-top-color:#fff;animation:sp .8s linear infinite}' +
  '@keyframes sp{to{transform:rotate(360deg)}}' +
  '.brand{font-size:18px;font-weight:700;letter-spacing:.28em;text-indent:.28em}' +
  '.sub{font-size:12px;color:#8e8e93;letter-spacing:.04em}' +
  '</style></head><body><div class="wrap"><div class="ring"></div><div class="brand">AZRTUBE</div><div class="sub">Yüklənir...</div></div></body></html>';
const LOADING_URL = 'data:text/html;charset=utf-8,' + encodeURIComponent(LOADING_HTML);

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

function waitForHealth(timeoutMs, intervalMs = 400) {
  return new Promise((resolve) => {
    const started = Date.now();
    const attempt = () => {
      const req = http.get('http://127.0.0.1:8765/api/health', (res) => {
        res.resume();
        if (res.statusCode === 200) resolve(true);
        else retry();
      });
      req.on('error', retry);
      req.setTimeout(1200, () => req.destroy(new Error('timeout')));
      function retry() {
        if (Date.now() - started > timeoutMs) resolve(false);
        else setTimeout(attempt, intervalMs);
      }
    };
    attempt();
  });
}

async function ensureStreamServer() {
  // Kullanici kendi BASLAT.bat sunucusunu calistirmis ola biler: kisa yoxlama.
  if (await waitForHealth(250, 90)) return true;
  const binary = bundledServerBinary();
  if (!binary) return false;
  try {
    serverProc = spawn(binary, [], { stdio: 'ignore', windowsHide: true });
    serverProc.on('error', () => {});
  } catch (_) {
    return false;
  }
  return waitForHealth(20000, 150);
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
    show: true,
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

  // Pəncərə dərhal görünür: əvvəlcə yüngül yüklənmə ekranı.
  mainWindow.loadURL(LOADING_URL).catch(() => {});

  if (await ensureStreamServer()) {
    if (mainWindow && !mainWindow.isDestroyed()) mainWindow.loadURL('http://127.0.0.1:8765');
  } else if (mainWindow && !mainWindow.isDestroyed()) {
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
