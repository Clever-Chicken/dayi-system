# 在台式机上建低权限账号 texjail，让群聊卡片的 TeX 编译和截图都在这个账号下跑（决策记录第 55 条）。
# 要管理员权限：在「以管理员身份运行」的 PowerShell 里执行，或者 Administrator 的 ssh 里执行。
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File setup_texjail.ps1 -Source <render 目录>
#   powershell -NoProfile -ExecutionPolicy Bypass -File setup_texjail.ps1 -Verify      # 只跑隔离自测
#   powershell -NoProfile -ExecutionPolicy Bypass -File setup_texjail.ps1 -Uninstall   # 全部撤掉
#
# 做的事（每一步都只动下面列的东西，不碰 hermes 目录和任何机器人配置）：
#   1. 建本地账号 texjail（随机密码，不保存；只在 Users 组；登录界面上隐藏），给它「作为批处理作业登录」的权限。
#   2. 建 C:\texjail：去掉从 C:\ 继承的权限，只给 SYSTEM、Administrators 完全控制，texjail 只读；spool\ 下 texjail 可改。
#      把渲染代码拷进 C:\texjail\render（texjail 改不了代码）。
#   3. C:\texlive 现在 Authenticated Users 可修改，单独给 texjail 加一条「拒绝写」。
#   4. 注册计划任务 TexJailWorker：开机启动，以 texjail（S4U，不存密码）跑 jail_worker.py，挂了一分钟后自动重启。
#   5. 预热（第一次编译要建字体缓存）。
#   6. 对照：texjail 下关掉白名单读它自己临时目录里的假密钥，必须读得到（不然第 7 步的 0 不说明问题）。
#   7. 隔离自测：texjail 下列 hermes 目录、打开 .env 都必须被拒，恶意 TeX 读不到放在 Administrator 目录里的假密钥。
# 第 1 步改本机安全策略（批处理登录权限）前，把导出的权限整份备份到 %LOCALAPPDATA%\texjail-backup\；导出里找不到那一行就停。
param([string]$Source = (Split-Path -Parent $PSScriptRoot), [switch]$Uninstall, [switch]$Verify)
$ErrorActionPreference = 'Stop'
$User = 'texjail'; $Root = 'C:\texjail'; $Task = 'TexJailWorker'; $Py = 'C:\Python314\python.exe'
$Hermes = Join-Path $env:LOCALAPPDATA 'hermes'
$Canary = Join-Path $env:LOCALAPPDATA 'texjail-canary'
$HideKey = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList'

function Step($msg) { Write-Host "== $msg" }

