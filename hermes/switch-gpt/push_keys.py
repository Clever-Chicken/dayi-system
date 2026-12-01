#!/usr/bin/env python3
"""Mac side, run by the USER (decision 159): put the three relay keys into the bots' .env on the desktop.

  python3 hermes/switch-gpt/push_keys.py                    default, bot2, bot3, bot4, and bot5 if it already has a .env
  python3 hermes/switch-gpt/push_keys.py --check            only look at the files here (exist, permission 600, three different keys); sends nothing
  python3 hermes/switch-gpt/push_keys.py --new-only         add the three new variables, leave the old LAOGOU_KIRO_API_KEY alone
  python3 hermes/switch-gpt/push_keys.py --no-test          skip the test call
  python3 hermes/switch-gpt/push_keys.py --restore <stamp>  put the four existing bots' .env files from before that run back

Keys: ~/.config/laogou/opus, gpt1, gpt2, one line each, chmod 600. They go over ssh stdin to set_key.ps1, never into a command line; this
script and the desktop print only their lengths. Two things change in each .env: three new variables (LAOGOU_OPUS_API_KEY,
LAOGOU_GPT1_API_KEY, LAOGOU_GPTBK_API_KEY = gpt2), which no bot uses yet, and, for the four existing bots, the old variable
LAOGOU_KIRO_API_KEY, which their config uses today (gpt-6.2-sol), gets the gpt1 key so that they keep answering. config.yaml is not touched.
Before that each key makes one very small call to the relay with its model (in case two files were mixed up); key in the header only.
Every changed .env is first kept as .env.bak-<stamp>. Hermes reads .env again for every message, so nothing has to be restarted for this
(measured offline with Hermes' own functions, see README).
Refuses to run without a terminal, so that only the user can start it, and asks before it writes.
Tests: test_push_keys.py."""
import json, os, re, stat, subprocess, sys, threading, time, urllib.error, urllib.request
DIR = os.path.expanduser("~/.config/laogou")
IDS = ("opus", "gpt1", "gpt2")                  # same ids as hermes/fallback_plan.py and env_lib.ps1
MODELS = {"opus": "claude-opus-5-5", "gpt1": "gpt-6.2-sol", "gpt2": "gpt-6.2-sol"}
BASE_URL = "https://api.laogou.org/v1"
OLD_BOTS = "default,bot2,bot3,bot4"              # their config uses LAOGOU_KIRO_API_KEY today
BOTS = OLD_BOTS + ",bot5"
HERE = os.path.dirname(os.path.abspath(__file__))
SHAPE = re.compile(r"[A-Za-z0-9._-]{8,200}\Z")
STAMP = re.compile(r"key-[0-9]{8}-[0-9]{6}\Z")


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
        with open(f, encoding="utf-8-sig", errors="replace") as fh:
            k = fh.read(4096).strip()
        if not SHAPE.match(k):
            raise SystemExit(f"{f} 里不像一个 key（长度 {len(k)}）：要一行，不带引号和变量名")
        if k in keys.values():
            raise SystemExit(f"{i} 和前面某个文件是同一个 key，检查一下是不是存错了")
        keys[i] = k
    return keys


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another host."""
    def redirect_request(self, *a, **k):
        return None


def test_call(i, key, base_url=None):
    """'' when the key answers with its model, else what went wrong (never the key, never the server's text)."""
    body = {"model": MODELS[i], "messages": [{"role": "user", "content": "回一个字：好"}], "reasoning_effort": "low", "stream": True}
    req = urllib.request.Request((base_url or BASE_URL) + "/chat/completions", data=json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "text/event-stream", "User-Agent": "OpenAI/Python 2.8.0"})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(req, timeout=90) as r:
            for line in r:
                if line.startswith(b"data:") and b'"choices"' in line:
                    return ""
        return "没有回复"
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}" + ("（key 不对或作废）" if e.code == 401 else "（这个 key 用不了这个模型，或没额度）" if e.code in (402, 403, 404) else "")
    except Exception as e:   # noqa: BLE001
        return type(e).__name__


def remote_dir(stamp):
    return f"qa_{stamp}"                          # one folder per run, so that two runs cannot remove each other's scripts


def remote_cmd(args, stamp):
    d = f'"$env:TEMP\\{remote_dir(stamp)}"'
    script = f'"$env:TEMP\\{remote_dir(stamp)}\\set_key.ps1"'
    return (f"if (-not (Test-Path {script})) {{ 'set_key.ps1 is not there'; exit 1 }}; "      # else powershell would read the keys as commands
            f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File {script} {args} -Stamp {stamp}; "
            f"$c = $LASTEXITCODE; if ($null -eq $c) {{ $c = 1 }}; Remove-Item {d} -Recurse -Force; exit $c")


