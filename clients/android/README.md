# Android Duvar Tableti Kurulumu (Faz 1)

1. Tablet ayarlarından **Geliştirici Seçenekleri -> USB Hata Ayıklama**'yı açın.
2. `./universal_kiosk_adb.sh` (Linux/macOS) veya `.\universal_kiosk_adb.ps1` (Windows) betiğini çalıştırın.
3. Home Assistant Companion App veya Termux + `universal_kiosk_android_agent.py` kurun.
4. `ha_companion_automations.yaml` içindeki %20-%80 akıllı priz pil sağlığı ve hareket sensörü otomasyonlarını `automations.yaml` dosyanıza ekleyin.