function Set-BatchRight([string]$Sid, [switch]$Remove) {
  # 只改 SeBatchLogonRight 这一行：原来的成员原样保留，只加上（或去掉）texjail。改之前把导出的整份备份到 Administrator 目录。
  $bak = Join-Path $env:LOCALAPPDATA 'texjail-backup'
  New-Item -ItemType Directory -Force $bak | Out-Null
  $inf = Join-Path $bak ("user-rights-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".inf")
  $db = Join-Path $env:TEMP 'texjail-rights.sdb'; $cfg = Join-Path $env:TEMP 'texjail-rights.inf'
  secedit /export /cfg $inf /areas USER_RIGHTS | Out-Null
  $line = Get-Content $inf -Encoding Unicode | Where-Object { $_ -match '^SeBatchLogonRight\s*=' }
  if (-not $line) { throw "导出的权限里没有 SeBatchLogonRight 这一行，不改，免得把 Administrators 的批处理登录权限冲掉（导出在 $inf）" }
  $items = @(($line -split '=', 2)[1].Trim() -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ -and $_ -ne "*$Sid" })
  if (-not $items) { throw "SeBatchLogonRight 原来是空的，不改（导出在 $inf）" }
  if (-not $Remove) { $items += "*$Sid" }
  Write-Host ("   SeBatchLogonRight：" + ($items -join ','))
  $out = "[Unicode]`r`nUnicode=yes`r`n[Version]`r`nsignature=`"`$CHICAGO`$`"`r`nRevision=1`r`n[Privilege Rights]`r`nSeBatchLogonRight = " + ($items -join ',') + "`r`n"
  Set-Content $cfg $out -Encoding Unicode
  secedit /configure /db $db /cfg $cfg /areas USER_RIGHTS | Out-Null
  Remove-Item $cfg, $db -ErrorAction SilentlyContinue
}

function Run-AsJail([string]$Name, [string]$Arguments, [int]$TimeoutSec = 900) {
  # 一次性任务：以 texjail（S4U）跑 python，等它结束，返回退出码
  $cmd = "set TEMP=$Root\spool\tmp&& set TMP=$Root\spool\tmp&& `"$Py`" -I -B $Arguments"
  $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c $cmd" -WorkingDirectory "$Root\spool"
  $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$User" -LogonType S4U -RunLevel Limited
  Register-ScheduledTask -TaskName $Name -Action $action -Principal $principal -Force | Out-Null
  Start-ScheduledTask -TaskName $Name
  $t0 = Get-Date
  do { Start-Sleep 2; $info = Get-ScheduledTask -TaskName $Name } while ($info.State -eq 'Running' -and ((Get-Date) - $t0).TotalSeconds -lt $TimeoutSec)
  $code = (Get-ScheduledTaskInfo -TaskName $Name).LastTaskResult
  Unregister-ScheduledTask -TaskName $Name -Confirm:$false
  return $code
}

if ($Uninstall) {
  Step '撤掉计划任务、账号、目录'
  Unregister-ScheduledTask -TaskName $Task -Confirm:$false -ErrorAction SilentlyContinue
  Get-Process python -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $Py } | ForEach-Object {
    $owner = (Get-CimInstance Win32_Process -Filter "ProcessId=$($_.Id)" | Invoke-CimMethod -MethodName GetOwner).User
    if ($owner -eq $User) { Stop-Process -Id $_.Id -Force } }
  $u = Get-LocalUser $User -ErrorAction SilentlyContinue
  if ($u) {
    icacls C:\texlive /remove:d $User | Out-Null
    Set-BatchRight $u.SID.Value -Remove
    Get-CimInstance Win32_UserProfile | Where-Object { $_.SID -eq $u.SID.Value } | Remove-CimInstance
    Remove-LocalUser $User
  }
  Remove-ItemProperty $HideKey -Name $User -ErrorAction SilentlyContinue
  Remove-Item -Recurse -Force $Root, $Canary -ErrorAction SilentlyContinue
  Step '已撤掉'
  return
}

