# AZRTUBE

Reklamsız, **akış linki (stream) mantığı**yla çalışan açık kaynak video platformu:
YouTube sayfasını gömmek yerine videonun doğrudan MP4/HLS akış linkini çözüp
kendi oynatıcısında oynatır.

![Platformlar](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Android%20%7C%20iOS%20%7C%20Web-blue)
![Lisans](https://img.shields.io/badge/lisans-MIT-green)

## Yükləmə linkləri (camaat üçün)

Hamısı bir linkdə: **[AZRTUBE — son buraxılışı yüklə](releases/latest)**
(Windows `.exe`, macOS `.dmg`, Android `.apk`, iPhone `.ipa` — həmin səhifədə öz platformanın faylını seç)

## Platformlar ve indirme

| Platform | Nasıl edinilir | Not |
|---|---|---|
| **Web (sunucusuz)** | `index.html` dosyasını aç | Akış Piped aynalarından çözülür |
| **Web (yerel sunucu)** | `BASLAT.bat` → http://localhost:8765 | En güvenilir akış çözümü (yt-dlp) |
| **Windows** | GitHub Releases'ten `.exe` (kurulumlu veya portable) | İmzalı değil; SmartScreen'de "Ek bilgi → Yine de çalıştır" |
| **macOS** | GitHub Releases'ten `.dmg` | İmzalı/notarize değil; aşağıya bak |
| **Android** | GitHub Releases'ten `.apk` | Doğrudan kurulur ("bilinmeyen kaynaklar" izni gerekir) |
| **iPhone / iOS** | GitHub Releases'ten `AZRTUBE-unsigned.ipa` | İmzalı değil; kurulum için aşağıya bak |

### macOS'ta açma (Gatekeeper)

Uygulama imzalı olmadığı için macOS ilk açılışta uyarır. Terminalde bir kez:

```bash
xattr -dr com.apple.quarantine /Applications/AZRTUBE.app
```

### iPhone'a kurma (imzasız IPA)

Ücretsiz Apple Kimliği ile imzalama 7 gün geçerlidir (3 uygulama sınırı):

1. Bilgisayarından [AltStore](https://altstore.io) veya
   [Sideloadly](https://sideloadly.io) kur.
2. `AZRTUBE-unsigned.ipa` dosyasını seçip Apple Kimliğinle imzala ve kur.
3. 7 gün dolmadan uygulamayı yenile (AltStore bunu otomatik yapar).

App Store / TestFlight ile dağıtmak istersen ücretli Apple Developer
Programına ($99/yıl) üye olup uygulamayı imzalaman gerekir; kod tarafında
ekstra bir iş yoktur (`ios/` klasörü CI'da üretilir).

### Android'de güncelleme / Play Store

Release'teki APK debug imzalıdır ve doğrudan kurulur. Play Store'a çıkmak
için `key.properties` ile release imzası gerekir (bkz. Capacitor dokümanı).

## GitHub'da paylaşma

Bu klasör bir git reposu olarak hazırlandı. Kendi hesabınla paylaşmak için:

```bash
git remote add origin https://github.com/KULLANICI_ADIN/azrtube.git
git push -u origin main
```

Sonra GitHub'da **Actions** sekmesinden `Build AZRTUBE` iş akışını
"Run workflow" ile başlat ya da sürüm etiketi gönder — dört platformun
kurulum dosyaları otomatik derlenip artefakt (ve etikette Release) olarak gelir:

```bash
git tag v1.0.0
git push origin v1.0.0
```

> `.github/workflows/build.yml` içinde Windows (windows-latest), macOS ve iOS
> (macos-latest), Android (ubuntu-latest) derlemeleri tanımlıdır.

## Yerel geliştirme

Gereksinim: Node.js 20+, Python 3.11+

```bash
npm install
npm run sync:www        # index.html -> www/ (Capacitor için)

# Web + yerel akış sunucusu
python -m pip install -r requirements.txt
python server.py        # http://localhost:8765

# Masaüstü (Electron)
npm run sidecar:build   # server.py -> sidecar/server/ (PyInstaller gerekir: pip install pyinstaller)
npm start               # Electron geliştirme modu
npm run dist:win        # Windows .exe/.portable  (sidecar otomatik derlenir)
npm run dist:mac        # macOS .dmg/.zip

# Mobil (Capacitor)
npm run cap:sync:android
npm run cap:open:android   # Android Studio'da aç
# iOS yalnızca macOS'ta derlenir:
npx cap add ios       # ios/ klasörü üretilir (Windows'ta symlink sınırı var)
npm run cap:sync:ios
npm run cap:open:ios  # Xcode'da aç
```

Python'u PATH'e eklerken Microsoft Store sahte `python.exe` kısayolu
sorun çıkarıyorsa `BASLAT.bat`'teki gibi `py` başlatıcısını kullan.

## Akış motoru nasıl çalışıyor?

| Motor | Ne oynatır | Reklam |
|---|---|---|
| **Akış Linki • Reklamsız** (varsayılan) | yt-dlp/Piped ile çözülen MP4 veya m3u8, HTML5 `<video>` | Yok; SponsorBlock segmentleri atlanır |
| YouTube Embed / NoCookie | `youtube.com/embed/...` iframe | Reklam çıkabilir, atlama yapılamaz |
| Audio FX / Local | Tarayıcı içi sentez / kendi dosyan | — |

Çözme sırası: yerel sunucu (`/api/stream/{id}`) → Piped HLS/MP4 → Embed'e düşüş.

Sunucu uçları: `/api/health`, `/api/search`, `/api/trending`,
`/api/video/{id}`, **`/api/stream/{id}`** (akış linkinin özü),
`/api/play/{id}` (307 yönlendirme), `/api/comments/{id}`,
`/api/sponsorblock/{id}`.

> YouTube 2026'da doğrudan MP4 linklerinde genelde 360p veriyor (yüksek
> çözünürlükler SABR akışına taşındı). Arayüz bu durumda Piped'ın
> uyarlanabilir kaliteli HLS akışını deneyip varsa onu oynatır.
> Googlevideo linkleri ~6 saat geçerli ve IP'ye bağlıdır.

## Proje yapısı

```
index.html                  Arayüz (tek dosya: Liquid Glass/Classic, Shorts, Kitaplık, Audio FX)
server.py                   Akış linki motoru (FastAPI + yt-dlp)
electron/                   Masaüstü kabuğu (Windows/macOS) - gömülü sunucuyla açılır
scripts/sync-www.mjs        index.html -> www/ (Capacitor)
scripts/build-sidecar.mjs   server.py -> sidecar/server/ (PyInstaller)
capacitor.config.json       Mobil kabuk ayarı (Android + iOS)
android/                    Android projesi (Capacitor üretimi)
.github/workflows/build.yml Dört platformu da derleyen CI
build/                      Masaüstü ikonları (.ico/.icns/.png)
resources/                  Mobil ikon + splash kaynakları
BASLAT.bat                  Web sürümü için tek tık başlatıcı
```

## Lisans

MIT — detaylar `LICENSE` dosyasında. Kişisel kullanım içindir; videoların
telif hakları sahiplerine aittir, YouTube'un koşullarına uygun kullan.
