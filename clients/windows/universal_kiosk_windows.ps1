# Home Assistant Universal Kiosk — Zero-Dependency Windows WinForms App
param(
  [switch]$Autostart
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -AssemblyName System.Security

$AppDir = Join-Path $env:APPDATA "UniversalKiosk"
$ProfileDir = Join-Path $env:LOCALAPPDATA "UniversalKiosk\KioskBrowserProfile"
$SettingsFile = Join-Path $AppDir "settings.json"
$StartupVbs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\UniversalKiosk_Autostart.vbs"
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null

$Defaults = [ordered]@{
  ha_url = "http://homeassistant.local:8123"
  ha_username = ""
  ha_password_dpapi = ""
  auto_login = $true
  dashboard_path = "/lovelace-wall/0"
  ha_token = ""
  tablet_id = "salon_tablet"
  brightness = 85
  auto_aspect_ratio = $true
  autostart = $true
}

function Protect-Secret([string]$plain) {
  if ([string]::IsNullOrEmpty($plain)) { return "" }
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($plain)
  $enc = [System.Security.Cryptography.ProtectedData]::Protect($bytes, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
  return [Convert]::ToBase64String($enc)
}

function Unprotect-Secret([string]$b64) {
  if ([string]::IsNullOrWhiteSpace($b64)) { return "" }
  try {
    $enc = [Convert]::FromBase64String($b64)
    $dec = [System.Security.Cryptography.ProtectedData]::Unprotect($enc, $null, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)
    return [System.Text.Encoding]::UTF8.GetString($dec)
  } catch { return "" }
}

function Load-Cfg {
  $cfg = [ordered]@{}
  foreach ($k in $Defaults.Keys) { $cfg[$k] = $Defaults[$k] }
  if (Test-Path $SettingsFile) {
    try {
      $saved = [System.IO.File]::ReadAllText($SettingsFile, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
      foreach ($p in $saved.PSObject.Properties) {
        if ($cfg.Contains($p.Name)) { $cfg[$p.Name] = $p.Value }
      }
    } catch {}
  }
  return $cfg
}

function Save-Cfg($cfg) {
  $json = $cfg | ConvertTo-Json -Depth 4
  [System.IO.File]::WriteAllText($SettingsFile, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function Find-Browser {
  $paths = @(
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    (Join-Path $env:LOCALAPPDATA "Microsoft\Edge\Application\msedge.exe"),
    "C:\Program Files\Google\Chrome\Application\chrome.exe",
    "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
  )
  foreach ($p in $paths) { if ($p -and (Test-Path $p)) { return $p } }
  return $null
}

function Get-FreePort {
  $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Loopback, 0)
  $l.Start()
  $port = $l.LocalEndpoint.Port
  $l.Stop()
  return $port
}

function Get-HaTokens([string]$haUrl, [string]$user, [string]$pass) {
  $base = $haUrl.TrimEnd("/")
  $clientId = "$base/"
  $flowBody = @{ client_id = $clientId; handler = @("homeassistant", $null); redirect_uri = "$base/?auth_callback=1" } | ConvertTo-Json -Compress
  $flow = Invoke-RestMethod -Uri "$base/auth/login_flow" -Method Post -ContentType "application/json" -Body $flowBody -TimeoutSec 8
  if (-not $flow.flow_id) { return $null }

  $stepBody = @{ client_id = $clientId; username = $user; password = $pass } | ConvertTo-Json -Compress
  $step = Invoke-RestMethod -Uri "$base/auth/login_flow/$($flow.flow_id)" -Method Post -ContentType "application/json" -Body $stepBody -TimeoutSec 8
  if ($step.type -ne "create_entry" -or -not $step.result) { return $null }

  $tok = Invoke-RestMethod -Uri "$base/auth/token" -Method Post -ContentType "application/x-www-form-urlencoded" -Body @{
    grant_type = "authorization_code"
    code = $step.result
    client_id = $clientId
  } -TimeoutSec 8
  if (-not $tok.access_token -or -not $tok.refresh_token) { return $null }

  $expIn = if ($tok.expires_in) { [int]$tok.expires_in } else { 1800 }
  $expMs = [int64]([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() + ($expIn * 1000))
  return @{
    hassUrl = $base
    clientId = $clientId
    expires = $expMs
    refresh_token = $tok.refresh_token
    access_token = $tok.access_token
    expires_in = $expIn
  }
}

function Invoke-CdpInject([int]$cdpPort, [string]$haUrl, [string]$targetUrl, $tokens) {
  $uriObj = [Uri]$haUrl
  $origin = "$($uriObj.Scheme)://$($uriObj.Authority)"
  $tokensJson = $tokens | ConvertTo-Json -Compress
  $tokensLit = $tokensJson | ConvertTo-Json -Compress
  $originLit = $origin | ConvertTo-Json -Compress
  $targetLit = $targetUrl | ConvertTo-Json -Compress

  $expr = "(() => { if (window.location.origin !== $originLit) return 'WAIT'; localStorage.setItem('hassTokens', $tokensLit); if (window.location.pathname.startsWith('/auth')) { window.location.replace($targetLit); return 'OK'; } return 'OK'; })()"

  for ($i = 0; $i -lt 35; $i++) {
    Start-Sleep -Milliseconds 400
    try {
      $targets = Invoke-RestMethod -Uri "http://127.0.0.1:$cdpPort/json/list" -TimeoutSec 2
      $page = $targets | Where-Object { $_.type -eq "page" -and $_.webSocketDebuggerUrl } | Select-Object -First 1
      if (-not $page) { continue }

      $ws = New-Object System.Net.WebSockets.ClientWebSocket
      $ct = [System.Threading.CancellationToken]::None
      $ws.ConnectAsync([Uri]$page.webSocketDebuggerUrl, $ct).Wait(4000) | Out-Null
      $cmd = @{ id = 1; method = "Runtime.evaluate"; params = @{ expression = $expr; returnByValue = $true } } | ConvertTo-Json -Depth 4 -Compress
      $buf = [System.Text.Encoding]::UTF8.GetBytes($cmd)
      $seg = New-Object System.ArraySegment[byte](,$buf)
      $ws.SendAsync($seg, [System.Net.WebSockets.WebSocketMessageType]::Text, $true, $ct).Wait(4000) | Out-Null
      $rbuf = New-Object byte[] 4096
      $rseg = New-Object System.ArraySegment[byte](,$rbuf)
      $res = $ws.ReceiveAsync($rseg, $ct).Result
      $text = [System.Text.Encoding]::UTF8.GetString($rbuf, 0, $res.Count)
      $ws.Dispose()
      if ($text -like '*"OK"*') { return $true }
    } catch {}
  }
  return $false
}

function Set-Autostart([bool]$enabled) {
  if ($enabled) {
    $psSelf = $MyInvocation.PSCommandPath
    if (-not $psSelf) { $psSelf = $PSCommandPath }
    $vbs = 'Set sh = CreateObject("WScript.Shell")' + "`r`n" + 'sh.Run "powershell.exe -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File ""' + $psSelf + '"" -Autostart", 0, False' + "`r`n"
    [System.IO.File]::WriteAllText($StartupVbs, $vbs, (New-Object System.Text.UTF8Encoding($false)))
  } else {
    Remove-Item -Path $StartupVbs -Force -ErrorAction SilentlyContinue
  }
}

function Set-Brightness([int]$lvl) {
  $c = [Math]::Max(5, [Math]::Min(100, $lvl))
  try {
    $w = Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods -ErrorAction Stop
    if ($w) { $w.WmiSetBrightness(1, $c) | Out-Null }
  } catch {}
}

function Start-Kiosk($cfg) {
  $u = ([string]$cfg["ha_url"]).Trim().TrimEnd("/")
  if ($u -and -not ($u.StartsWith("http://") -or $u.StartsWith("https://"))) { $u = "http://$u" }
  $p = ([string]$cfg["dashboard_path"]).Trim()
  if (-not $p) { $p = "/" }
  if (-not $p.StartsWith("/")) { $p = "/$p" }
  $fullUrl = "$u$p"

  $user = ([string]$cfg["ha_username"]).Trim()
  $pass = Unprotect-Secret ([string]$cfg["ha_password_dpapi"])
  $useAutoLogin = [bool]$cfg["auto_login"] -and $user -and $pass

  $browser = Find-Browser
  if ($browser) {
    New-Item -ItemType Directory -Force -Path $ProfileDir | Out-Null
    $b = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $cdpPort = if ($useAutoLogin) { Get-FreePort } else { 0 }
    $argStr = "--kiosk `"$fullUrl`" --user-data-dir=`"$ProfileDir`" --no-first-run --no-default-browser-check --disable-extensions --overscroll-history-navigation=0 --disable-pinch --touch-events=enabled --autoplay-policy=no-user-gesture-required"
    if ($cdpPort -gt 0) {
      $argStr += " --remote-debugging-address=127.0.0.1 --remote-debugging-port=$cdpPort --remote-allow-origins=*"
    }
    if ($browser.ToLower().EndsWith("msedge.exe")) {
      $argStr += " --edge-kiosk-type=fullscreen"
    }
    if ([bool]$cfg["auto_aspect_ratio"]) {
      $argStr += " --window-position=0,0 --window-size=$($b.Width),$($b.Height)"
    }
    Start-Process -FilePath $browser -ArgumentList $argStr
    if ($cdpPort -gt 0) {
      try {
        $tokens = Get-HaTokens $u $user $pass
        if ($tokens) { Invoke-CdpInject $cdpPort $u $fullUrl $tokens | Out-Null }
      } catch {}
    }
  } else {
    Start-Process $fullUrl
  }
}

$cfg = Load-Cfg
if ($Autostart.IsPresent) {
  Set-Brightness ([int]$cfg["brightness"])
  Start-Kiosk $cfg
  exit 0
}

$form = New-Object System.Windows.Forms.Form
$form.Text = "Universal Kiosk — Windows Tablet Ayarlari"
$form.Size = New-Object System.Drawing.Size(560, 580)
$form.StartPosition = "CenterScreen"
$form.BackColor = [System.Drawing.Color]::FromArgb(11, 17, 32)
$form.ForeColor = [System.Drawing.Color]::FromArgb(248, 250, 252)
$form.Font = New-Object System.Drawing.Font("Segoe UI", 10)

function Add-Field($label, $val, $y, [bool]$isPwd = $false) {
  $l = New-Object System.Windows.Forms.Label
  $l.Text = $label; $l.Location = New-Object System.Drawing.Point(24, $y); $l.AutoSize = $true
  $l.ForeColor = [System.Drawing.Color]::FromArgb(203, 213, 225)
  $form.Controls.Add($l)
  $t = New-Object System.Windows.Forms.TextBox
  $t.Text = [string]$val; $t.Location = New-Object System.Drawing.Point(24, ($y + 22)); $t.Size = New-Object System.Drawing.Size(495, 30)
  $t.BackColor = [System.Drawing.Color]::FromArgb(2, 6, 23); $t.ForeColor = [System.Drawing.Color]::White; $t.BorderStyle = "FixedSingle"
  if ($isPwd) { $t.UseSystemPasswordChar = $true }
  $form.Controls.Add($t)
  return $t
}

$tbUrl = Add-Field "Home Assistant URL" $cfg["ha_url"] 18
$tbUser = Add-Field "HA Kullanici Adi (Otomatik Giris)" $cfg["ha_username"] 78
$pwdLbl = if ($cfg["ha_password_dpapi"]) { "HA Parola (Kayitli - degistirmek icin yazin)" } else { "HA Parola (DPAPI Sifreli)" }
$tbPass = Add-Field $pwdLbl "" 138 $true
$tbPath = Add-Field "Ana Pano Yolu" $cfg["dashboard_path"] 198
$tbBr = Add-Field "Ekran Parlakligi (5-100)" $cfg["brightness"] 258

$chkAutoLogin = New-Object System.Windows.Forms.CheckBox
$chkAutoLogin.Text = "Kullanici adi ve parola ile otomatik giris yap"
$chkAutoLogin.Checked = [bool]$cfg["auto_login"]
$chkAutoLogin.Location = New-Object System.Drawing.Point(24, 326); $chkAutoLogin.Size = New-Object System.Drawing.Size(495, 28)
$form.Controls.Add($chkAutoLogin)

$chkAuto = New-Object System.Windows.Forms.CheckBox
$chkAuto.Text = "Tablet acilisinda / restartta Kiosk otomatik baslasin"
$chkAuto.Checked = [bool]$cfg["autostart"]
$chkAuto.Location = New-Object System.Drawing.Point(24, 358); $chkAuto.Size = New-Object System.Drawing.Size(495, 28)
$form.Controls.Add($chkAuto)

$chkAspect = New-Object System.Windows.Forms.CheckBox
$chkAspect.Text = "Otomatik en-boy orani ve tam ekran olcekleme"
$chkAspect.Checked = [bool]$cfg["auto_aspect_ratio"]
$chkAspect.Location = New-Object System.Drawing.Point(24, 390); $chkAspect.Size = New-Object System.Drawing.Size(495, 28)
$form.Controls.Add($chkAspect)

$btnStart = New-Object System.Windows.Forms.Button
$btnStart.Text = "Kaydet ve Kiosk'u Baslat"
$btnStart.Location = New-Object System.Drawing.Point(24, 446); $btnStart.Size = New-Object System.Drawing.Size(240, 48)
$btnStart.BackColor = [System.Drawing.Color]::FromArgb(2, 132, 199); $btnStart.ForeColor = [System.Drawing.Color]::White; $btnStart.FlatStyle = "Flat"
$btnStart.Add_Click({
  $cfg["ha_url"] = $tbUrl.Text.Trim()
  $cfg["ha_username"] = $tbUser.Text.Trim()
  if (-not [string]::IsNullOrEmpty($tbPass.Text)) {
    $cfg["ha_password_dpapi"] = Protect-Secret $tbPass.Text
  }
  $cfg["auto_login"] = $chkAutoLogin.Checked
  $cfg["dashboard_path"] = $tbPath.Text.Trim()
  $cfg["brightness"] = [int]($tbBr.Text -as [int])
  $cfg["autostart"] = $chkAuto.Checked
  $cfg["auto_aspect_ratio"] = $chkAspect.Checked
  Save-Cfg $cfg
  Set-Autostart $chkAuto.Checked
  Set-Brightness $cfg["brightness"]
  Start-Kiosk $cfg
  $form.WindowState = "Minimized"
})
$form.Controls.Add($btnStart)

$btnStop = New-Object System.Windows.Forms.Button
$btnStop.Text = "Kiosk'u Kapat"
$btnStop.Location = New-Object System.Drawing.Point(280, 446); $btnStop.Size = New-Object System.Drawing.Size(239, 48)
$btnStop.BackColor = [System.Drawing.Color]::FromArgb(127, 29, 29); $btnStop.ForeColor = [System.Drawing.Color]::White; $btnStop.FlatStyle = "Flat"
$btnStop.Add_Click({ Get-Process -Name msedge -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue })
$form.Controls.Add($btnStop)

[void]$form.ShowDialog()
