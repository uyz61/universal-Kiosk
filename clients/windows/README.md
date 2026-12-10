# Windows Duvar Tableti Kurulumu (Faz 1)

## En Kolay Yöntem (Tek Dosya — Python Kuruluysa)
1. **`UniversalKiosk_Windows.py`** dosyasını tabletinize kopyalayın ve çift tıklayın (veya `UniversalKiosk_Baslat.bat` çalıştırın).
2. Anında sade **Windows Tablet Ayarları** penceresi açılır (harici paket / pip / winget gerekmez).
3. **Home Assistant URL**, **HA Kullanıcı Adı** ve **HA Parola** bilgilerinizi girip **"Bağlantıyı ve Girişi Test Et"** ile doğrulayın.
4. **"Kullanıcı adı ve parola ile otomatik giriş yap"** ve **"Tablet açılışında / restartta Kiosk otomatik başlasın"** kutularını işaretli bırakıp **"Kaydet ve Kiosk'u Başlat"** butonuna basın.
5. Kiosk açılırken oturum otomatik açılır (parola ekranı gelmez) ve tablet yeniden başlatıldığında doğrudan tam ekran duvar panosu açılır.

> **Güvenlik Notu:** Parolanız Windows DPAPI (`CryptProtectData`) ile yalnızca o Windows kullanıcı hesabına özel olarak şifrelenerek saklanır, düz metin olarak yazılmaz. Duvar tableti için Home Assistant'ta **Ayarlar → Kişiler → Kullanıcılar** altından MFA'sız yerel bir tablet kullanıcısı oluşturmanız önerilir.

*(Python kurulu olmayan tabletlerde `UniversalKiosk_Baslat.bat` otomatik olarak yerleşik PowerShell WinForms ayar penceresini açar ve aynı otomatik girişi destekler.)*

## Alternatif: HA `trusted_networks` ile Parolasız Yerel Giriş (İsteğe Bağlı)
Eğer kullanıcı adı/parola yerine tabletin sabit IP adresine güvenmek isterseniz `configuration.yaml` içine şunu ekleyebilirsiniz:

```yaml
homeassistant:
  auth_providers:
    - type: trusted_networks
      trusted_networks:
        - 192.168.1.0/24
      allow_bypass_login: true
    - type: homeassistant
```
