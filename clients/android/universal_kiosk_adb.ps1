# Universal Kiosk Android Wall-Tablet ADB Provisioning (Windows PowerShell)
Write-Host "Android tablet ADB baglantisi bekleniyor..." -ForegroundColor Cyan
adb wait-for-device
adb shell settings put global stay_on_while_plugged_in 7
adb shell settings put system screen_off_timeout 2147483647
adb shell settings put global policy_control "immersive.full=*"
adb shell dumpsys deviceidle whitelist +io.homeassistant.companion.android
adb shell appops set io.homeassistant.companion.android WRITE_SETTINGS allow
adb shell settings put system screen_brightness_mode 0
adb shell settings put system screen_brightness 200
Write-Host "Tamamlandi!" -ForegroundColor Green
