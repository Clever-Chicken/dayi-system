# Put ONE key the user pastes (masked) into LAOGOU_KIRO_API_KEY of several profiles' .env.
# Each changed .env is first copied to .env.bak-<Stamp>. Prints only per-profile status and the key LENGTH, never the key.
# Usage (from the Mac; -t is required so the paste stays hidden):
#   ssh -t win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\qa_sw\set_key.ps1 -Profiles default,bot2,bot3,bot4 -Stamp gpt-20261129'
[CmdletBinding()]
param([string[]]$Profiles, [string]$Stamp)
$ErrorActionPreference = 'Stop'
# powershell -File passes "a,b,c" as ONE string, so split here; dedupe ignoring case
$Profiles = @($Profiles | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ } | Sort-Object -Unique)
if (-not $Profiles -or -not $Stamp) { "usage: -Profiles default,bot2,bot3 -Stamp <name>"; exit 1 }
if ($Stamp -notmatch '^[A-Za-z0-9._-]+$') { "bad -Stamp, nothing changed"; exit 1 }
if ([Console]::IsInputRedirected) { "stdin is not a terminal: run with ssh -t so the paste stays hidden. Nothing changed"; exit 1 }
$h = "$env:LOCALAPPDATA\hermes"
$enc = New-Object System.Text.UTF8Encoding($false, $true)   # strict: throws on invalid UTF-8
$pat = '(?m)^LAOGOU_KIRO_API_KEY=.*?(\r?)$'
$plan = [ordered]@{}
foreach ($p in $Profiles) {
  if ($p -notmatch '^(default|bot\d+)$') { "bad profile name: $p, nothing changed"; exit 1 }
  $f = if ($p -eq 'default') { "$h\.env" } else { "$h\profiles\$p\.env" }
  if (-not (Test-Path -LiteralPath $f)) { "NOT FOUND: $f, nothing changed"; exit 1 }
  if (Test-Path -LiteralPath "$f.bak-$Stamp") { "EXISTS: $f.bak-$Stamp, pick another -Stamp, nothing changed"; exit 1 }
  $bytes = [IO.File]::ReadAllBytes($f)
  $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
  $off = if ($bom) { 3 } else { 0 }
  try { $t = $enc.GetString($bytes, $off, $bytes.Length - $off) } catch { "$f is not valid UTF-8, nothing changed"; exit 1 }
  $c = [regex]::Matches($t, $pat).Count
  if ($c -ne 1) { "$f has $c LAOGOU_KIRO_API_KEY lines (need exactly 1), nothing changed"; exit 1 }
  $plan[$p] = @{ f = $f; t = $t; bom = $bom }
}
"Will set LAOGOU_KIRO_API_KEY in: " + (@($plan.Keys) -join ', ')
$s = Read-Host "Paste the new key, then Enter (input hidden)" -AsSecureString
$b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
try { $k = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b).Trim() } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
if ($k -cnotmatch '^[A-Za-z0-9._-]+$') { "Key is empty or has characters outside A-Z a-z 0-9 . _ - (length $($k.Length)); nothing changed"; $k = $null; exit 1 }
"Key length: $($k.Length)"
$changed = @(); $same = @(); $failed = @()
foreach ($p in @($plan.Keys)) {
  $e = $plan[$p]
  try {
    $n = [regex]::Replace($e.t, $pat, { param($m) 'LAOGOU_KIRO_API_KEY=' + $k + $m.Groups[1].Value })
    if ($n -ceq $e.t) { $same += $p; continue }
    Copy-Item -LiteralPath $e.f -Destination "$($e.f).bak-$Stamp"
    $out = $enc.GetBytes($n)
    if ($e.bom) { $out = [byte[]](@(0xEF, 0xBB, 0xBF) + $out) }
    [IO.File]::WriteAllBytes($e.f, $out)
    $changed += $p
  } catch {
    $failed += "$p ($($_.Exception.GetType().Name))"
  }
}
$k = $null
"changed: " + ($changed -join ', ')
"already this key: " + ($same -join ', ')
"FAILED: " + ($failed -join ', ')
if ($failed) { exit 1 }
