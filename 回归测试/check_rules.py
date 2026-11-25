"""机检 2026-11 两条新规则：函数带自变量、复制段不留「自己验」，再加字数。

python3 -I check_rules.py LABEL [LABEL ...]   读 runs/<LABEL>-{mac,hermes}/q*.md
每轮回答输出：复制段字数和行数、「自己验」类句子、疑似没带自变量的记号（讲解和复制段分开列）。
疑似项是正则找的，可能误报（比如电阻 R、横轴 x），要人看一眼。
"""
import re, sys
from pathlib import Path
R = Path(__file__).resolve().parent
sys.path.insert(0, str(R))
from make_compare import turns, copyseg, nows  # noqa: E402

SELF = re.compile(r"自己验|你验一下|自己算一下|自己代|自己乘|你可以验|自行验")
# 信号/变换名：x y h u f e g r v w 和 H X Y F G E U R W，可带下标数字、一个大写字母（hL）、_xx，和撇号
TOK = re.compile(r"(?<![A-Za-z\\^_])([xyhufegrvwHXYFGEURW](?:[₀-₉]+|[A-Z](?![a-z])|_[A-Za-z0-9]+)?[′″]*)(?![A-Za-z0-9_(\[₀-₉′″⁰-⁹ⁿᵗᵏ⁻⁺^·])")
SKIP_AFTER = re.compile(r"^\s*(轴|方向|分量|平面|域|阶|个|点|处|值为|=\s*\d+\s*Ω)")
BARE_DELTA = re.compile(r"δ(?![(\[′″])")


def bare(text, allowed):
    hits = []
    for line in text.splitlines():
        if any(a and a in line for a in allowed):
            for a in allowed:
                line = line.replace(a, " ")
        for m in TOK.finditer(line):
            tok = m.group(1)
            if len(tok) == 1 and tok in "eE" and re.match(r"\s*[⁻^]", line[m.end():]):
                continue
            if SKIP_AFTER.match(line[m.end():]):
                continue
            # skip lone letters used as names of constants in 'a、b、c' lists etc.
            hits.append(tok + "｜" + line[max(0, m.start() - 12):m.end() + 12].strip())
        for m in BARE_DELTA.finditer(line):
            hits.append("δ｜" + line[max(0, m.start() - 12):m.end() + 12].strip())
    return hits


def main():
    out = ["# 新规则机检", "", "疑似没带自变量是正则找的，会有误报，逐条看。题干方程（输入里原样出现的整条方程）不算。", ""]
    total = {"self": 0, "bare_copy": 0, "bare_expl": 0, "over": 0}
    for label in sys.argv[1:]:
        for variant in ("mac", "hermes"):
            d = R / "runs" / f"{label}-{variant}"
            if not d.exists():
                continue
            out += [f"## {label}-{variant}", ""]
            for f in sorted(d.glob("q*.md")):
                ts = turns(f)
                for i, t in enumerate(ts):
                    a = t.get("回答", "")
                    inp = t.get("输入", "")
                    allowed = [x.strip() for x in re.split(r"[，。；,;\n]", inp) if "=" in x and len(x.strip()) > 6]
                    c = copyseg(a)
                    e = a.split("—— 复制给学生 ——")[0] if "—— 复制给学生 ——" in a else re.sub(r"复制给学生：.*", "", a, flags=re.S)
                    n, lines = nows(c), (c.count("\n") + 1 if c else 0)
                    s = [l for l in c.splitlines() if SELF.search(l)]
                    bc, be = bare(c, allowed), bare(e, allowed)
                    over = n > 220 or lines > 5
                    total["self"] += bool(s); total["bare_copy"] += len(bc); total["bare_expl"] += len(be); total["over"] += over
                    out.append(f"- {f.stem} 第{i + 1}轮：复制 {n} 字 {lines} 行{'（超上限）' if over else ''}；自己验 {len(s)}；复制段疑似 {len(bc)}；讲解疑似 {len(be)}")
                    for x in s:
                        out.append(f"  - 自己验：{x}")
                    for x in bc:
                        out.append(f"  - 复制段：{x}")
                    for x in be[:8]:
                        out.append(f"  - 讲解：{x}")
                    if len(be) > 8:
                        out.append(f"  - 讲解：……另 {len(be) - 8} 处")
            out.append("")
    out.insert(3, f"合计：带「自己验」的轮次 {total['self']}，复制段疑似 {total['bare_copy']}，讲解疑似 {total['bare_expl']}，复制段超 220 字或 5 行 {total['over']}。")
    out.insert(4, "")
    name = "机检-" + "-".join(sys.argv[1:]) + ".md"
    (R / name).write_text("\n".join(out), encoding="utf-8")
    print(name, total)


if __name__ == "__main__":
    main()
