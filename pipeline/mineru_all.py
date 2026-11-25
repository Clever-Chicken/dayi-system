#!/usr/bin/env python3
"""Full MinerU pass over QQ export images, resumable.

python3 -I mineru_all.py [--exports DIR] [--batch 40] [--jobs 4] [--limit N]

- Picks every file in EXPORTS/resources/images except .gif, sticker-wrap
  references, and tiny images (max side < 200 px, almost always emoji).
- Dedupes by md5 of content. Result per image: raw/mineru/<md5>.md.
- Resumes: hashes that already have raw/mineru/<md5>.md are skipped.
- jpg/jpeg whose text (figure links and html stripped) is shorter than LOW_CHARS chars: rotate 90 and 270 with
  sips, parse both, keep the longest. Threshold from the 20-image trial:
  landscape whole-page shot gave 18 chars, handwriting 100-200.
- index: raw/mineru/index.jsonl (one line per hash, last line wins).
"""
import argparse, glob, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
sys.path.insert(0, str(HERE))
import qce_extract  # noqa: E402
from merge_mineru import plain_text  # noqa: E402  (text length without figure links / html)

PARSE = Path.home() / ".claude/skills/cli-anything-mineru/scripts/parse_auto.py"
LOW_CHARS = 80
MIN_SIDE = 200


def sticker_refs(exports):
    st, img = set(), set()
    for h in glob.glob(str(exports / "*.html")):
        _, raw = qce_extract.load(h)
        for x in raw:
            s = x["html"]
            st.update(re.findall(r'<span class="sticker-wrap"><img src="([^"]+)"', s))
            img.update(re.findall(r'<div class="image-content"><img src="([^"]+)"', s))
    return st - img


def dims(p):
    from PIL import Image
    try:
        with Image.open(p) as im:
            return im.size
    except Exception:
        return (0, 0)


