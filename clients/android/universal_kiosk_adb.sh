#!/usr/bin/env bash
# Universal Kiosk Android Wall-Tablet ADB Provisioning (Phase 1)
set -euo pipefail

echo "Android duvar tableti ADB üzerinden optimize ediliyor..."
adb wait-for-device

# Şarjdayken ekranı asla uyutma (1 = AC, 2 = USB, 4 = Wireless -> 7 = hepsi)
adb shell settings put global stay_on_while_plugged_in 7

# Kilit ekranını ve ekran zaman aşımını optimize et
adb shell locksettings set-disabled true || true
adb shell settings put system screen_off_timeout 2147483647

# Sistem gezinti çubuğunu tam ekran kiosk modunda gizle (immersive)
adb shell settings put global policy_control immersive.full=*

# Home Assistant Companion & WebView için Doze / Pil optimizasyonunu kapat
adb shell dumpsys deviceidle whitelist +io.homeassistant.companion.android || true
adb shell dumpsys deviceidle whitelist +com.android.chrome || true
adb shell dumpsys deviceidle whitelist +com.termux || true

# Parlaklık ve kamera izinleri (kamera önünden geçince otomatik uyandırma için)
adb shell appops set io.homeassistant.companion.android WRITE_SETTINGS allow || true
adb shell appops set io.homeassistant.companion.android CAMERA allow || true
adb shell appops set com.android.chrome CAMERA allow || true

# Otomatik parlaklığı kapat (HA tarafından hassas kontrol için)
adb shell settings put system screen_brightness_mode 0
adb shell settings put system screen_brightness 200

echo "Android duvar tableti optimizasyonu tamamlandı."
