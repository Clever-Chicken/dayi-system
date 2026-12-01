# Functions shared by set_key.ps1, set_bot_env.ps1 and test_set_key.ps1. No param block, nothing runs when it is dot-sourced.
# Never prints a value. A .env is read, changed in memory, written to a temp file next to it, swapped in atomically and read back.
$VarNames = @{ opus = 'LAOGOU_OPUS_API_KEY'; gpt1 = 'LAOGOU_GPT1_API_KEY'; gpt2 = 'LAOGOU_GPTBK_API_KEY'; kiro = 'LAOGOU_KIRO_API_KEY' }   # ids as in hermes\fallback_plan.py
$KeyMark = '.qa-keys'          # for set_fallback.py: size and time of the .env as it was written, then the names that were set; no values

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
# Reads every file first (nothing is written if any of them is bad), then writes. $Keys: variable name -> value. Returns status lines.
function Set-Keys([string]$HermesDir, [string[]]$Bots, [System.Collections.IDictionary]$Keys, [string]$Stamp) {
  $enc = New-Object System.Text.UTF8Encoding($false, $true)   # strict: throws on invalid UTF-8
  $plan = [ordered]@{}
  foreach ($p in $Bots) {
    $dir = Get-BotDir $HermesDir $p
    $f = "$dir\.env"
    if (-not (Test-Path -LiteralPath $f)) { throw "NOT FOUND: $f, nothing changed" }
    if (Test-Path -LiteralPath "$f.bak-$Stamp") { throw "EXISTS: $f.bak-$Stamp, pick another -Stamp, nothing changed" }
    $bytes = [IO.File]::ReadAllBytes($f)
    $bom = ($bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF)
    $off = if ($bom) { 3 } else { 0 }
    try { $t = $enc.GetString($bytes, $off, $bytes.Length - $off) } catch { throw "$f is not valid UTF-8, nothing changed" }
    $n = $t
    foreach ($k in $Keys.Keys) { try { $n = Set-EnvVar $n $k $Keys[$k] } catch { throw "${p}: $($_.Exception.Message), nothing changed" } }
    $out = $enc.GetBytes($n)
    if ($bom) { $out = [byte[]](@(0xEF, 0xBB, 0xBF) + $out) }
    $plan[$p] = @{ dir = $dir; f = $f; out = [byte[]]$out; same = ($n -ceq $t) }
  }
  foreach ($p in @($plan.Keys)) {
    $e = $plan[$p]
    try {
      if ($e.same) { "${p}: already these values" }
      else {
        $tmp = "$($e.f).tmp-$Stamp"
        [IO.File]::WriteAllBytes($tmp, $e.out)
        for ($n = 1; ; $n++) {                                        # a reader may hold the file for a moment
          try { [IO.File]::Replace($tmp, $e.f, "$($e.f).bak-$Stamp"); break }   # the new file keeps the old one's permissions
          catch { if ($n -ge 5 -or -not (Test-Path -LiteralPath $e.f)) { throw }; Start-Sleep -Milliseconds 400 }
        }
        $back = [IO.File]::ReadAllBytes($e.f)
        if ([Convert]::ToBase64String($back) -cne [Convert]::ToBase64String($e.out)) { throw 'read back differs' }
        "${p}: changed"
      }
      $mark = "$($e.dir)\$KeyMark"
      $names = @(); if (Test-Path -LiteralPath $mark) { $names = @([IO.File]::ReadAllLines($mark)) }
      $fi = Get-Item -LiteralPath $e.f -Force
      $stat = "env $($fi.Length) $(([DateTimeOffset]$fi.LastWriteTimeUtc).ToUnixTimeSeconds())"
      [IO.File]::WriteAllLines($mark, [string[]](@($stat) + @($names + @($Keys.Keys) | Where-Object { $_ -and $_ -notlike 'env *' } | Select-Object -Unique)))
    } catch {
      $why = $_.Exception.GetType().Name
      # a replace that stopped half way: the old file is the backup, put it back; then no copy of the keys is left lying around
      if (-not (Test-Path -LiteralPath $e.f) -and (Test-Path -LiteralPath "$($e.f).bak-$Stamp")) { Move-Item -LiteralPath "$($e.f).bak-$Stamp" -Destination $e.f }
      "${p}: FAILED ($why)" + $(if (Test-Path -LiteralPath $e.f) { '' } else { "; $($e.f) IS MISSING" })
    } finally { Remove-Item -LiteralPath "$($e.f).tmp-$Stamp" -Force -ErrorAction SilentlyContinue }
  }
}
