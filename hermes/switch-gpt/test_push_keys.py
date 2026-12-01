#!/usr/bin/env python3
"""Tests of push_keys.py with fake keys only: python3 -I hermes/switch-gpt/test_push_keys.py [--desktop]

On the Mac: key files, arguments, prompts in a pseudo terminal with a fake HOME and fake ssh / scp that record what they get, the test call
against a fake relay on 127.0.0.1. --desktop also runs the real ssh route (Mac -> sshd -> outer PowerShell -> powershell -> set_key.ps1) into a
throw-away folder on the desktop. Never touches ~/.config/laogou or a real .env."""
import http.server, importlib.util, os, pty, select, subprocess, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
PK = os.path.join(HERE, "push_keys.py")
spec = importlib.util.spec_from_file_location("push_keys", PK)
sys.dont_write_bytecode = True
pk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pk)
K = {"opus": "fake-op-1", "gpt1": "fake-g1-1", "gpt2": "fake-g2-1"}
SENT = "".join(f"{i}={K[i]}\n" for i in pk.IDS) + "end\n"
bad = []
def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not ok: bad.append(name)
def refused(name, d, want):
    try: pk.load(d); check(name, False)
    except SystemExit as e: check(name, want in str(e) and "fake-" not in str(e), str(e).replace(d, "DIR")[:60])


def files():
    d = tempfile.mkdtemp()
    def w(n, t, m=0o600):
        f = os.path.join(d, n); open(f, "w", encoding="utf-8").write(t); os.chmod(f, m)
    refused("key file missing", d, "没有")
    w("opus", K["opus"] + "\n"); w("gpt1", "﻿" + K["gpt1"]); w("gpt2", K["gpt1"] + "\n"); refused("same key twice", d, "同一个 key")
    w("gpt2", K["gpt2"], 0o644); os.chmod(os.path.join(d, "gpt2"), 0o644); refused("others may read it", d, "0o644")
    w("gpt2", 'export K="fake-g2-1"'); os.chmod(os.path.join(d, "gpt2"), 0o600); refused("not a bare key", d, "长度")
    w("gpt2", K["gpt2"] + "\n"); os.remove(os.path.join(d, "gpt1")); os.symlink(os.path.join(d, "opus"), os.path.join(d, "gpt1")); refused("symlink", d, "普通文件")
    os.remove(os.path.join(d, "gpt1")); w("gpt1", "﻿" + K["gpt1"])
    check("three good files (one with BOM, one without newline)", pk.load(d) == K)


class Relay(http.server.BaseHTTPRequestHandler):
    seen = []
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode(); key = self.headers["Authorization"]
        Relay.seen.append((self.path, key, body))
        if "redir" in self.path: self.send_response(302); self.send_header("Location", f"http://127.0.0.1:{self.server.server_address[1]}/other/chat/completions"); self.end_headers(); return
        if "g2" in key: self.send_response(401); self.end_headers(); self.wfile.write(b"bad key fake-g2-1"); return
        self.send_response(200); self.end_headers()
        self.wfile.write(b'data: {"choices":[{"delta":{"content":"x"}}]}\n\ndata: [DONE]\n\n' if "g1" in key else b"\n")


def relay():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Relay); threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    r = {i: pk.test_call(i, K[i], url) for i in pk.IDS}
    check("test call: good, rejected, empty, unreachable", r["gpt1"] == "" and r["gpt2"].startswith("HTTP 401") and r["opus"] == "没有回复" and pk.test_call("gpt1", K["gpt1"], "http://127.0.0.1:9") != "", str(r))
    n = len(Relay.seen); r3 = pk.test_call("gpt1", K["gpt1"], url + "/redir")
    check("test call: a redirect is not followed", r3 == "HTTP 302" and len(Relay.seen) == n + 1, r3)
    check("test call: right model each time, key only in the header", ['"model": "claude-opus-5-5"' in Relay.seen[0][2], '"model": "gpt-6.2-sol"' in Relay.seen[1][2]] == [True, True]
          and not any("fake-" in p + b for p, _, b in Relay.seen) and "fake-" not in str(r))


