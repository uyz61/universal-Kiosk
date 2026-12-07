# Universal Kiosk Windows Wall-Tablet Kurulum Betiği (Faz 1)
param(
  [string]$HaUrl = "http://homeassistant.local:8123",
  [string]$HaToken = "UZUN_OMURLU_HA_TOKEN",
  [string]$TabletId = "salon_tablet",
  [int]$Port = 8765
)

$InstallDir = "C:\UniversalKiosk"
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item "$PSScriptRoot\universal_kiosk_windows.py" "$InstallDir\universal_kiosk_windows.py" -Force
Copy-Item "$PSScriptRoot\UniversalKiosk_Baslat.bat" "$InstallDir\UniversalKiosk_Baslat.bat" -Force -ErrorAction SilentlyContinue
Copy-Item "$PSScriptRoot\UniversalKiosk_Ayarlar.bat" "$InstallDir\UniversalKiosk_Ayarlar.bat" -Force -ErrorAction SilentlyContinue

# Güvenlik duvarı port izni
New-NetFirewallRule -DisplayName "Universal Kiosk Agent" -Direction Inbound -LocalPort $Port -Protocol TCP -Action Allow -ErrorAction SilentlyContinue

# Ortam değişkenlerini kullanıcı düzeyinde kaydet
[Environment]::SetEnvironmentVariable("HA_URL", $HaUrl, "User")
[Environment]::SetEnvironmentVariable("HA_TOKEN", $HaToken, "User")
[Environment]::SetEnvironmentVariable("TABLET_ID", $TabletId, "User")
[Environment]::SetEnvironmentVariable("KIOSK_PORT", "$Port", "User")

# Dokunmatik klavye otomatik açma & uyku zaman aşımını devre dışı bırakma
powercfg /change standby-timeout-ac 0
powercfg /change monitor-timeout-ac 0

# Masaüstüne dokunmatik dostu Ayarlar ve Başlat kısayolları oluştur
$WshShell = New-Object -ComObject WScript.Shell
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$Shortcut = $WshShell.CreateShortcut("$DesktopDir\Universal Kiosk Ayarlar.lnk")
$Shortcut.TargetPath = "$InstallDir\UniversalKiosk_Ayarlar.bat"
$Shortcut.Save()

$StartShortcut = $WshShell.CreateShortcut("$DesktopDir\Universal Kiosk Baslat.lnk")
$StartShortcut.TargetPath = "$InstallDir\UniversalKiosk_Baslat.bat"
$StartShortcut.Save()

# Oturum açılışında / yeniden başlatmada otomatik başlatma (Scheduled Task + HKCU Run)
$Action = New-ScheduledTaskAction -Execute "pythonw.exe" -Argument "$InstallDir\universal_kiosk_windows.py"
$Trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "UniversalKioskWallAgent" -Action $Action -Trigger $Trigger -Force | Out-Null

$RunRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
Set-ItemProperty -Path $RunRegPath -Name "UniversalKioskWallAgent" -Value "pythonw.exe `"$InstallDir\universal_kiosk_windows.py`""

Write-Host "Universal Kiosk Windows duvar tableti kuruldu. Restart sonrasi otomatik acilacaktir." -ForegroundColor Green
