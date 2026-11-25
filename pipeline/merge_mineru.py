#!/usr/bin/env python3
"""Attach MinerU results to thread images, then re-render data/days/ and data/threads.jsonl.

python3 -I merge_mineru.py            # uses the cached state from the last clean.py run
python3 -I merge_mineru.py --check    # only print coverage stats

Reads (all written by pipeline/mineru_all.py):
  raw/mineru/index.jsonl       one line per md5; the last line for an md5 wins
  raw/mineru/hash_paths.json   md5 -> ["resources/images/<file>", ...]
  raw/mineru/<md5>.md          full MinerU markdown
An image file that exists but is not in hash_paths.json was skipped by
mineru_all.py on purpose (gif, sticker, max side < 200 px): status 跳过.
An image in hash_paths.json without <md5>.md: status 未解析 (run mineru_all.py again).
A referenced path missing from exports/resources: status 图缺失.
Parsed but no text left after dropping figure links and html (a pure picture): status 无文字.
Can be re-run any time; it only re-renders, it does not re-thread.
"""
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DATA = ROOT / "data"
MINERU = DATA / "raw/mineru"
SUMMARY_CHARS = 100


class MinerU:
    def __init__(self, exports):
        self.exports = Path(exports)
        self.index = {}
        idx = MINERU / "index.jsonl"
        if idx.exists():
            for line in idx.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                self.index[r["md5"]] = r
        self.path2md5 = {}
        hp = MINERU / "hash_paths.json"
        if hp.exists():
            for md5, paths in json.loads(hp.read_text(encoding="utf-8")).items():
                for p in paths:
                    self.path2md5[p] = md5
        self._md = {}

    def text(self, md5):
        if md5 not in self._md:
            p = MINERU / f"{md5}.md"
            self._md[md5] = p.read_text(encoding="utf-8") if p.exists() else None
        return self._md[md5]

    def info(self, rel):
        """rel: 'resources/images/<file>' as written in the export html."""
        f = self.exports / rel
        out = {"path": rel}
        if not f.exists():
            out["status"] = "图缺失"
            return out
        md5 = self.path2md5.get(rel)
        if md5 is None:
            out["md5"] = hashlib.md5(f.read_bytes()).hexdigest()
            out["status"] = "跳过"
            return out
        out["md5"] = md5
        txt = self.text(md5)
        if txt is None:
            out["status"] = "未解析"
            return out
        rec = self.index.get(md5, {})
        plain = plain_text(txt)
        # chars counts recognised text only: MinerU writes figures as ![](images/...) links,
        # so a picture with no text used to show up as 已解析 with ~80 chars and an empty summary
        out.update(status="已解析" if plain else "无文字", chars=len(plain), rot=rec.get("rot", 0),
                   summary=summarize(txt), text=txt)
        return out


def plain_text(md):
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", md)          # image refs
    s = re.sub(r"<[^>]+>", " ", s)                       # html (tables)
    s = re.sub(r"^#+\s*", "", s, flags=re.M)
    s = s.replace("$", "")
    return re.sub(r"\s+", " ", s).strip()


def summarize(md, n=SUMMARY_CHARS):
    s = plain_text(md)
    return s if len(s) <= n else s[:n] + "…"


def main():
    import clean  # noqa: E402  (clean imports this module; import here to avoid a cycle)
    if "--check" in sys.argv:
        state = clean.load_state()
        m = MinerU(state["exports"])
        from collections import Counter
        c = Counter()
        for t in state["threads"]:
            for mid in t["msgs"]:
                for p in state["msgs"][mid]["images"]:
                    c[m.info(p)["status"]] += 1
        print(json.dumps({"thread_images": dict(c), "parsed_md5": len(m.index)}, ensure_ascii=False))
        return
    clean.render(clean.load_state())


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    main()
