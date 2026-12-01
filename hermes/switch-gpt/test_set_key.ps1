# Offline test of env_lib.ps1, set_key.ps1 and set_bot_env.ps1 with fake values in a throw-away folder. Never touches a real .env.
#   powershell -NoProfile -ExecutionPolicy Bypass -File test_set_key.ps1
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\env_lib.ps1"
$script:bad = 0
function Check($name, $ok) { if ($ok) { "OK   $name" } else { "FAIL $name"; $script:bad++ } }
function Throws([scriptblock]$b, [string]$like) { try { & $b | Out-Null; return $false } catch { return ($_.Exception.Message -like $like) } }
$h = Join-Path $env:TEMP ("sktest-" + [guid]::NewGuid().ToString('N'))
try {
  $crlf = "# c`r`nQQ_APP_ID=1`r`nLAOGOU_KIRO_API_KEY=old`r`nX=a=b`r`n"
  Check 'replace keeps the rest, $1 is literal' ((Set-EnvVar $crlf 'LAOGOU_KIRO_API_KEY' 'new$1') -ceq "# c`r`nQQ_APP_ID=1`r`nLAOGOU_KIRO_API_KEY=new`$1`r`nX=a=b`r`n")
  Check 'append keeps CRLF' ((Set-EnvVar $crlf 'LAOGOU_OPUS_API_KEY' 'k') -ceq ($crlf + "LAOGOU_OPUS_API_KEY=k`r`n"))
  Check 'append after a last line without newline' ((Set-EnvVar "A=1" 'B' '2') -match "^A=1\r?\nB=2\r?\n$")
  Check 'append keeps LF' ((Set-EnvVar "A=1`n" 'B' '2') -ceq "A=1`nB=2`n")
  Check 'a longer name is not touched' ((Set-EnvVar "LAOGOU_GPT1_API_KEY_OLD=1`n" 'LAOGOU_GPT1_API_KEY' 'k') -ceq "LAOGOU_GPT1_API_KEY_OLD=1`nLAOGOU_GPT1_API_KEY=k`n")
  Check 'a commented line is not touched' ((Set-EnvVar "#B=1`n" 'B' '2') -ceq "#B=1`nB=2`n")
  Check 'export, spaces and case are the same variable' ((Set-EnvVar "A=1`n export b = x`n" 'B' '2') -ceq "A=1`nB=2`n")
  Check 'twice: refused' (Throws { Set-EnvVar "B=1`nexport B=2`n" 'B' 'x' } '*2 times*')
  Check 'key shape' ((Test-Key 'fake-abc.DEF_123') -and -not (Test-Key 'a b c d e f g') -and -not (Test-Key "x`ny") -and -not (Test-Key '') -and -not (Test-Key 'short'))
  Check 'lists' (((Split-List @('default,BOT2 , bot3', 'bot2')) -join '|') -eq 'default|bot2|bot3')
  $k = Read-KeyLines "opus=fake-op-1`r`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend`n" @('opus', 'gpt1', 'gpt2')
  Check 'stdin lines: gpt2 is the GPTBK variable' ($k['LAOGOU_OPUS_API_KEY'] -ceq 'fake-op-1' -and $k['LAOGOU_GPT1_API_KEY'] -ceq 'fake-g1-1' -and $k['LAOGOU_GPTBK_API_KEY'] -ceq 'fake-g2-1')
  Check 'stdin: one missing' (Throws { Read-KeyLines "opus=fake-op-1`nend" @('opus', 'gpt1') } '*gpt1 is missing*')
  Check 'stdin: same key twice' (Throws { Read-KeyLines "opus=fake-op-1`ngpt1=fake-op-1`nend" @('opus', 'gpt1') } '*same key*')
  Check 'stdin: an odd line is refused and not echoed' (Throws { Read-KeyLines "fake-op-1`n" @('opus') } 'unexpected line on stdin, nothing changed')
  Check 'stdin: cut off before the end line' (Throws { Read-KeyLines "opus=fake-op-1`ngpt1=fake-g1-" @('opus', 'gpt1') } '*cut off*')
  Check 'stdin: something after the end line' (Throws { Read-KeyLines "opus=fake-op-1`nend`nx" @('opus') } '*after the end*')
  Check 'stdin: an empty value is refused' (Throws { Read-KeyLines "opus=`n" @('opus') } '*length 0*')
  New-Item -ItemType Directory -Force "$h\profiles\bot2", "$h\profiles\bot3", "$h\profiles\bot4", "$h\profiles\.staging-bot5" | Out-Null
  $enc = New-Object System.Text.UTF8Encoding($false)
  function W($p, $t) { [IO.File]::WriteAllBytes($p, $enc.GetBytes($t)) }
  W "$h\.env" $crlf; W "$h\profiles\bot2\.env" $crlf; W "$h\profiles\bot4\.env" $crlf
  [IO.File]::WriteAllBytes("$h\profiles\bot3\.env", [byte[]](@(0xEF, 0xBB, 0xBF) + $enc.GetBytes($crlf)))
  # the script itself over stdin, bot5 without .env yet
  $ps = { param($extra, $text) $text | powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\set_key.ps1" -HermesHome $h @extra 2>&1 | Out-String }
  $o = & $ps @('-Profiles', 'default,bot2,bot3,bot4,bot5', '-Stamp', 's1', '-FromStdin') "opus=fake-op-1`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend"
  Check 'script over stdin: four changed, bot5 skipped, no value printed' ($o -match 'default: changed' -and $o -match 'bot4: changed' -and $o -match 'bot5: no .env yet' -and $o -notmatch 'fake-' -and $o.Trim().EndsWith('DONE'))
  $t = [IO.File]::ReadAllText("$h\profiles\bot2\.env")
  Check 'three variables appended, the rest byte for byte' ($t -ceq ($crlf + "LAOGOU_OPUS_API_KEY=fake-op-1`r`nLAOGOU_GPT1_API_KEY=fake-g1-1`r`nLAOGOU_GPTBK_API_KEY=fake-g2-1`r`n"))
  Check 'BOM kept' ([IO.File]::ReadAllBytes("$h\profiles\bot3\.env")[0] -eq 0xEF)
  Check 'backup is the old file, no temp file left' ([IO.File]::ReadAllText("$h\profiles\bot2\.env.bak-s1") -ceq $crlf -and -not (Get-ChildItem "$h\profiles\bot2" -Force -Filter '*.tmp-*'))
  $m = Get-Content "$h\profiles\bot2\.qa-keys"; $fi = Get-Item "$h\profiles\bot2\.env" -Force
  Check 'mark file: size, time, names, no values' ($m[0] -eq "env $($fi.Length) $(([DateTimeOffset]$fi.LastWriteTimeUtc).ToUnixTimeSeconds())" -and ($m[1..3] -join ',') -eq 'LAOGOU_OPUS_API_KEY,LAOGOU_GPT1_API_KEY,LAOGOU_GPTBK_API_KEY' -and $m.Count -eq 4)
  $lock = [IO.File]::Open("$h\profiles\bot4\.env", 'Open', 'Read', 'None'); $was = $null
  try { $o = & $ps @('-Profiles', 'bot4', '-Vars', 'opus', '-Stamp', 'lk', '-FromStdin') "opus=fake-op-7`nend" } finally { $lock.Close() }
  Check 'a locked .env: nothing lost, no copy of the keys left' ($o -notmatch 'changed\r' -and (Test-Path "$h\profiles\bot4\.env") -and -not (Get-ChildItem "$h\profiles\bot4" -Force -Filter '*.tmp-*') -and (Get-Content "$h\profiles\bot4\.env" -Raw) -notmatch 'fake-op-7')
  $o = & $ps @('-Profiles', 'bot2', '-Stamp', 's2', '-FromStdin') "opus=fake-op-1`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend"
  Check 'again: already these values, no backup' ($o -match 'bot2: already' -and -not (Test-Path "$h\profiles\bot2\.env.bak-s2"))
  $o = & $ps @('-Profiles', 'bot2', '-Stamp', 's1', '-FromStdin') "opus=fake-op-2`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend"
  Check 'same stamp refused' ($o -match 'pick another -Stamp' -and $o -notmatch 'DONE')
  $o = & $ps @('-Profiles', 'bot2', '-Stamp', 's3') "opus=fake-op-1"
  Check 'piped without -FromStdin refused' ($o -match 'nothing changed')
  $o = & $ps @('-Profiles', 'bot2', '-Vars', 'foo', '-Stamp', 's3', '-FromStdin') "x"
  Check 'unknown variable refused' ($o -match "unknown variable 'foo'")
  $o = & $ps @('-Profiles', '..\x', '-Stamp', 's3', '-FromStdin') "opus=fake-op-1`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend"
  Check 'odd profile name refused' ($o -match 'bad profile name')
  W "$h\profiles\bot2\.env" ($crlf + "LAOGOU_OPUS_API_KEY=a`r`nLAOGOU_OPUS_API_KEY=b`r`n"); $before = [IO.File]::ReadAllText("$h\.env")
  $o = & $ps @('-Profiles', 'default,bot2', '-Vars', 'opus', '-Stamp', 's4', '-FromStdin') "opus=fake-op-9`nend"
  Check 'one bad file: none is written' ($o -match '2 times' -and [IO.File]::ReadAllText("$h\.env") -ceq $before)
  W "$h\profiles\.staging-bot5\.env" "QQ_APP_ID=5`r`n"
  $o = & $ps @('-Profiles', 'bot5', '-Stamp', 's5', '-FromStdin') "opus=fake-op-1`ngpt1=fake-g1-1`ngpt2=fake-g2-1`nend"
  Check 'bot5 staging used' ($o -match 'bot5: changed' -and (Get-Content "$h\profiles\.staging-bot5\.env" -Raw) -match 'LAOGOU_GPTBK_API_KEY=fake-g2-1')
  $be = { param($extra) powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\set_bot_env.ps1" -HermesHome $h @extra 2>&1 | Out-String }
  $o = & $be @('-AllowUser', '0123456789ABCDEF0123456789ABCDEF')
  Check 'allow user: written into this folder only' ($o -match 'bot5: changed' -and (Get-Content "$h\profiles\.staging-bot5\.env" -Raw) -match 'QQ_ALLOWED_USERS=0123456789ABCDEF0123456789ABCDEF')
  $o = & $be @('-AllowUser', 'zz'); Check 'allow user: malformed refused' ($o -match '32 hex')
  Remove-Item "$h\profiles\.staging-bot5" -Recurse -Force
  $o = & $be @(); Check 'no staging folder: refused' ($o -match 'no staging folder')
} catch { "FAIL exception: $($_.Exception.Message) at line $($_.InvocationInfo.ScriptLineNumber)"; $script:bad++ } finally { Remove-Item $h -Recurse -Force -ErrorAction SilentlyContinue }
if ($script:bad) { "$($script:bad) FAILED"; exit 1 } else { 'ALL OK' }
