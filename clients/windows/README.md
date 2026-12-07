# Windows Duvar Tableti Kurulumu (Faz 1)

1. `install_windows_kiosk.ps1` betiğini Yönetici PowerShell ile çalıştırın:
   ```powershell
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   .\install_windows_kiosk.ps1 -HaUrl "http://homeassistant.local:8123" -HaToken "UZUN_OMURLU_HA_TOKEN"
   ```
2. **Hafif Tablet Ayar Ekranı (0% Boşta CPU):**
   - Kiosk açıkken tablet üzerinden doğrudan `http://127.0.0.1:8765/settings` adresini veya masaüstündeki **Universal Kiosk Ayarlar** kısayolunu açabilirsiniz.
   - Çevrimdışı kalıcı düzenleme için **Kiosk Cevrimdisi Ayarlar** (`--settings`) kısayolu da eklenir.
   - Tüm değişiklikler `C:\UniversalKiosk\settings.json` dosyasına kaydedilir ve tableti yormadan anında uygulanır.
3. Edge Kiosk modu otomatik olarak `--edge-kiosk-type=fullscreen`, `--disable-pinch` ve otomatik en-boy oranı bayraklarıyla başlatılır.
