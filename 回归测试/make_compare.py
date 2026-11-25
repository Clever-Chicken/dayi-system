"""Side-by-side old/new per question and turn, plus a lint table.
python3 -I make_compare.py [NEWLABEL] [SUFFIX] -> 对照-mac{SUFFIX}.md, 对照-hermes{SUFFIX}.md (NEWLABEL default new)"""
import json, re, sys
NEW = sys.argv[1] if len(sys.argv) > 1 else "new"
SUF = sys.argv[2] if len(sys.argv) > 2 else ""
OLD = sys.argv[3] if len(sys.argv) > 3 else "old"
from pathlib import Path
R = Path(__file__).resolve().parent
BAD = ["“", "”", "「", "」", "『", "』", "——", "…"]
ANALOGY = ["比喻", "好比", "就像", "好像", "类比", "打个比方", "想象成"]

def turns(p):
    if not p.exists(): return []
    s = p.read_text(encoding="utf-8")
    parts = re.split(r"\n## 第 (\d+) 轮 · (输入|回答)\n\n", s)
    out = {}
    for i in range(1, len(parts), 3):
        out.setdefault(int(parts[i]), {})[parts[i + 1]] = parts[i + 2].strip()
    return [out[k] for k in sorted(out)]

def copyseg(a):
    if "—— 复制给学生 ——" in a: return a.split("—— 复制给学生 ——", 1)[1].strip()
    m = re.search(r"```text\n(.*?)```", a, re.S)
    return m.group(1).strip() if m else ""

def nows(s): return len(re.sub(r"\s", "", s))

def lint(a):
    c = copyseg(a); e = a.split("—— 复制给学生 ——")[0] if "—— 复制给学生 ——" in a else re.sub(r"复制给学生：.*", "", a, flags=re.S)
    bad = [b for b in BAD if b in c]
    ana = [w for w in ANALOGY if w in a]
    return f"讲解 {nows(e)} / 复制 {nows(c)} 字 {c.count(chr(10)) + 1 if c else 0} 行" + (f"，复制段标点违规 {''.join(bad)}" if bad else "") + (f"，疑似比喻 {'、'.join(ana)}" if ana else "")

def main():
    for variant in ("mac", "hermes"):
        L = [f"# 回归测试对照（{'Mac signal-systems-qa' if variant == 'mac' else 'Hermes SOUL.md'}）", "",
             f"旧：{OLD} 版提示词；新：{NEW} 版提示词。同一模型（claude-sonnet-5-5），同样的输入，逐轮喂。字数不算空格换行。", ""]
        for qf in sorted((R / "inputs").glob("q*.json")):
            q = json.loads(qf.read_text())
            old, new = turns(R / "runs" / f"{OLD}-{variant}" / f"{q['id']}.md"), turns(R / "runs" / f"{NEW}-{variant}" / f"{q['id']}.md")
            L += [f"## {q['id']} {q['title']}", "", f"来源：{q['source']}", ""]
            for i, t in enumerate(q["turns"][variant]):
                L += [f"### 第 {i + 1} 轮", "", "输入：", "", "```text", t["text"] or "（只有图）", "```", ""]
                if t["images"]: L += ["图：" + "、".join(f"[{Path(x).name}]({x})" for x in t["images"]), ""]
                for tag, src in (("旧", old), ("新", new)):
                    a = src[i].get("回答", "（缺）") if i < len(src) else "（缺）"
                    L += [f"#### {tag}（{lint(a)}）", "", a, ""]
        (R / f"对照-{variant}{SUF}.md").write_text("\n".join(L), encoding="utf-8")
        print(variant, "ok")


if __name__ == "__main__":
    main()