def set_args(new_only=False):
    return f"-Profiles {BOTS} -Vars {','.join(IDS)}{'' if new_only else ' -OldVarBots ' + OLD_BOTS} -FromStdin"


def copy_scripts(stamp):
    try:
        subprocess.run(["ssh", "win", f"New-Item -ItemType Directory -Force \"$env:TEMP\\{remote_dir(stamp)}\" | Out-Null"], check=True, stdin=subprocess.DEVNULL, timeout=60)
        subprocess.run(["scp", "-q", os.path.join(HERE, "set_key.ps1"), os.path.join(HERE, "env_lib.ps1"), f"win:AppData/Local/Temp/{remote_dir(stamp)}/"],
                       check=True, stdin=subprocess.DEVNULL, timeout=60)
    except (subprocess.SubprocessError, OSError) as exc:
        raise SystemExit(f"连不上台式机（{type(exc).__name__}），什么都没改") from None


def run(cmd, data, timeout=180):
    """Runs the remote command, shows its lines as they come. (lines, True when it ended with DONE)"""
    lines, killer = [], None
    p = subprocess.Popen(["ssh", "win", cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        killer = threading.Timer(timeout, p.kill)
        killer.start()
        try:
            p.stdin.write(data)
            p.stdin.close()
        except OSError:
            pass
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                print("  " + line, flush=True)
                lines.append(line)
        rc = p.wait()
    except KeyboardInterrupt:
        p.kill()
        print("\n中断了")
        rc = 1
    finally:
        if killer:
            killer.cancel()
    return lines, rc == 0 and bool(lines) and lines[-1] == "DONE"


def yes(question):
    try:
        return input(question + "输入 y 再回车，其他都取消：").strip().lower() == "y"
    except (EOFError, KeyboardInterrupt):
        print()
        return False


def restore(stamp, force):
    print(f"把各机器人的 .env 退回到 {stamp} 那次之前，也就是退回旧的 key：旧 key 已经作废的话，机器人会答不了题。")
    if not yes(""):
        print("没动"); return 1
    copy_scripts(stamp)
    lines, ok = run(remote_cmd(f"-Profiles {OLD_BOTS} -Restore{' -Force' if force else ''}", stamp), b"")
    part = [l.split(":")[0] for l in lines if "no backup" in l]
    print(("退回了" if ok and not part else "只退了一部分" if ok else "没全退回，看上面 REFUSED、FAILED 那几行")
          + (f"：{'、'.join(part)} 不是那一次写的，要用那一次的 stamp 再退" if part else ""))
    return 0 if ok and not part else 1


def main(argv):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise SystemExit("要在终端里由用户自己运行")
    if argv[:1] == ["--restore"]:
        if len(argv) not in (2, 3) or not STAMP.match(argv[1]) or argv[2:] not in ([], ["--force"]):
            raise SystemExit("写法：--restore key-20261202-093000（那一次打印的 stamp）")
        return restore(argv[1], argv[2:] == ["--force"])
    if set(argv) - {"--check", "--new-only", "--no-test"}:
        raise SystemExit(__doc__)
    keys = load()
    for i in IDS:
        print(f"{i}: 长度 {len(keys[i])}")
    if "--check" in argv:
        print("三个文件都好，没有发送"); return 0
    if "--no-test" not in argv:
        wrong = {}
        for i in IDS:
            why = test_call(i, keys[i])
            print(f"{i} 试调 {MODELS[i]}：{why or '通'}", flush=True)
            if why:
                wrong[i] = why
        if wrong and not yes(f"{'、'.join(wrong)} 没试通，可能是文件存反了、key 作废或没额度。仍然要写吗？"):
            print("没动"); return 1
    new_only = "--new-only" in argv
    print("要写进 default、bot2、bot3、bot4 的 .env（bot5 有 .env 才写）：三个新变量"
          + ("" if new_only else "，另外把 default、bot2、bot3、bot4 现在在用的 LAOGOU_KIRO_API_KEY 换成 gpt1"))
    if not yes(""):
        print("没动"); return 1
    stamp = time.strftime("key-%Y%m%d-%H%M%S", time.gmtime(time.time() + 8 * 3600))     # 北京时间
    undo = f"python3 hermes/switch-gpt/push_keys.py --restore {stamp}"
    copy_scripts(stamp)
    print(f"这一次的 stamp：{stamp}（退回用：{undo}）", flush=True)
    _, ok = run(remote_cmd(set_args(new_only), stamp), ("".join(f"{i}={keys[i]}\n" for i in IDS) + "end\n").encode("ascii"))
    print("写好了" if ok else f"没写全。再运行一次：写好的会显示 already，没写的会补上。这一次写了的要退回：{undo}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
