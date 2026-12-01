# bot5's .env (decision 160). Run by the user. Nothing is copied from the other bots' .env.
#   First time (AppID typed, AppSecret pasted hidden; make_bot5.py stage must have run):
#     ssh -t win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\hermes\switch-gpt\set_bot_env.ps1'
#   Later, once the user's id for bot5 is known (not a secret; the images plugin and the gateway read it from .env):
#     ssh win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\hermes\switch-gpt\set_bot_env.ps1 -AllowUser <openid>'
[CmdletBinding()]
param([string]$AllowUser, [string]$HermesHome = "$env:LOCALAPPDATA\hermes")
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\env_lib.ps1"
if ($AllowUser) {
  if ($AllowUser -notmatch '^[0-9A-Fa-f]{32}$') { "the openid is 32 hex characters, nothing changed"; exit 1 }
  try { $res = @(Set-Keys $HermesHome @('bot5') ([ordered]@{ QQ_ALLOWED_USERS = $AllowUser }) ("allow-" + (Get-Date -Format 'yyyyMMdd-HHmmss'))) } catch { $_.Exception.Message; exit 1 }
  $res; if ($res -match 'FAILED') { exit 1 } else { exit 0 }
}
$dir = "$HermesHome\profiles\.staging-bot5"
if (-not (Test-Path -LiteralPath "$dir\config.yaml")) { "no staging folder: run make_bot5.py stage first. Nothing changed"; exit 1 }
if (Test-Path -LiteralPath "$dir\.env") { "$dir\.env already exists. Nothing changed"; exit 1 }
if ([Console]::IsInputRedirected) { "stdin is not a terminal: run with ssh -t so the paste stays hidden. Nothing changed"; exit 1 }
$id = (Read-Host "bot5 AppID (digits)").Trim()
if ($id -notmatch '^\d{6,15}$') { "that is not an AppID, nothing changed"; exit 1 }
$sec = Read-Hidden "Paste bot5's AppSecret, then Enter (input hidden)"
if ($sec -cnotmatch '^[A-Za-z0-9]{16,64}$') { "that does not look like an AppSecret (length $($sec.Length)); nothing changed"; $sec = $null; exit 1 }
$t = "QQ_APP_ID=$id`r`nQQ_CLIENT_SECRET=$sec`r`nQQ_ALLOW_ALL_USERS=false`r`n"
[IO.File]::WriteAllBytes("$dir\.env", (New-Object System.Text.UTF8Encoding($false)).GetBytes($t))
"written: $dir\.env (AppID $($id.Length) digits, AppSecret length $($sec.Length))"; $sec = $null; $t = $null