def terminal():
    d = tempfile.mkdtemp(); os.makedirs(d + "/.config/laogou"); os.makedirs(d + "/bin")
    for n, v in K.items():
        f = f"{d}/.config/laogou/{n}"; open(f, "w").write(v + "\n"); os.chmod(f, 0o600)
    for n in ("ssh", "scp"):
        open(f"{d}/bin/{n}", "w").write(f'#!/bin/sh\necho "{n} $*" >> {d}/argv\ncase "$*" in *FromStdin*) cat > {d}/stdin; echo "default: changed"; [ -f {d}/hang ] && sleep 30; '
                                        f'[ -f {d}/fail ] && {{ echo "bot4: FAILED (IOException)"; exit 1; }}; echo DONE;; *Restore*) echo "default: restored"; [ -f {d}/part ] && echo "bot2: no backup of this run, left alone"; echo DONE;; esac\n')
        os.chmod(f"{d}/bin/{n}", 0o755)
    def go(args, feed=None, flag=None, ctrl_c=False):
        for x in ("hang", "fail", "part", "argv", "stdin"):
            if os.path.exists(f"{d}/{x}"): os.remove(f"{d}/{x}")
        open(d + "/argv", "w").close()
        if flag: open(f"{d}/{flag}", "w").close()
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update(HOME=d, PATH=f"{d}/bin:/usr/bin:/bin"); os.execv("/usr/bin/python3", ["python3", "-I", PK, *args])
        out, t, fed, hit = b"", time.time(), False, False
        while time.time() - t < 20:
            if select.select([fd], [], [], 0.3)[0]:
                try: b = os.read(fd, 4096)
                except OSError: break
                if not b: break
                out += b
            if not fed and "回车".encode() in out and feed is not None: os.write(fd, feed); fed = True
            if ctrl_c and not hit and b"default: changed" in out: os.write(fd, b"\x03"); hit = True
        rc = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        o, av = out.decode("utf-8", "replace"), open(d + "/argv").read()
        if "fake-" in o or "fake-" in av: check(f"no key on screen or in a command line {args}", False)
        return rc, o, av
    nt = ["--no-test"]
    rc, o, av = go(["--check"]); check("--check sends nothing", rc == 0 and not av and "长度 9" in o)
    rc, o, av = go(nt, b"n\n"); check("anything but y: nothing sent", rc == 1 and not av and "没动" in o)
    rc, o, av = go(nt, b"y\n"); check("y: written, stamp and the way back are shown", rc == 0 and open(d + "/stdin").read() == SENT and "写好了" in o and "--restore key-" in o and "-OldVarBots default,bot2,bot3,bot4 " in av)
    rc, o, av = go(nt + ["--new-only"], b"y\n"); check("--new-only leaves the old variable alone", rc == 0 and "OldVarBots" not in av and "LAOGOU_KIRO" not in o)
    rc, o, av = go(nt, b"y\n", "fail"); check("half way: says so, shows who failed and how to go back", rc == 1 and "bot4: FAILED" in o and "没写全" in o and "--restore key-" in o)
    rc, o, av = go(nt, b"y\n", "hang", True); check("Ctrl-C half way: what was written and the stamp are on the screen", rc == 1 and "default: changed" in o and "--restore key-" in o and "Traceback" not in o)
    rc, o, av = go(["--restore", "key-20260101-000001"], b"y\n"); check("--restore warns about the old key and does it", rc == 0 and "作废" in o and "退回了" in o and "-Restore" in av and "key-20260101-000001" in av)
    rc, o, av = go(["--restore", "key-20260101-000001"], b"y\n", "part"); check("--restore of a run that wrote only some bots says so", rc == 1 and "只退了一部分：bot2" in o)
    for a in (["--restore"], ["--restore", "../x"], ["restore", "key-20260101-000001"], ["check"], ["--oops"], ["--check", "x"]):
        rc, o, av = go(a); check(f"refused: {' '.join(a)}", rc == 1 and not av)
    r = subprocess.run([sys.executable, "-I", PK], capture_output=True, text=True, stdin=subprocess.DEVNULL); check("no terminal: refused", r.returncode == 1 and "终端" in r.stderr)


def desktop():
    ssh = lambda c, **k: subprocess.run(["ssh", "win", c], capture_output=True, **k)
    home = ' -HermesHome "$env:TEMP\\pktest"'
    ssh('$h="$env:TEMP\\pktest"; New-Item -ItemType Directory -Force "$h\\profiles\\bot2","$h\\profiles\\bot3","$h\\profiles\\bot4" | Out-Null; '
        'foreach($p in "$h","$h\\profiles\\bot2","$h\\profiles\\bot3","$h\\profiles\\bot4"){ [IO.File]::WriteAllText("$p\\.env","A=1`r`nLAOGOU_KIRO_API_KEY=old`r`n") }')
    def go(args, stdin, stamp, copy=True):
        if copy: pk.copy_scripts(stamp)
        r = ssh(pk.remote_cmd(args + home, stamp), input=stdin)
        return r.returncode, r.stdout.decode("utf-8", "replace"), b"fake-" in r.stdout + r.stderr
    look = lambda: ssh('(Get-Content "$env:TEMP\\pktest\\profiles\\bot4\\.env") -join ";"; @(Get-ChildItem $env:TEMP -Filter "qa_key-*").Count').stdout.decode().split()
    s = "key-20260101-00000"
    rc, o, leak = go(pk.set_args(), SENT.encode(), s + "1")
    check("desktop: written, bot5 skipped, no key comes back", rc == 0 and o.strip().endswith("DONE") and o.count(": changed") == 4 and "bot5: no .env, skipped" in o and not leak)
    check("desktop: old variable = gpt1, three new ones, script folder removed", look() == ["A=1;LAOGOU_KIRO_API_KEY=fake-g1-1;LAOGOU_OPUS_API_KEY=fake-op-1;LAOGOU_GPT1_API_KEY=fake-g1-1;LAOGOU_GPTBK_API_KEY=fake-g2-1", "0"], str(look())[:60])
    rc, o, leak = go(pk.set_args(), SENT.encode(), s + "2"); check("desktop: again", rc == 0 and o.count("already these values") == 4 and not leak)
    rc, o, leak = go(pk.set_args(), SENT.encode()[:-6], s + "3"); check("desktop: cut-off input changes nothing", rc == 1 and "nothing changed" in o and not leak)
    rc, o, leak = go(f"-Profiles {pk.OLD_BOTS} -Restore", b"", s + "1"); check("desktop: restore", rc == 0 and o.count(": restored") == 4 and look()[0] == "A=1;LAOGOU_KIRO_API_KEY=old")
    rc, o, leak = go(pk.set_args(), SENT.encode(), s + "4", copy=False); check("desktop: script folder not there: fails, keys are not run as commands", rc == 1 and "is not there" in o and not leak)
    ssh('Remove-Item "$env:TEMP\\pktest" -Recurse -Force')


files(); relay(); terminal()
if "--desktop" in sys.argv: desktop()
print("ALL OK" if not bad else f"{len(bad)} FAILED: {bad}")
sys.exit(bool(bad))
