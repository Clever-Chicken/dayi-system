"""Replace one profile's config.yaml model.default line as text (no YAML re-dump).
python set_model.py <profile> <old> <new>      profile: default | bot2 | bot3 | bot4 | bot5
Refuses unless exactly one line matches and the parsed diff is model.default only."""
import hashlib, os, sys
H = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
sys.path.insert(0, os.path.join(H, "hermes-agent"))
import hermes_bootstrap  # noqa
import hermes_yaml as yaml
prof, old, new = sys.argv[1], sys.argv[2], sys.argv[3]
CFG = os.path.join(H, "config.yaml") if prof == "default" else os.path.join(H, "profiles", prof, "config.yaml")
with open(CFG, "rb") as fh:
    raw = fh.read().decode("utf-8")
lines = raw.split("\n")
hits = [i for i, l in enumerate(lines) if l.rstrip("\r") == f'  default: "{old}"']
if len(hits) != 1:
    raise SystemExit(f"{prof}: expected 1 line, found {len(hits)}")
i = hits[0]
cr = "\r" if lines[i].endswith("\r") else ""
lines[i] = f'  default: "{new}"' + cr
out = "\n".join(lines)
a, b = yaml.safe_load(raw), yaml.safe_load(out)
diff = [k for k in set(a) | set(b) if a.get(k) != b.get(k)]
changed = {k for k in set(a["model"]) | set(b["model"]) if a["model"].get(k) != b["model"].get(k)}
if diff != ["model"] or changed != {"default"} or b["model"]["default"] != new:
    raise SystemExit(f"{prof}: unexpected diff {diff} {changed}, nothing written")
tmp = CFG + ".swtmp"
with open(tmp, "wb") as fh:
    fh.write(out.encode("utf-8"))
os.replace(tmp, CFG)
print(prof, "line", i + 1, a["model"]["default"], "->", b["model"]["default"], "sha256", hashlib.sha256(out.encode("utf-8")).hexdigest()[:16])
