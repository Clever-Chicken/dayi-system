"""Back up config.yaml of the given profiles to %LOCALAPPDATA%\\hermes\\backups\\<name>\\<profile>\\config.yaml and verify sha256.
python backup_cfg.py <backup-name> default bot2 bot3      (never touches .env)"""
import hashlib, os, shutil, sys
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
name, profiles = sys.argv[1], sys.argv[2:]
if not profiles:
    raise SystemExit("usage: backup_cfg.py <backup-name> <profile>...")
def cfg(p):
    return os.path.join(H, "config.yaml") if p == "default" else os.path.join(H, "profiles", p, "config.yaml")
for p in profiles:
    src = cfg(p)
    dst = os.path.join(H, "backups", name, p, "config.yaml")
    if os.path.exists(dst):
        raise SystemExit(f"{dst} already exists, refusing to overwrite")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    a = hashlib.sha256(open(src, "rb").read()).hexdigest()
    b = hashlib.sha256(open(dst, "rb").read()).hexdigest()
    print(p, "OK" if a == b else "MISMATCH", a[:16], dst)
    if a != b:
        raise SystemExit(1)