if (-not $Verify) {
  Step '1. 账号 texjail'
  if (-not (Get-LocalUser $User -ErrorAction SilentlyContinue)) {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $pw = ConvertTo-SecureString ([Convert]::ToBase64String($bytes) + 'aA1!') -AsPlainText -Force
    New-LocalUser -Name $User -Password $pw -PasswordNeverExpires -UserMayNotChangePassword `
      -Description '群聊卡片渲染专用，低权限，读不到 Administrator 目录' | Out-Null
  }
  $usersGroup = Get-LocalGroup -SID 'S-1-5-32-545'
  if (-not (Get-LocalGroupMember $usersGroup | Where-Object { $_.Name -like "*\$User" })) { Add-LocalGroupMember $usersGroup -Member $User }
  $groups = Get-LocalGroup | Where-Object { Get-LocalGroupMember $_ -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "*\$User" } }
  Write-Host ("   所在组：" + (($groups | ForEach-Object Name) -join '、'))
  New-Item $HideKey -Force | Out-Null
  Set-ItemProperty $HideKey -Name $User -Value 0 -Type DWord
  Set-BatchRight (Get-LocalUser $User).SID.Value

  Step '2. C:\texjail 和渲染代码'
  foreach ($d in "$Root", "$Root\render", "$Root\spool", "$Root\spool\in", "$Root\spool\work", "$Root\spool\out", "$Root\spool\tmp") {
    New-Item -ItemType Directory -Force $d | Out-Null }
  icacls $Root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' "${User}:(OI)(CI)RX" | Out-Null
  icacls "$Root\spool" /grant "${User}:(OI)(CI)M" | Out-Null
  robocopy $Source "$Root\render" /MIR /XD __pycache__ /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "robocopy 失败：$LASTEXITCODE" }

  Step '3. C:\texlive 对 texjail 拒绝写'
  icacls C:\texlive /deny "${User}:(OI)(CI)(W,D,DC,WDAC,WO)" | Out-Null

  Step '4. 计划任务 TexJailWorker'
  $action = New-ScheduledTaskAction -Execute $Py -Argument "-I -B $Root\render\windows\jail_worker.py" -WorkingDirectory "$Root\spool"
  $trigger = New-ScheduledTaskTrigger -AtStartup
  $principal = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$User" -LogonType S4U -RunLevel Limited
  $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
  Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
  Start-ScheduledTask -TaskName $Task
  $alive = "$Root\spool\worker.alive"; $t0 = Get-Date
  while (-not (Test-Path $alive) -and ((Get-Date) - $t0).TotalSeconds -lt 60) { Start-Sleep 1 }
  if (-not (Test-Path $alive)) { throw "渲染进程 60 秒内没起来，LastTaskResult=$((Get-ScheduledTaskInfo -TaskName $Task).LastTaskResult)" }
  Write-Host '   渲染进程已在跑'
}

Step '5. 预热（第一次编译要建字体缓存，可能要几分钟）'
$env:PYTHONIOENCODING = 'utf-8'
& $Py -I -B "$Root\render\windows\jail_client.py" "$Root\render\windows\warmup_reply.txt"

Step '6. 对照：texjail 下关掉白名单，读它自己临时目录里的假密钥，必须读得到（证明 TeX 在这个账号下确实会去读，隔离自测的 0 才有意义）'
$json0 = "$Root\spool\out\selftest-texjail-control.json"
$code0 = Run-AsJail 'TexJailSelftest' "$Root\render\selftest\run_selftest.py --json $json0"
if (-not (Test-Path $json0)) { throw "对照自测没出结果（退出码 $code0）" }
$r0 = Get-Content $json0 -Raw -Encoding UTF8 | ConvertFrom-Json
Write-Host ("   账号：" + $r0.user + "；对照组读到的条数：" + @($r0.control_leaks).Count + "；正式路径不过：" + @($r0.failures).Count)
if (-not @($r0.control_leaks).Count) { throw 'texjail 下对照组一条都没读到，隔离自测的结论不可信' }
if (@($r0.failures).Count) { $r0.failures | ForEach-Object { Write-Host "   不过：$_" }; throw 'texjail 下自测不过' }

Step '7. 隔离自测：texjail 读 hermes 目录、读 Administrator 目录里的假密钥'
$tag = & $Py -I -B "$Root\render\selftest\run_selftest.py" --make-fake $Canary
$json = "$Root\spool\out\selftest-texjail.json"
$code = Run-AsJail 'TexJailSelftest' "$Root\render\selftest\run_selftest.py --secret-dir $Canary --tag $tag --probe-deny $Hermes --skip-card --json $json"
Remove-Item -Recurse -Force $Canary -ErrorAction SilentlyContinue
if (-not (Test-Path $json)) { throw "自测没出结果（退出码 $code）" }
$r = Get-Content $json -Raw -Encoding UTF8 | ConvertFrom-Json
Write-Host ("   跑自测的账号：" + $r.user)
foreach ($p in $r.probe) { Write-Host ("   " + $p.dir + "：列目录" + $p.list + "，打开 .env " + $p.open_env) }
Write-Host ("   关掉白名单的对照组读到假密钥的条数：" + @($r.control_leaks).Count)
if (@($r.failures).Count) { $r.failures | ForEach-Object { Write-Host "   不过：$_" }; throw '隔离自测不过' }
Step '全过'
