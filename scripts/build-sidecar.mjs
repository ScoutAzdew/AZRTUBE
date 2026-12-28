// Akis sunucusunu (server.py) PyInstaller ile tek klasore derler ve
// yanina index.html kopyalar. Windows/macOS/Linux'ta ayni sekilde calisir:
//   npm run sidecar:build
import { spawnSync } from 'node:child_process';
import { copyFileSync, existsSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');

// yt-dlp-in JS challenge solveri (vendor/*.js) importlib.resources ile oxunur;
// PyInstaller bunlari avtomatik tapmir, ona gore --collect-all yt_dlp lazimdir.
const pyinstaller = spawnSync(
  'python',
  ['-m', 'PyInstaller', '--onedir', '--name', 'server',
   '--collect-all', 'yt_dlp',
   '--distpath', 'sidecar', '--workpath', 'build-pyinstaller',
   '--specpath', '.', '--noconfirm', 'server.py'],
  { cwd: root, stdio: 'inherit', shell: true },
);
if (pyinstaller.status !== 0) {
  console.error('PyInstaller basarisiz oldu. Python kurulu mu? `pip install pyinstaller` denedin mi?');
  process.exit(pyinstaller.status || 1);
}

// Paketli sunucu index.html'i exe'nin yaninda arar (bkz. server.py BASE_DIR).
const exeName = process.platform === 'win32' ? 'server.exe' : 'server';
const exePath = join(root, 'sidecar', 'server', exeName);
if (!existsSync(exePath)) {
  console.error('Sidecar exe bulunamadi:', exePath);
  process.exit(1);
}
copyFileSync(join(root, 'index.html'), join(root, 'sidecar', 'server', 'index.html'));
console.log('sidecar hazir: sidecar/server/' + exeName + ' + index.html');
