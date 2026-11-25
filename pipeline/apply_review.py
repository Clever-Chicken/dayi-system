#!/usr/bin/env python3
"""Merge reviewer output into the thread layer, then rebuild data/days/ and data/threads.jsonl.

python3 -I apply_review.py                 # every review JSON newer than its final
python3 -I apply_review.py 03 04           # those weeks, all their parts (week-03.json or week-03a/b/c.json)
python3 -I apply_review.py 03b             # one part
python3 -I apply_review.py --check 03      # validate only, write nothing

A week that was too long for one pack is cut by day into parts a/b/c (clean.py --packs); each
part has its own keys file and review JSON and gets its own week-XXa.final.json. Parts never
share threads or messages, so clean.py simply applies every *.final.json; ops that name a key
from another part are rejected as unknown keys.

For week XX it reads data/review/week-XX.json (reviewer output, keys like m12 / 0923-01 / i5)
and data/review/week-XX.keys.json (written with the pack by `clean.py --packs`), applies the ops,
and writes data/review/week-XX.final.json in stable QQ message ids. clean.py applies every
*.final.json on each run, so finals survive re-runs on new exports. Convert all weeks
before regenerating packs: a new `clean.py --packs` rewrites the keys files.
"""
import json
import re
import string
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
REVIEW = DATA / "review"
sys.path.insert(0, str(HERE))
BJ = timezone(timedelta(hours=8))


class ReviewError(Exception):
    pass


def convert(wk):
    kp, rp = REVIEW / f"week-{wk}.keys.json", REVIEW / f"week-{wk}.json"
    if rp.stat().st_mtime < kp.stat().st_mtime:
        return None, [f"week-{wk}.json 比 week-{wk}.keys.json 旧：复核包在复核之后重新生成过，键对不上，要重新复核这一周"], []
    keys = json.loads(kp.read_text(encoding="utf-8"))
    rv = json.loads((REVIEW / f"week-{wk}.json").read_text(encoding="utf-8"))
    mid = keys["msgs"]                                  # m12 -> qq id
    order = {k: int(k[1:]) for k in mid}
    th = {t: list(ms) for t, ms in keys["threads"].items()}
    where = {m: t for t, ms in th.items() for m in ms}
    errs, warns = [], []
    reposts = set()
    new_n = 0

    def need_msgs(ms, op):
        bad = [m for m in ms if m not in mid]
        if bad:
            errs.append(f"{op}: 未知消息键 {bad}")
        return [m for m in ms if m in mid]

    def detach(m):
        t = where.pop(m, None)
        if t is not None and m in th.get(t, []):
            th[t].remove(m)

    for k, op in enumerate(rv.get("ops", [])):
        kind = op.get("op")
        tag = f"ops[{k}] {kind}"
        if kind == "merge":
            into, frm = op.get("into"), op.get("from", [])
            if into not in th:
                errs.append(f"{tag}: 未知线程 {into}")
                continue
            for f in frm:
                if f not in th:
                    errs.append(f"{tag}: 未知线程 {f}")
                    continue
                for m in th.pop(f):
                    th[into].append(m)
                    where[m] = into
        elif kind == "split":
            t, at = op.get("thread"), op.get("at")
            if t not in th or at not in th.get(t, []):
                errs.append(f"{tag}: {t} 里没有 {at}")
                continue
            base = t.rstrip(string.ascii_lowercase) if t[-1] in string.ascii_lowercase and "-" in t else t
            suf = next(c for c in "bcdefghijklmnopqrstuvwxyz" if f"{base}{c}" not in th)
            nk = f"{base}{suf}"
            ms = sorted(th[t], key=order.get)
            cut = order[at]
            th[t] = [m for m in ms if order[m] < cut]
            th[nk] = [m for m in ms if order[m] >= cut]
            for m in th[nk]:
                where[m] = nk
        elif kind == "move":
            ms, to = need_msgs(op.get("msgs", []), tag), op.get("to")
            if to is not None and to not in th:
                errs.append(f"{tag}: 未知线程 {to}")
                continue
            for m in ms:
                detach(m)
                if to is not None:
                    th[to].append(m)
                    where[m] = to
        elif kind == "new":
            ms = need_msgs(op.get("msgs", []), tag)
            new_n += 1
            nk = f"new-{new_n}"
            for m in ms:
                detach(m)
            th[nk] = list(ms)
            for m in ms:
                where[m] = nk
        elif kind == "repost":
            reposts |= set(need_msgs(op.get("msgs", []), tag))
        else:
            errs.append(f"{tag}: 不认识的 op")
    th = {t: sorted(set(ms), key=order.get) for t, ms in th.items() if ms}
    labels = rv.get("threads", {})
    missing = [t for t in th if t not in labels]
    extra = [t for t in labels if t not in th]
    if missing:
        warns.append(f"threads 缺 {len(missing)} 个线程的标注：{missing[:10]}")
    if extra:
        warns.append(f"threads 里有不存在的线程键：{extra[:10]}")
    poor = []
    for i in rv.get("poor_ocr", []):
        info = keys["images"].get(i)
        if not info:
            errs.append(f"poor_ocr: 未知图片键 {i}")
        elif info.get("md5"):
            poor.append(info["md5"])
    final = {
        "week": wk, "applied_at": datetime.now(BJ).isoformat(timespec="seconds"),
        "keys_generated": keys.get("generated"),
        "reviewed_msgs": list(mid.values()),
        "threads": [{"key": t, "msgs": [mid[m] for m in ms],
                     "subject": labels.get(t, {}).get("subject"),
                     "topics": labels.get(t, {}).get("topics", []),
                     "note": labels.get(t, {}).get("note")} for t, ms in th.items()],
        "poor_ocr": poor, "reposts": [mid[m] for m in sorted(reposts, key=order.get)],
        "notes": rv.get("notes", ""),
    }
    return final, errs, warns


