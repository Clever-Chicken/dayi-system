# Put API keys into the .env of several bots (decision 159). Run by the user, never by the agent. Keys do not go into any command line, log or
# history; only per-bot status and each key's LENGTH are printed. Each changed .env is first kept as .env.bak-<Stamp>.
#   Normal way, from the Mac (reads the user's own files ~/.config/laogou/opus, gpt1, gpt2 and sends them over ssh stdin):
#     python3 hermes/switch-gpt/push_keys.py
#   By hand with hidden prompts (ssh -t is required so the paste stays hidden):
#     ssh -t win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\hermes\switch-gpt\set_key.ps1 -Profiles default,bot2 -Vars opus,gpt2 -Stamp key-1'
# -OldVarBots default,bot2,bot3,bot4: also put the gpt1 key into LAOGOU_KIRO_API_KEY of these bots, the variable their config uses today.
# -Restore: put .env.bak-<Stamp> back (the .env of now becomes .env.bak-<Stamp>-undone-<time>); no keys needed. -Force skips its two checks.
# -Vars: opus = LAOGOU_OPUS_API_KEY, gpt1 = LAOGOU_GPT1_API_KEY, gpt2 = LAOGOU_GPTBK_API_KEY (the last-resort GPT key),
#        kiro = LAOGOU_KIRO_API_KEY (the one variable used until 2026-12; only with hidden prompts).
# A variable that is not in a .env yet is appended at the end; one that is there exactly once is replaced; twice or more: nothing is changed.
# A bot without a .env is skipped (reported as FAILED unless it is bot5). bot5 before it is published: its staging folder profiles\.staging-bot5 is used.
# The last line is DONE when everything that should happen happened.
[CmdletBinding()]
param([string[]]$Profiles, [string[]]$Vars = @('opus', 'gpt1', 'gpt2'), [string]$Stamp, [string[]]$OldVarBots = @(), [switch]$FromStdin, [switch]$Restore,
      [switch]$Force, [string]$HermesHome = "$env:LOCALAPPDATA\hermes")
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\env_lib.ps1"
$Profiles = Split-List $Profiles; $Vars = Split-List $Vars; $OldVarBots = Split-List $OldVarBots    # powershell -File passes "a,b,c" as ONE string
if (-not $Profiles -or -not $Stamp) { "usage: -Profiles default,bot2,bot3,bot4,bot5 -Stamp <name> [-Vars opus,gpt1,gpt2] [-OldVarBots default,bot2] [-FromStdin]  |  -Profiles ... -Stamp <name> -Restore [-Force]"; exit 1 }
if ($Stamp -notmatch '^[A-Za-z0-9._-]+$') { "bad -Stamp, nothing changed"; exit 1 }
foreach ($v in $Vars) { if (-not $VarNames.ContainsKey($v)) { "unknown variable '$v' (opus, gpt1, gpt2, kiro), nothing changed"; exit 1 } }
$res = @()
try {
  if ($Restore) { Restore-Env $HermesHome $Profiles $Stamp ([bool]$Force) | ForEach-Object { $_; $res += $_ } }
  else {
    if ($FromStdin -and $Vars -contains 'kiro') { throw 'kiro only with hidden prompts, nothing changed' }
    if ([Console]::IsInputRedirected -ne [bool]$FromStdin) { throw 'keys come either from hidden prompts (ssh -t) or from stdin (-FromStdin), nothing changed' }
    if ($FromStdin) {
      $in = New-Object IO.StreamReader([Console]::OpenStandardInput(), (New-Object System.Text.UTF8Encoding($false)))
      $keys = Read-KeyLines ($in.ReadToEnd()) $Vars
    } else {
      $text = ''
      foreach ($v in $Vars) { $text += "$v=" + (Read-Hidden "Paste the key for $v ($($VarNames[$v])), then Enter (input hidden)") + "`n" }
      $keys = Read-KeyLines ($text + 'end') $Vars; $text = $null
    }
    foreach ($k in $keys.Keys) { "$k length: $($keys[$k].Length)" }
    if ($OldVarBots) { "$($VarNames['kiro']) gets the gpt1 key in: " + ($OldVarBots -join ', ') }
    Set-Keys $HermesHome $Profiles $keys $Stamp $OldVarBots | ForEach-Object { $_; $res += $_ }
  }
} catch { $_.Exception.Message; exit 1 } finally { $keys = $null; $text = $null }
if ($res -match 'FAILED|REFUSED') { "NOT COMPLETE: see the bots marked FAILED or REFUSED; the others are done"; exit 1 }
if (-not ($res -match ': (changed|already|restored)')) { "nothing to do"; exit 1 }
'DONE'