def run_parse(files, outdir, jobs):
    cmd = [sys.executable, str(PARSE), *map(str, files), "-o", str(outdir), "--jobs", str(jobs), "--cloud-only"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    try:
        res = json.loads(p.stdout)
    except Exception:
        res = {"files": [], "failed": [{"error": (p.stdout + p.stderr)[-500:]}]}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exports", default="/Users/shaohongji/Documents/QQChatExporter/exports")
    ap.add_argument("--batch", type=int, default=40)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--reverse", action="store_true", help="walk the todo list from the end (run one forward and one reverse in parallel)")
    a = ap.parse_args()
    exports = Path(a.exports)
    out = DATA / "raw/mineru"
    stage = out / "_stage"
    runs = out / ("_runs_rev" if a.reverse else "_runs")  # parse_auto keeps per-worker temp dirs under -o
    for d in (out, stage, runs):
        d.mkdir(parents=True, exist_ok=True)
    idx = out / "index.jsonl"
    skip_st = {exports / p for p in sticker_refs(exports)}
    groups = {}
    skipped = {"gif": 0, "sticker": 0, "tiny": 0}
    for p in sorted((exports / "resources/images").iterdir()):
        if p.suffix.lower() == ".gif":
            skipped["gif"] += 1; continue
        if p in skip_st:
            skipped["sticker"] += 1; continue
        w, h = dims(p)
        if max(w, h) < MIN_SIDE:
            skipped["tiny"] += 1; continue
        md5 = hashlib.md5(p.read_bytes()).hexdigest()
        g = groups.setdefault(md5, {"paths": [], "ext": p.suffix.lower(), "w": w, "h": h})
        g["paths"].append("resources/images/" + p.name)
    todo = [k for k in groups if not (out / f"{k}.md").exists()]
    if a.reverse:
        todo = todo[::-1]
    if a.limit:
        todo = todo[: a.limit]
    print(json.dumps({"unique": len(groups), "todo": len(todo), "skipped": skipped}), flush=True)
    # hash->paths map for later merge
    (out / "hash_paths.json").write_text(json.dumps({k: v["paths"] for k, v in groups.items()}, ensure_ascii=False))

    def stage_file(k, src, suffix=""):
        ext = groups[k]["ext"]
        dst = stage / f"{k}{suffix}{ext}"
        if not dst.exists():
            shutil.copyfile(src, dst)
        return dst

    t0 = time.time()
    done = 0
    for i in range(0, len(todo), a.batch):
        batch = [k for k in todo[i:i + a.batch] if not (out / f"{k}.md").exists()]  # the other runner may have done them
        if not batch:
            continue
        files = [stage_file(k, exports / groups[k]["paths"][0]) for k in batch]
        res = run_parse(files, runs, a.jobs)
        got = {Path(f["file"]).stem: f for f in res.get("files", [])}
        # second chance for cloud refusals: too big -> downscale and retry; no text -> record empty
        retry = []
        for fl in res.get("failed", []):
            k = Path(str(fl.get("file", ""))).stem
            err = str(fl.get("error", ""))
            if k not in groups:
                continue
            if "no markdown content" in err:
                (out / f"{k}.md").write_text("", encoding="utf-8")
                with idx.open("a") as fh:
                    fh.write(json.dumps({"md5": k, "chars": 0, "rot": 0, "engine": "empty", **{x: groups[k][x] for x in ("ext", "w", "h")}}) + "\n")
                done += 1
            elif "exceeds limit" in err or "too large" in err:
                small = stage / f"{k}{groups[k]['ext']}"
                subprocess.run(["sips", "-Z", "3000", str(exports / groups[k]["paths"][0]), "--out", str(small)], capture_output=True)
                retry.append(small)
        if retry:
            got.update({Path(f["file"]).stem: f for f in run_parse(retry, runs, a.jobs).get("files", [])})
        low = []
        for k in batch:
            f = got.get(k)
            if not f:
                continue
            md = Path(f["markdown"]).read_text(encoding="utf-8")
            rec = {"md5": k, "chars": len(md), "rot": 0, "engine": f.get("engine"), **{x: groups[k][x] for x in ("ext", "w", "h")}}
            if groups[k]["ext"] in (".jpg", ".jpeg") and len(plain_text(md)) < LOW_CHARS:
                low.append((k, md, rec))
            else:
                (out / f"{k}.md").write_text(md, encoding="utf-8")
                with idx.open("a") as fh:
                    fh.write(json.dumps(rec) + "\n")
                done += 1
        if low:
            rfiles = []
            for k, _, _ in low:
                for deg in (90, 270):
                    dst = stage / f"{k}_r{deg}{groups[k]['ext']}"
                    if not dst.exists():
                        subprocess.run(["sips", "-r", str(deg), str(exports / groups[k]["paths"][0]), "--out", str(dst)], capture_output=True)
                    rfiles.append(dst)
            rres = run_parse(rfiles, runs, a.jobs)
            rgot = {Path(f["file"]).stem: f for f in rres.get("files", [])}
            for k, md, rec in low:
                best = (len(plain_text(md)), 0, md)
                for deg in (90, 270):
                    f = rgot.get(f"{k}_r{deg}")
                    if f:
                        m2 = Path(f["markdown"]).read_text(encoding="utf-8")
                        if len(plain_text(m2)) > best[0]:
                            best = (len(plain_text(m2)), deg, m2)
                rec.update(chars=best[0], rot=best[1], chars_rot0=len(md))
                (out / f"{k}.md").write_text(best[2], encoding="utf-8")
                with idx.open("a") as fh:
                    fh.write(json.dumps(rec) + "\n")
                done += 1
        fails = res.get("failed", [])
        print(json.dumps({"batch": i // a.batch, "done": done, "of": len(todo), "fail": len(fails),
                          "low": len(low), "min": round((time.time() - t0) / 60, 1),
                          "err": [str(x)[:200] for x in fails[:2]]}, ensure_ascii=False), flush=True)
    print("FINISHED", done, flush=True)


if __name__ == "__main__":
    main()
