# Restart the Hermes gateway outside the SSH job (Windows OpenSSH kills its child tree on exit).
# Output: %TEMP%\qa_restart.log
$h = "$env:LOCALAPPDATA\hermes"
$py = "$h\tools\python-3.14.9+20261021-win32-x64\python.exe"
$cmd = "cmd.exe /c set HERMES_HOME=$h&& set PYTHONIOENCODING=utf-8&& set PYTHONPATH=$h\hermes-agent&& cd /d $h&& `"$py`" -m hermes_cli.main gateway restart > `"$env:TEMP\qa_restart.log`" 2>&1"
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd }
"restart launched: pid=$($r.ProcessId) rc=$($r.ReturnValue)"
