"""Deploy (or roll back) qq-forward-threads and the new SOUL.md on every Hermes bot (default, bot2-bot4, and bot5 once it exists).
Run on the desktop with Hermes' python. Does NOT restart the gateway (restart.ps1 does).

  python deploy.py deploy  --stamp 20261125 --plugin <dir> [--soul <file>]
  python deploy.py rollback --stamp 20261125
  python deploy.py soul --stamp 20261126 --soul <file>   (SOUL only, used by the skill's scripts/sync_hermes.sh)
Backups: %LOCALAPPDATA%\\hermes\\backups\\qa-<stamp>\\<profile>\\SOUL.md (+ plugin dir if it existed)."""
import argparse, json, os, shutil, subprocess, sys
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
PY = os.path.join(H, "tools", "python-3.14.9+20261021-win32-x64", "python.exe")
NAME = "qq-forward-threads"

def base(p): return H if p == "default" else os.path.join(H, "profiles", p)

PROFILES = ["default", "bot2", "bot3", "bot4"] + (["bot5"] if os.path.exists(os.path.join(base("bot5"), "config.yaml")) else [])

def cli(p, *args):
    env = dict(os.environ, HERMES_HOME=H, PYTHONIOENCODING="utf-8",
               PYTHONPATH=os.path.join(H, "hermes-agent"), HERMES_NONINTERACTIVE="1")
    cmd = [PY, "-m", "hermes_cli.main"] + ([] if p == "default" else ["-p", p]) + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=H, timeout=300, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout + r.stderr)[-600:]

def deploy(a):
    bk = os.path.join(H, "backups", f"qa-{a.stamp}")
    out = {}
    for p in PROFILES:
        b, d = base(p), os.path.join(bk, p)
        os.makedirs(d, exist_ok=True)
        soul = os.path.join(b, "SOUL.md")
        if os.path.exists(soul) and not os.path.exists(os.path.join(d, "SOUL.md")):
            shutil.copy2(soul, os.path.join(d, "SOUL.md"))
        pdst = os.path.join(b, "plugins", NAME)
        if os.path.exists(pdst) and not os.path.exists(os.path.join(d, NAME)):
            shutil.copytree(pdst, os.path.join(d, NAME))
        shutil.rmtree(pdst, ignore_errors=True)
        shutil.copytree(a.plugin, pdst, ignore=shutil.ignore_patterns("__pycache__"))
        if a.soul:
            shutil.copyfile(a.soul, soul)
        code, txt = cli(p, "plugins", "enable", NAME)
        out[p] = {"enable_exit": code, "enable_out": txt.strip()[-300:], "soul_written": bool(a.soul)}
    print(json.dumps(out, ensure_ascii=False, indent=1))

def rollback(a):
    bk = os.path.join(H, "backups", f"qa-{a.stamp}")
    out = {}
    for p in PROFILES:
        b, d = base(p), os.path.join(bk, p)
        if not os.path.isdir(d):             # this bot is newer than the backup: nothing to go back to, leave it alone
            out[p] = {"skipped": f"no backup in {d}"}
            continue
        had = os.path.exists(os.path.join(d, NAME))      # the plugin was there (and enabled) before this deploy
        if not had: code, txt = cli(p, "plugins", "disable", NAME)
        shutil.rmtree(os.path.join(b, "plugins", NAME), ignore_errors=True)
        if had:
            shutil.copytree(os.path.join(d, NAME), os.path.join(b, "plugins", NAME))
            code, txt = cli(p, "plugins", "enable", NAME)
        if os.path.exists(os.path.join(d, "SOUL.md")):
            shutil.copy2(os.path.join(d, "SOUL.md"), os.path.join(b, "SOUL.md"))
        out[p] = {"plugin": "enabled" if had else "disabled", "exit": code, "out": txt.strip()[-200:], "soul_restored": os.path.exists(os.path.join(d, "SOUL.md"))}
    print(json.dumps(out, ensure_ascii=False, indent=1))

def soul_only(a):
    bk = os.path.join(H, "backups", f"soul-{a.stamp}")
    for p in PROFILES:
        d = os.path.join(bk, p); os.makedirs(d, exist_ok=True)
        soul = os.path.join(base(p), "SOUL.md")
        if os.path.exists(soul) and not os.path.exists(os.path.join(d, "SOUL.md")):
            shutil.copy2(soul, os.path.join(d, "SOUL.md"))
        shutil.copyfile(a.soul, soul)
    print(json.dumps({"written": PROFILES, "backup": bk}))

ap = argparse.ArgumentParser()
ap.add_argument("action", choices=["deploy", "rollback", "soul"])
ap.add_argument("--stamp", required=True)
ap.add_argument("--plugin")
ap.add_argument("--soul")
a = ap.parse_args()
{"deploy": deploy, "rollback": rollback, "soul": soul_only}[a.action](a)
