#!/usr/bin/env python3
"""Rotation retry (decision 13) for jpgs that never got one.

python3 -I mineru_rotate_retry.py [--jobs 4] [--batch 40]

Until 11-25 mineru_all.py compared the raw markdown length with LOW_CHARS, so a figure-only
result (an ~80-char ![](images/...) link, no text) skipped the 90/270 retry. This picks every
jpg in raw/mineru/index.jsonl whose text without figure links / html is < LOW_CHARS and that
has no chars_rot0 yet, parses both rotations (cloud), keeps whichever has the most text, and
appends an index line with chars_rot0 so it is not picked again. Re-render with merge_mineru.py.
"""
import argparse, json, subprocess, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from merge_mineru import plain_text  # noqa: E402
from mineru_all import LOW_CHARS, run_parse  # noqa: E402

M = HERE.parent / "data/raw/mineru"
EXP = Path("/Users/shaohongji/Documents/QQChatExporter/exports")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--batch", type=int, default=40)
    a = ap.parse_args()
    idx = {}
    for line in (M / "index.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            r = json.loads(line); idx[r["md5"]] = r
    hp = json.loads((M / "hash_paths.json").read_text(encoding="utf-8"))
    todo = [k for k, r in idx.items()
            if r.get("ext") in (".jpg", ".jpeg") and r.get("engine") != "empty" and "chars_rot0" not in r
            and (M / f"{k}.md").exists() and len(plain_text((M / f"{k}.md").read_text(encoding="utf-8"))) < LOW_CHARS]
    stage, runs = M / "_rot_stage", M / "_rot_runs"
    stage.mkdir(exist_ok=True); runs.mkdir(exist_ok=True)
    t0, done, better = time.time(), 0, 0
    for i in range(0, len(todo), a.batch):
        batch = todo[i:i + a.batch]
        files = []
        for k in batch:
            src = EXP / hp[k][0]
            for deg in (90, 270):
                dst = stage / f"{k}_r{deg}{idx[k]['ext']}"
                if not dst.exists():
                    subprocess.run(["sips", "-r", str(deg), str(src), "--out", str(dst)], capture_output=True)
                files.append(dst)
        res = run_parse(files, runs, a.jobs)
        got = {Path(f["file"]).stem: f for f in res.get("files", [])}
        for k in batch:
            md0 = (M / f"{k}.md").read_text(encoding="utf-8")
            best = (len(plain_text(md0)), 0, md0)
            tried = 0
            for deg in (90, 270):
                f = got.get(f"{k}_r{deg}")
                if f:
                    tried += 1
                    m2 = Path(f["markdown"]).read_text(encoding="utf-8")
                    if len(plain_text(m2)) > best[0]:
                        best = (len(plain_text(m2)), deg, m2)
            if not tried:
                continue    # both rotations failed: leave it for the next run
            if best[1]:
                (M / f"{k}.md").write_text(best[2], encoding="utf-8")
                better += 1
            rec = {**idx[k], "chars": len(best[2]), "rot": best[1], "chars_rot0": len(md0), "rot_retry": "2026-11-25"}
            with (M / "index.jsonl").open("a") as fh:
                fh.write(json.dumps(rec) + "\n")
            done += 1
        print(json.dumps({"batch": i // a.batch, "done": done, "of": len(todo), "better": better,
                          "fail": len(res.get("failed", [])), "min": round((time.time() - t0) / 60, 1),
                          "err": [str(x)[:200] for x in res.get("failed", [])[:2]]}, ensure_ascii=False), flush=True)
    print("FINISHED", done, "of", len(todo), "better", better, flush=True)


if __name__ == "__main__":
    main()
