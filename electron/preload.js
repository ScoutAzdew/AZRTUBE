// AZRTUBE desktop preload: arayüze yalnızca zararsız masaüstü bilgisi açar.
const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld('azrDesktop', {
  platform: process.platform,
  versions: {
    electron: process.versions.electron,
    chrome: process.versions.chrome,
  },
});
