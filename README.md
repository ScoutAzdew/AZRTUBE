# AZRTUBE

Reklamsız, **akış linki (stream) mantığı**yla çalışan açık kaynak video platformu:
YouTube sayfasını gömmek yerine videonun doğrudan MP4 akış linkini çözüp
kendi oynatıcısında oynatır.

- **Əsl YouTube işləyişi:** canlı ana səhifə axını (region üzrə trend + yeni paylaşılanlar), işləyən axtarış (video + kanal), kanal profil səhifələri (avatar, banner, abunə sayı, təsvir, videolar), tövsiyələr, şərhlər, SponsorBlock.
- **Reklamsız oynatma:** əvvəlcə yerli mühərrik (`yt-dlp` + `/api/proxy`), sonra Invidious DASH (dash.js istemciyə gömülüdür), ən sonda YouTube Embed ehtiyat rejimi.

![Platformlar](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Android%20%7C%20iOS%20%7C%20Web-blue)
![Lisans](https://img.shields.io/badge/lisans-MIT-green)

## Yükləmə linkləri (camaat üçün)

Hamısı bir linkdə: **[AZRTUBE — son buraxılışı yüklə](releases/latest)**
(Windows `.exe`, macOS `.dmg`, Android `.apk`, iPhone `.ipa` — həmin səhifədə öz platformanın faylını seç)

## Platformlar ve indirme

| Platform | Nasıl edinilir | Not |
|---|---|---|
| **Web (sunucusuz)** | `index.html` dosyasını aç | Feed/arama/kanal + DASH oynatma Invidious üzerinden; olmazsa Embed |
| **Web (yerel sunucu)** | `BASLAT.bat` → http://localhost:8765 | En güvenilir: yt-dlp arama/feed/kanal + reklamsız MP4 proxy |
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
| **Akış Linki • Reklamsız** (varsayılan) | yerel mühərrik `yt-dlp` MP4 + `/api/proxy` (Range), olmazsa Invidious DASH (dash.js), HTML5 `<video>` | Yok; SponsorBlock segmentləri atlanır |
| YouTube Embed / NoCookie | `youtube.com/embed/...` iframe | Reklam çıka bilər, atlama yoxdur |
| Audio FX / Local | Tarayıcı içi sentez / kendi dosyan | — |

Çözme sırası: yerel mühərrik (`/api/stream/{id}` → `/api/proxy/{id}`) → Invidious DASH (`/api/manifest/dash/id/{id}?local=true`) → YouTube Embed.

Mühərrik uçları: `/api/health`, `/api/search`, `/api/trending`, `/api/feed`,
`/api/channel/{id}`, `/api/video/{id}`, **`/api/stream/{id}`** (akış linkinin özü),
**`/api/proxy/{id}`** (Range destekli eyni-mənşəli media proxysi), `/api/play/{id}`,
`/api/comments/{id}`, `/api/sponsorblock/{id}`.

> Masaüstü `.exe` içinde mühərrik hazırdır (`http://127.0.0.1:8765`). Mobil/brauzer
> versiyasında mühərrik yoxdursa avtomatik Invidious DASH rejimi işə düşür
> (`yt.chocolatemoo53.com`); Ayarlar → Engine URL ilə öz serverini də göstərə bilərsən
> (məsələn `http://192.168.1.10:8765`). Feed region Ayarlar ekranından seçilir (standart `AZ`).
>
> YouTube 2026'da doğrudan MP4 linklerini 360p ilə məhdudlaşdırır; yüksək keyfiyyət
> DASH axınındadır. Googlevideo linkleri ~6 saat geçerlidir ve IP'ye bağlıdır —
> buna görə `server.py` proxysi eyni maşın/IP üzərindən oynadır.

## Proje yapısı

```
index.html                  Arayüz (tek dosya: Liquid Glass/Classic, Shorts, kanal səhifələri, Audio FX; dash.js gömülü)
server.py                   Akış linki motoru (FastAPI + yt-dlp + Invidious ehtiyat)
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

Üçüncü taraf: gömülü DASH oynatıcı **dash.js 4.7.4** (BSD-3-Clause,
Dash Industry Forum) — lisans metni `index.html` içindeki script başlığındadır.
