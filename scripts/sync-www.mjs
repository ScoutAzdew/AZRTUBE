// Capacitor webDir (www/) klasörünü kök index.html ile senkronlar.
// Arayüz tek dosyalık olduğu için kopyalamak yeterlidir.
import { copyFileSync, existsSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(root, 'index.html');
const wwwDir = join(root, 'www');
const dest = join(wwwDir, 'index.html');

if (!existsSync(src)) {
  console.error('index.html bulunamadi:', src);
  process.exit(1);
}

mkdirSync(wwwDir, { recursive: true });
copyFileSync(src, dest);
console.log('www/index.html guncellendi');
