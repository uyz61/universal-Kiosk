# Windows Duvar Tableti Kurulumu (Faz 1)

1. `install_windows_kiosk.ps1` betiğini Yönetici PowerShell ile çalıştırın:
   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\install_windows_kiosk.ps1 -HaUrl "http://homeassistant.local:8123" -HaToken "UZUN_OMURLU_HA_TOKEN"
   ```
2. Edge Kiosk modu otomatik olarak `--edge-kiosk-type=fullscreen`, `--disable-pinch` ve `--overscroll-history-navigation=0` bayraklarıyla başlatılır.
3. Home Assistant üzerinden **Ekran Gücü**, **Ekran Parlaklığı** ve **Panoyu Yenile** varlıkları `8765` portu üzerinden doğrudan çalışır.
