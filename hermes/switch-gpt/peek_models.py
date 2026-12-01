"""Read-only. For default/bot2/bot3/bot4/bot5 (those that exist): config sha256, model/provider sections with secrets redacted,
and from .env only the NAMES of *_API_KEY / *_BASE_URL variables (never values)."""
import hashlib, json, os, re, sys
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
sys.path.insert(0, os.path.join(H, "hermes-agent"))
import hermes_bootstrap  # noqa
import hermes_yaml as yaml
SECRET = ("secret", "token", "key", "password", "passwd", "auth", "cookie", "credential")
SECRET_VAL = re.compile(r"(://[^/\s]*@)|([?&](key|token|sig|auth)[^=]*=)|(\bsk-)|([A-Za-z0-9_\-]{32,})", re.I)
def red(o, k=""):
    if any(s in str(k).lower() for s in SECRET):
        return f"<redacted env_ref={o.startswith('${')}>" if isinstance(o, str) else "<redacted>"
    if isinstance(o, str) and SECRET_VAL.search(o): return "<redacted by pattern>"
    if isinstance(o, dict): return {kk: red(v, kk) for kk, v in o.items()}
    if isinstance(o, list): return [red(v, k) for v in o[:20]]
    return o
for p in ("default", "bot2", "bot3", "bot4", "bot5"):
    d = H if p == "default" else os.path.join(H, "profiles", p)
    cf = os.path.join(d, "config.yaml")
    print("=====", p, cf)
    if not os.path.exists(cf):
        print("  no config"); continue
    raw = open(cf, "rb").read()
    print("  sha256", hashlib.sha256(raw).hexdigest()[:16], "size", len(raw))
    c = yaml.safe_load(raw.decode("utf-8"))
    for k in ("model", "providers", "custom_providers", "fallback_providers", "fallback_model"):
        if k in c: print(" ", k, json.dumps(red(c[k]), ensure_ascii=False, default=str)[:1200])
    lines = raw.decode("utf-8").split("\n")
    print("  model.default lines:", [i + 1 for i, l in enumerate(lines) if re.match(r'^  default: ', l.rstrip("\r"))])
    ef = os.path.join(d, ".env")
    if os.path.exists(ef):
        names = []
        for l in open(ef, "rb").read().decode("utf-8", "replace").split("\n"):
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]*)\s*=", l)
            if m and re.search(r"(API_KEY|BASE_URL)$", m.group(1)): names.append(m.group(1))
        print("  .env var names:", names)
    else:
        print("  .env: none")