def main():
    args = sys.argv[1:]
    check = "--check" in args
    weeks = [a for a in args if a != "--check"]
    names = sorted(m.group(1) for p in REVIEW.glob("week-*.json")
                   if (m := re.fullmatch(r"week-(\d\d[a-z]?)\.json", p.name)))
    if weeks:   # "03" means every part of week 03
        sel = [n for n in names if any(n == w or (len(w) == 2 and n[:2] == w) for w in weeks)]
        missing = [w for w in weeks if not any(n == w or (len(w) == 2 and n[:2] == w) for n in names)]
        if missing:
            print(json.dumps({"errors": [f"没有 data/review/week-{w}*.json" for w in missing]}, ensure_ascii=False))
        weeks = sel
    else:       # default: reviews newer than their final
        weeks = []
        for n in names:
            p, f = REVIEW / f"week-{n}.json", REVIEW / f"week-{n}.final.json"
            if not f.exists() or f.stat().st_mtime < p.stat().st_mtime:
                weeks.append(n)
    ok = True
    for wk in weeks:
        final, errs, warns = convert(wk)
        if final is None:
            print(json.dumps({"week": wk, "errors": errs}, ensure_ascii=False))
            ok = False
            continue
        n_sub = sum(1 for t in final["threads"] if t["subject"] is not False)
        print(json.dumps({"week": wk, "threads": len(final["threads"]), "subject": n_sub,
                          "poor_ocr": len(final["poor_ocr"]), "reposts": len(final["reposts"]),
                          "errors": errs, "warnings": warns}, ensure_ascii=False))
        if errs:
            ok = False
            continue
        if not check:
            (REVIEW / f"week-{wk}.final.json").write_text(json.dumps(final, ensure_ascii=False, indent=1), encoding="utf-8")
    if check:
        return 0 if ok else 1
    import clean
    sys.argv = [sys.argv[0]]
    clean.main()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
