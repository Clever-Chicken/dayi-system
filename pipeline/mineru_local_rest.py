"""Finish images the cloud refused, one at a time with local MinerU (an empty page fails a whole batch).
python3 -I mineru_local_rest.py  (run from anywhere; reads raw/mineru/hash_paths.json)"""
import json, subprocess, sys
from pathlib import Path
from PIL import Image
M = Path(__file__).resolve().parent.parent / "data/raw/mineru"
EXP = Path("/Users/shaohongji/Documents/QQChatExporter/exports")
PARSE = Path.home() / ".claude/skills/cli-anything-mineru/scripts/parse_auto.py"
hp = json.loads((M / "hash_paths.json").read_text())
def record(k, md, engine):
    (M / f"{k}.md").write_text(md, encoding="utf-8")
    src = EXP / hp[k][0]; w, h = Image.open(src).size
    with (M / "index.jsonl").open("a") as fh:
        fh.write(json.dumps({"md5": k, "chars": len(md), "rot": 0, "engine": engine, "ext": src.suffix.lower(), "w": w, "h": h}) + "\n")
left = [k for k in hp if not (M / f"{k}.md").exists()]
for k in left:  # reuse outputs a failed batch already produced
    md = M / "_runs_local" / k / "markdown.md"
    if md.exists() and md.read_text(encoding="utf-8").strip():
        record(k, md.read_text(encoding="utf-8"), "local")
left = [k for k in hp if not (M / f"{k}.md").exists()]
print("one by one:", len(left), flush=True)
for k in left:
    f = next(M.glob(f"_stage/{k}.*"))
    p = subprocess.run([sys.executable, str(PARSE), str(f), "-o", str(M / "_runs_local1"), "--local-only"], capture_output=True, text=True)
    md = M / "_runs_local1" / k / "markdown.md"
    text = md.read_text(encoding="utf-8") if md.exists() else ""
    record(k, text, "local" if text.strip() else "empty")
    print(k, len(text), flush=True)
print("done")
