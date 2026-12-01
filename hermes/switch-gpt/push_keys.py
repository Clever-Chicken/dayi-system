#!/usr/bin/env python3
"""Mac side, run by the USER (decision 159): put the three relay keys into the bots' .env on the desktop.

  python3 hermes/switch-gpt/push_keys.py            default, bot2, bot3, bot4, and bot5 if it already has a .env
  python3 hermes/switch-gpt/push_keys.py --check    only look at the files here (exist, permission 600, three different keys); sends nothing

Keys: ~/.config/laogou/opus, gpt1, gpt2, one line each, chmod 600. They go over ssh stdin to set_key.ps1, never into a command line; this
script and the desktop print only their lengths. Every changed .env is first kept as .env.bak-<stamp>. Adding these variables changes
nothing yet: the bots use them only after set_fallback.py apply and a restart.
Refuses to run without a terminal, so that only the user can start it."""
import os, re, stat, subprocess, sys, time
DIR = os.path.expanduser("~/.config/laogou")
IDS = ("opus", "gpt1", "gpt2")                  # same ids as hermes/fallback_plan.py and env_lib.ps1
HERE = os.path.dirname(os.path.abspath(__file__))
SHAPE = re.compile(r"[A-Za-z0-9._-]{8,200}\Z")


def load(folder=DIR):
    """{id: key}; SystemExit with a message that never contains a key."""
    keys = {}
    for i in IDS:
        f = os.path.join(folder, i)
        try:
            st = os.lstat(f)
        except OSError:
            raise SystemExit(f"没有 {f}：先把 key 存进去（一行），再 chmod 600") from None
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            raise SystemExit(f"{f} 不是你自己的普通文件")
        if st.st_mode & 0o077:
            raise SystemExit(f"{f} 的权限是 {oct(stat.S_IMODE(st.st_mode))}，先执行 chmod 600 {f}")
        with open(f, encoding="utf-8", errors="replace") as fh:
            k = fh.read(4096).strip()
        if not SHAPE.match(k):
            raise SystemExit(f"{f} 里不像一个 key（长度 {len(k)}）：要一行，不带引号和变量名")
        if k in keys.values():
            raise SystemExit(f"{i} 和前面某个文件是同一个 key，检查一下是不是存错了")
        keys[i] = k
    return keys


def remote_cmd(stamp, home_arg=""):
    """home_arg is only for the offline test: ' -HermesHome "..."'."""
    return ("if (-not (Test-Path \"$env:TEMP\\qa_keys\\set_key.ps1\")) { 'set_key.ps1 is not there'; exit 1 }; "   # else powershell would read the keys as commands
            "powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File \"$env:TEMP\\qa_keys\\set_key.ps1\" "
            f"-Profiles default,bot2,bot3,bot4,bot5 -Vars {','.join(IDS)} -Stamp {stamp} -FromStdin{home_arg}; "
            "$c = $LASTEXITCODE; if ($null -eq $c) { $c = 1 }; Remove-Item \"$env:TEMP\\qa_keys\" -Recurse -Force; exit $c")


def main(argv):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("要在终端里由用户自己运行")
    keys = load()
    for i in IDS:
        print(f"{i}: 长度 {len(keys[i])}")
    if "--check" in argv:
        print("三个文件都好，没有发送"); return 0
    remote = "AppData/Local/Temp/qa_keys"
    try:
        subprocess.run(["ssh", "win", "New-Item -ItemType Directory -Force \"$env:TEMP\\qa_keys\" | Out-Null"], check=True, stdin=subprocess.DEVNULL, timeout=60)
        subprocess.run(["scp", "-q", os.path.join(HERE, "set_key.ps1"), os.path.join(HERE, "env_lib.ps1"), f"win:{remote}/"], check=True, stdin=subprocess.DEVNULL, timeout=60)
    except (subprocess.SubprocessError, OSError) as exc:
        raise SystemExit(f"连不上台式机（{type(exc).__name__}），什么都没改") from None
    stamp = time.strftime("key-%Y%m%d-%H%M%S")
    cmd = remote_cmd(stamp)
    try:
        r = subprocess.run(["ssh", "win", cmd], input=("".join(f"{i}={keys[i]}\n" for i in IDS) + "end\n").encode("ascii"),
                           stdout=subprocess.PIPE, timeout=180)
    except subprocess.TimeoutExpired:
        raise SystemExit("3 分钟没做完，断开了：再运行一次，已经写好的会显示 already") from None
    out = r.stdout.decode("utf-8", "replace").strip()
    print(out)
    ok = r.returncode == 0 and out.endswith("DONE")
    print("写好了" if ok else f"没写成（退出码 {r.returncode}），看上面的提示")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
