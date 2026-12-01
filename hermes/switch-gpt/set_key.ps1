# Put API keys into the .env of several bots (decision 159). Run by the user, never by the agent. Keys do not go into any command line, log or
# history; only per-bot status and each key's LENGTH are printed. Each changed .env is first kept as .env.bak-<Stamp>.
#   Normal way, from the Mac (reads the user's own files ~/.config/laogou/opus, gpt1, gpt2 and sends them over ssh stdin):
#     python3 hermes/switch-gpt/push_keys.py
#   By hand with hidden prompts (ssh -t is required so the paste stays hidden):
#     ssh -t win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\hermes\switch-gpt\set_key.ps1 -Profiles default,bot2 -Vars opus,gpt2 -Stamp key-1'
# -Vars: opus = LAOGOU_OPUS_API_KEY, gpt1 = LAOGOU_GPT1_API_KEY, gpt2 = LAOGOU_GPTBK_API_KEY (the last-resort GPT key),
#        kiro = LAOGOU_KIRO_API_KEY (the one variable used until 2026-12).
# A variable that is not in a .env yet is appended at the end; one that is there exactly once is replaced; twice or more: nothing is changed.
# bot5 before it is published: its staging folder profiles\.staging-bot5 is used.
[CmdletBinding()]
param([string[]]$Profiles, [string[]]$Vars = @('opus', 'gpt1', 'gpt2'), [string]$Stamp, [switch]$FromStdin, [string]$HermesHome = "$env:LOCALAPPDATA\hermes")
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\env_lib.ps1"
$Profiles = Split-List $Profiles; $Vars = Split-List $Vars    # powershell -File passes "a,b,c" as ONE string
if (-not $Profiles -or -not $Stamp) { "usage: -Profiles default,bot2,bot3,bot4,bot5 -Vars opus,gpt1,gpt2 -Stamp <name> [-FromStdin]"; exit 1 }
if ($Stamp -notmatch '^[A-Za-z0-9._-]+$') { "bad -Stamp, nothing changed"; exit 1 }
foreach ($v in $Vars) { if (-not $VarNames.ContainsKey($v)) { "unknown variable '$v' (opus, gpt1, gpt2, kiro), nothing changed"; exit 1 } }
if ([Console]::IsInputRedirected -ne [bool]$FromStdin) { "keys come either from hidden prompts (ssh -t) or from stdin (-FromStdin), nothing changed"; exit 1 }
$ready = @($Profiles | Where-Object { $_ -ne 'bot5' -or (Test-Path -LiteralPath "$(Get-BotDir $HermesHome 'bot5')\.env") })
if ($ready.Count -lt $Profiles.Count) { "bot5: no .env yet, skipped (run this again once it is there)" }
if (-not $ready) { "nothing to do"; exit 1 }
"Bots: " + ($ready -join ', ')
try {
  if ($FromStdin) {
    $in = New-Object IO.StreamReader([Console]::OpenStandardInput(), (New-Object System.Text.UTF8Encoding($false)))
    $keys = Read-KeyLines ($in.ReadToEnd()) $Vars
  } else {
    $text = ''
    foreach ($v in $Vars) { $text += "$v=" + (Read-Hidden "Paste the key for $v ($($VarNames[$v])), then Enter (input hidden)") + "`n" }
    $keys = Read-KeyLines ($text + 'end') $Vars; $text = $null
  }
  foreach ($k in $keys.Keys) { "$k length: $($keys[$k].Length)" }
  $res = @(Set-Keys $HermesHome $ready $keys $Stamp)
} catch { $_.Exception.Message; exit 1 } finally { $keys = $null; $text = $null }
$res
if ($res -match 'FAILED') { exit 1 }
'DONE'
