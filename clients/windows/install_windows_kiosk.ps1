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

# Masaüstüne dokunmatik dostu Ayarlar kısayolu oluştur
$WshShell = New-Object -ComObject WScript.Shell
$DesktopDir = [Environment]::GetFolderPath("Desktop")
$Shortcut = $WshShell.CreateShortcut("$DesktopDir\Universal Kiosk Ayarlar.lnk")
$Shortcut.TargetPath = "http://127.0.0.1:$Port/settings"
$Shortcut.Save()

$NativeShortcut = $WshShell.CreateShortcut("$DesktopDir\Kiosk Cevrimdisi Ayarlar.lnk")
$NativeShortcut.TargetPath = "pythonw.exe"
$NativeShortcut.Arguments = "$InstallDir\universal_kiosk_windows.py --settings"
$NativeShortcut.Save()

# Oturum açılışında otomatik başlatma görevi
$Action = New-ScheduledTaskAction -Execute "pythonw.exe" -Argument "$InstallDir\universal_kiosk_windows.py"
$Trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "UniversalKioskWallAgent" -Action $Action -Trigger $Trigger -Force | Out-Null

Write-Host "Universal Kiosk Windows duvar tableti ajanı kuruldu. Port: $Port | Ayarlar: http://127.0.0.1:$Port/settings" -ForegroundColor Green
