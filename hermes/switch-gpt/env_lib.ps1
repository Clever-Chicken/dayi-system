# Functions shared by set_key.ps1, set_bot_env.ps1 and test_set_key.ps1. No param block, nothing runs when it is dot-sourced.
# Never prints a value. A .env is read, changed in memory, written to a temp file next to it, swapped in atomically and read back.
$VarNames = @{ opus = 'LAOGOU_OPUS_API_KEY'; gpt1 = 'LAOGOU_GPT1_API_KEY'; gpt2 = 'LAOGOU_GPTBK_API_KEY'; kiro = 'LAOGOU_KIRO_API_KEY' }   # ids as in hermes\fallback_plan.py
$KeyMark = '.qa-keys'          # for set_fallback.py and -Restore, see Write-Mark; no values

# Pure text in, text out: sets NAME=value, keeps every other byte, keeps the file's line ending. Throws if NAME is there more than once.
# "export NAME=", spaces around the name and another letter case count as the same variable (it becomes a plain NAME=value line).
function Set-EnvVar([string]$Text, [string]$Name, [string]$Value) {
  $pat = "(?mi)^[ \t]*(?:export[ \t]+)?$([regex]::Escape($Name))[ \t]*=[^\r\n]*"
  $c = [regex]::Matches($Text, $pat).Count
  if ($c -gt 1) { throw "$Name is there $c times" }
  if ($c -eq 1) { return [regex]::Replace($Text, $pat, { param($m) "$Name=$Value" }) }
  $nl = if ($Text -match "`r`n") { "`r`n" } elseif ($Text -match "`n") { "`n" } else { [Environment]::NewLine }
  if ($Text.Length -and -not $Text.EndsWith("`n")) { $Text += $nl }
  return $Text + "$Name=$Value" + $nl
}
function Test-Key([string]$K) { return $K -cmatch '^[A-Za-z0-9._-]{8,200}$' }
function Split-List([string[]]$L) { @($L | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ } | Select-Object -Unique) }
function Read-Hidden([string]$Prompt) {
  $s = Read-Host $Prompt -AsSecureString
  $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
  try { return [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b).Trim() } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
}
# bot5 before it is published lives in its staging folder
function Get-BotDir([string]$HermesDir, [string]$P) {
  if ($P -notmatch '^(default|bot\d+)$') { throw "bad profile name: $P, nothing changed" }
  if ($P -eq 'default') { return $HermesDir }
  if ($P -eq 'bot5' -and -not (Test-Path -LiteralPath "$HermesDir\profiles\bot5") -and (Test-Path -LiteralPath "$HermesDir\profiles\.staging-bot5")) { return "$HermesDir\profiles\.staging-bot5" }
  return "$HermesDir\profiles\$P"
}
# "opus=...", one per line, then a line "end" (so a cut-off stream is noticed) -> ordered table variable name -> value.
# Throws on anything unexpected; messages never contain a value.
function Read-KeyLines([string]$Text, [string[]]$Want) {
  $keys = [ordered]@{}; $ended = $false
  foreach ($line in ($Text -split "`n")) {
    $line = $line.Trim([char]13, [char]32, [char]9, [char]0xFEFF)
    if (-not $line) { continue }
    if ($ended) { throw 'something after the end line, nothing changed' }
    if ($line -ceq 'end') { $ended = $true; continue }
    $i = $line.IndexOf('=')
    $id = if ($i -gt 0) { $line.Substring(0, $i) } else { '' }
    if (-not $VarNames.ContainsKey($id) -or $Want -notcontains $id) { throw 'unexpected line on stdin, nothing changed' }
    $v = $line.Substring($i + 1)
    if (-not (Test-Key $v)) { throw "$id does not look like a key (length $($v.Length)), nothing changed" }
    if ($keys.Contains($VarNames[$id])) { throw "$id was given twice, nothing changed" }
    if (@($keys.Values) -ccontains $v) { throw "$id is the same key as another one, nothing changed" }
    $keys[$VarNames[$id]] = $v
  }
  if (-not $ended) { throw 'the input was cut off (no end line), nothing changed' }
  foreach ($w in $Want) { if (-not $keys.Contains($VarNames[$w])) { throw "$w is missing, nothing changed" } }
  return $keys
}
# One line per bot goes out as soon as that bot is done. Messages never contain a value.
function Short-Error($rec) { $rec.Exception.GetBaseException().GetType().Name }
# Puts $Bytes into the file through a temp file next to it: a crash leaves either the old or the new file. The old one becomes $Bak.
function Swap-File([string]$File, [byte[]]$Bytes, [string]$Bak) {
  $tmp = "$File.tmp-qa"
  try {
    [IO.File]::WriteAllBytes($tmp, $Bytes)
    if (-not (Test-Path -LiteralPath $File)) { [IO.File]::Move($tmp, $File) }
    else {
      for ($n = 1; ; $n++) {                                        # a reader may hold the file for a moment
        try { [IO.File]::Replace($tmp, $File, $Bak); break }        # the new file keeps the old one's permissions
        catch { if ($n -ge 5 -or -not (Test-Path -LiteralPath $File)) { throw }; Start-Sleep -Milliseconds 400 }
      }
    }
    if ([Convert]::ToBase64String([IO.File]::ReadAllBytes($File)) -cne [Convert]::ToBase64String($Bytes)) { throw 'read back differs' }
  } catch {
    # a replace that stopped half way: the old file is $Bak, put it back
    if (-not (Test-Path -LiteralPath $File) -and (Test-Path -LiteralPath $Bak)) { try { [IO.File]::Move($Bak, $File) } catch { } }
    throw
  } finally { try { [IO.File]::Delete($tmp) } catch { } }           # no copy of the keys is left lying around
}
# True when the mark still describes the .env that is there.
function Test-Mark([string]$Dir) {
  if (-not (Test-Path -LiteralPath "$Dir\$KeyMark") -or -not (Test-Path -LiteralPath "$Dir\.env")) { return $false }
  $m = @([IO.File]::ReadAllLines("$Dir\$KeyMark")); $fi = Get-Item -LiteralPath "$Dir\.env" -Force
  return ($m.Count -ge 2 -and $m[0] -ceq "env $($fi.Length) $(([DateTimeOffset]$fi.LastWriteTimeUtc).ToUnixTimeSeconds())")
}
# Mark: the .env as it is now (size, time), the run that wrote it, and which of our variables have a value in it. No values.
function Write-Mark([string]$Dir, [string]$Text, [string]$Stamp) {
  $fi = Get-Item -LiteralPath "$Dir\.env" -Force
  $names = @($VarNames.Values | Where-Object { $Text -cmatch "(?m)^$_=[^\r\n]+" } | Sort-Object)
  [IO.File]::WriteAllLines("$Dir\$KeyMark", [string[]](@("env $($fi.Length) $(([DateTimeOffset]$fi.LastWriteTimeUtc).ToUnixTimeSeconds())", "stamp $Stamp") + $names))
}
# Reads every file first (nothing is written if any of them is bad), then writes one after the other; a bot without a .env is skipped, which is only fine for bot5.
# $Keys: variable name -> value. $OldVarBots: bots whose old variable LAOGOU_KIRO_API_KEY (the one their config uses today) also gets the gpt1 key.
function Set-Keys([string]$HermesDir, [string[]]$Bots, [System.Collections.IDictionary]$Keys, [string]$Stamp, [string[]]$OldVarBots = @()) {
  $enc = New-Object System.Text.UTF8Encoding($false, $true)   # strict: throws on invalid UTF-8
  $plan = [ordered]@{}
  foreach ($p in $OldVarBots) { if ($Bots -notcontains $p) { throw "$p is in -OldVarBots but not in -Profiles, nothing changed" } }
  if ($OldVarBots -and (-not $Keys.Contains($VarNames['gpt1']) -or $Keys.Contains($VarNames['kiro']))) { throw "-OldVarBots needs gpt1 and not kiro, nothing changed" }
  foreach ($p in $Bots) {
    $dir = Get-BotDir $HermesDir $p
    $f = "$dir\.env"
    if (-not (Test-Path -LiteralPath $f)) {
      if ($p -eq 'bot5') { "${p}: no .env, skipped (run this again once it is there)" }
      else { "${p}: FAILED, it has no .env; if a run was cut off, put the backup back with -Restore" }     # a live bot without .env is never fine
      continue
    }
    if (Test-Path -LiteralPath "$f.bak-$Stamp") { throw "EXISTS: $f.bak-$Stamp, pick another -Stamp, nothing changed" }
    try { $bytes = [IO.File]::ReadAllBytes($f) } catch { throw "${p}: cannot read .env ($(Short-Error $_)), nothing changed" }
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $off = if ($bom) { 3 } else { 0 }
    try { $t = $enc.GetString($bytes, $off, $bytes.Length - $off) } catch { throw "${p}: .env is not valid UTF-8, nothing changed" }
    $n = $t
    $mine = [ordered]@{}; foreach ($k in $Keys.Keys) { $mine[$k] = $Keys[$k] }
    if ($OldVarBots -contains $p) { $mine[$VarNames['kiro']] = $Keys[$VarNames['gpt1']] }
    foreach ($k in $mine.Keys) { try { $n = Set-EnvVar $n $k $mine[$k] } catch { throw "${p}: $($_.Exception.Message), nothing changed" } }
    $out = $enc.GetBytes($n)
    if ($bom) { $out = [byte[]](@(0xEF, 0xBB, 0xBF) + $out) }
    $plan[$p] = @{ dir = $dir; f = $f; out = [byte[]]$out; text = $n; same = ($n -ceq $t) }
  }
  foreach ($p in @($plan.Keys)) {
    $e = $plan[$p]
    Get-ChildItem -LiteralPath $e.dir -Force -Filter '.env.tmp-*' | ForEach-Object { try { [IO.File]::Delete($_.FullName) } catch { } }   # from a run that was cut off
    if ($e.same) {
      $word = 'already these values'
      if (Test-Mark $e.dir) { "${p}: $word"; continue }              # the mark keeps the stamp of the run that wrote it
    }
    else {
      try { Swap-File $e.f $e.out "$($e.f).bak-$Stamp"; $word = 'changed' }
      catch { "${p}: FAILED ($(Short-Error $_))" + $(if (Test-Path -LiteralPath $e.f) { ', its .env is the old one or complete' } else { "; $($e.f) IS MISSING" }); continue }
    }
    try { Write-Mark $e.dir $e.text $Stamp; "${p}: $word" } catch { "${p}: $word, but FAILED to write $KeyMark ($(Short-Error $_)); run again" }
  }
}
# Puts .env.bak-<Stamp> back for every bot that has one; the .env of now is kept as .env.bak-<Stamp>-undone-<time>. Refuses a bot whose .env
# is not the one that run wrote (changed since), or whose config.yaml already names one of the new variables, unless -Force.
function Restore-Env([string]$HermesDir, [string[]]$Bots, [string]$Stamp, [bool]$Force = $false) {
  $new = ($VarNames.Keys | Where-Object { $_ -ne 'kiro' } | ForEach-Object { [regex]::Escape($VarNames[$_]) }) -join '|'
  foreach ($p in $Bots) {
    $dir = Get-BotDir $HermesDir $p
    $f = "$dir\.env"; $bak = "$f.bak-$Stamp"
    if (-not (Test-Path -LiteralPath $bak)) { "${p}: no backup of this run, left alone"; continue }
    try {
      $old = [IO.File]::ReadAllBytes($bak)
      $there = Test-Path -LiteralPath $f
      if ($there -and [Convert]::ToBase64String([IO.File]::ReadAllBytes($f)) -ceq [Convert]::ToBase64String($old)) { "${p}: already restored"; continue }
      if ($there -and -not $Force) {
        $cfg = "$dir\config.yaml"
        if ((Test-Path -LiteralPath $cfg) -and [IO.File]::ReadAllText($cfg) -cmatch "(?m)^[^#\r\n]*key_env:\s*[`"']?($new)\b") { "${p}: REFUSED, its config.yaml uses the new variables; set_fallback.py rollback first"; continue }
        if (-not (Test-Mark $dir) -or @([IO.File]::ReadAllLines("$dir\$KeyMark"))[1] -cne "stamp $Stamp") { "${p}: REFUSED, its .env was changed after that run; look at it first"; continue }
      }
      Swap-File $f $old "$bak-undone-$(Get-Date -Format 'yyyyMMddHHmmss')"
      try { [IO.File]::Delete("$dir\$KeyMark") } catch { }          # its first line no longer fits anyway
      "${p}: restored"
    } catch { "${p}: FAILED ($(Short-Error $_))" + $(if (Test-Path -LiteralPath $f) { '' } else { "; $f IS MISSING" }) }
  }
}
