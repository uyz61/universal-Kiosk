# Universal Kiosk

Home Assistant duvar tabletleri için **Windows (Faz 1)**, **Android (Faz 1)** ve **iOS/iPadOS (Faz 2)** destekli evrensel kiosk entegrasyonu.

## Özellikler
- **Evrensel Heartbeat API**: `/api/universal_kiosk/heartbeat` üzerinden pil, şarj, aktif pano ve parlaklık telemetrisi.
- **Duvar Tableti Koruması**: OLED/LCD ekran yanmasını önleyen Pixel Shift, gece otomatik parlaklık düşürme, %20-%80 akıllı priz pil koruma otomasyonları.
- **Özel Lovelace Kartı**: `www/universal-kiosk-card.js` ile 48px+ duvar dokunmatik butonları, ekran koruyucu saat ve kenar çubuğu gizleme.
- **Platform Ajanları**:
  - `clients/windows/`: Çift tıkla `UniversalKiosk_Baslat.bat` (Python/winget gerekmez) — PowerShell + Sade Ayar App + Edge Tam Ekran Kiosk + Restart Sonrası Otomatik Başlatma
  - `clients/android/`: ADB Kiosk Hazırlama + Termux HTTP Ajanı + Companion App Otomasyonları
  - `clients/ios/`: Apple Configurator `.mobileconfig` Web Clip + Denetimli Erişim Rehberi

## HACS ile Kurulum
1. Home Assistant -> **HACS -> Integrations -> Özel Depolar (Custom repositories)** menüsünü açın.
2. Bu GitHub deposunun URL'sini ekleyin ve kategoriyi **Integration** seçin.
3. **Universal Kiosk** entegrasyonunu indirin ve Home Assistant'ı yeniden başlatın.
4. **Ayarlar -> Cihazlar ve Servisler -> Entegrasyon Ekle** kısmından `Universal Kiosk` ekleyin.
