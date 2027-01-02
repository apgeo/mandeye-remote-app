# Installs or updates a MANDEYE scanner from a Windows PC that is connected to it with a network cable. No internet needed.
# Start it with install-on-scanner.cmd, or: powershell -ExecutionPolicy Bypass -File install-on-scanner.ps1 [USER@ADDRESS|find] [options of setup.sh]
# The password of the scanner is asked for by ssh, twice. This program never sees it.
$ErrorActionPreference = 'Stop'
function Stop-With($text) { Write-Host "STOPPED: $text" -ForegroundColor Red; exit 1 }
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }  # for the picture of the code
foreach ($c in 'ssh', 'scp') { if (-not (Get-Command "$c.exe" -ErrorAction SilentlyContinue)) { Stop-With "$c is missing. Windows: Settings, Apps, Optional features, add 'OpenSSH Client'" } }
$file = Get-ChildItem -Path $PSScriptRoot -Filter 'mandeye-remote-*-arm64.run' | Sort-Object { [version]($_.Name -replace '^mandeye-remote-([0-9.]+)-.*', '$1') } | Select-Object -Last 1
if (-not $file) { Stop-With 'mandeye-remote-...-arm64.run has to be in the same folder as this program' }
if (Test-Path "$($file.FullName).sha256") {
  $sum = (Get-Content "$($file.FullName).sha256" -TotalCount 1).Split(' ')[0]
  if ((Get-FileHash $file.FullName -Algorithm SHA256).Hash -ne $sum) { Stop-With "$($file.Name) is damaged. Download it again" }
}
$known = Join-Path $env:LOCALAPPDATA 'mandeye-scanners'
Set-Location $env:LOCALAPPDATA  # so that ssh gets a name without spaces

function Get-Banner($address) {  # what an SSH server says first
  $c = New-Object Net.Sockets.TcpClient([Net.Sockets.AddressFamily]::InterNetworkV6)
  try {
    if (-not $c.ConnectAsync([Net.IPAddress]::Parse($address), 22).Wait(1500)) { return '' }
    $s = $c.GetStream(); $s.ReadTimeout = 3000; $b = New-Object byte[] 255
    return [Text.Encoding]::ASCII.GetString($b, 0, $s.Read($b, 0, 255))
  } catch { return '' } finally { $c.Close() }
}
function Find-Scanner {  # everything on the PC's network ports that answers like Debian or Raspberry Pi OS
  foreach ($port in Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' -and $_.MediaType -eq '802.3' }) {
    ping.exe -6 -n 2 -w 1000 "ff02::1%$($port.ifIndex)" | Out-Null
    Get-NetNeighbor -InterfaceIndex $port.ifIndex -AddressFamily IPv6 -ErrorAction SilentlyContinue |
      Where-Object { $_.IPAddress -like 'fe80*' -and $_.State -notin 'Unreachable', 'Incomplete', 'Permanent' } |
      ForEach-Object { $a = ($_.IPAddress -replace '%.*') + "%$($port.ifIndex)"; if ((Get-Banner $a) -match 'debian|raspbian') { $a } }
  }
}

$rest = @($args); $target = 'find'; $user = ''
if ($rest.Count) { $target = $rest[0]; $rest = @($rest | Select-Object -Skip 1) }
if ($target -match '^(.+)@(.+)$') { $user = $Matches[1]; $target = $Matches[2] }
# found by itself, it could be another computer: the one at the other end says who it is, and the user has to agree
$sure = ''
if ($target -eq 'find' -and $rest -notcontains '--check') {
  $sure = 'echo; echo This is $(hostname), $(tr -d ''\0'' < /proc/device-tree/model 2>/dev/null); printf ''Install on this one? [y/N] ''; read -r a; case $a in [yY]*) ;; *) rm -f /tmp/@NAME@; exit 1;; esac; ' -replace '@NAME@', $file.Name
}
if ($target -eq 'find') {
  Write-Host 'Looking for the scanner on the network cable, for a minute at most. If that takes long: pull the cable and plug it in again ...'
  # a scanner without a network gives up on its port after some minutes, until the cable is plugged in again, and is silent between two attempts
  $end = (Get-Date).AddSeconds(60)
  do { $found = @(Find-Scanner | Select-Object -Unique); if (-not $found.Count) { Start-Sleep 2 } } while (-not $found.Count -and (Get-Date) -lt $end)
  if ($found.Count -eq 1) { $target = $found[0]; Write-Host "Found: $target" }
  else {
    if ($found.Count) { Write-Host 'More than one device answers:'; $found | ForEach-Object { Write-Host "  $_" } }
    else { Write-Host 'Nothing found. Is the scanner on, for at least a minute? Start this once more, or type its address.' }
    $target = Read-Host 'Address or name of the scanner'
    if (-not $target) { exit 1 }
    if ($target -match '^(.+)@(.+)$') { $user = $Matches[1]; $target = $Matches[2] }
  }
}
if (-not $user) { $user = Read-Host 'User name on the scanner [pi]'; if (-not $user) { $user = 'pi' } }
$way = '-o', 'StrictHostKeyChecking=accept-new', '-o', 'UserKnownHostsFile=mandeye-scanners', '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=6', '-o', 'ConnectTimeout=10'
$to = if ($target -like '*:*') { "[$target]" } else { $target }
$name = $file.Name

$ErrorActionPreference = 'Continue'  # ssh writes its messages where errors go
Write-Host "Copying $name to the scanner. It asks for the password of ${user}:"
& scp.exe @way $file.FullName "$user@${to}:/tmp/$name"
if ($LASTEXITCODE) { Stop-With "the file could not be copied. If a changed key was named: another system runs on the scanner now; delete $known and start again" }
Write-Host 'Installing. The password again:'
& ssh.exe -t @way "$user@$target" "${sure}sudo sh /tmp/$name $($rest -join ' '); code=`$?; rm -f /tmp/$name; exit `$code"
$code = $LASTEXITCODE
if ($code -eq 255) {
  Write-Host "`nThe connection broke. The installation goes on by itself. Wait two minutes, pull the cable and plug it in again, then press Enter to see how it ended."
  [void](Read-Host)
  & ssh.exe -t @way "$user@$target" 'sudo mandeye-remote version; sudo mandeye-remote qr'
  $code = $LASTEXITCODE
}
exit $code
