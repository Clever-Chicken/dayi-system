"""机检 2026-11 的规则：函数带自变量、复制段不留「自己验」、字数；第二轮加：开头不评价学生（你对了）、
没有标签词（验证：思路：）、行末无句号、无分号、每行不超过 40 字、不写「你对一下书」、不自加「老师/学长」。

python3 -I check_rules.py LABEL [LABEL ...]   读 runs/<LABEL>-{mac,hermes}/q*.md
每轮回答输出：复制段字数和行数、「自己验」类句子、疑似没带自变量的记号（讲解和复制段分开列）。
疑似项是正则找的。已剔掉的误报：SVG/HTML 标记、e²（自然常数的幂）、F{…}（变换算子）、G₆π(ω) 这类带下标的门函数名；剩下的仍要人看一眼（比如电阻 R、横轴 x）。带下标的简写 y_zs、y_zi、h_L 没带 (t) 算违规。原样引用输入里（题干或学生原话）的整段公式不算。
"""
import re, sys
from pathlib import Path
R = Path(__file__).resolve().parent
sys.path.insert(0, str(R))
from make_compare import turns, copyseg, nows  # noqa: E402

SELF = re.compile(r"自己验|你验一下|自己算一下|自己代|自己乘|你可以验|自行验")
# 信号/变换名：x y h u f e g r v w 和 H X Y F G E U R W，可带下标数字、一个大写字母（hL）、_xx，和撇号
TOK = re.compile(r"(?<![A-Za-z\\^_])([xyhufegrvwHXYFGEURW](?:[₀-₉]+|[A-Z](?![a-z])|_[A-Za-z0-9]+)?[′″]*)(?![A-Za-z0-9_(\[{₀-₉′″⁰-⁹¹²³ⁿᵗᵏ⁻⁺^·π])")
SKIP_AFTER = re.compile(r"^\s*(轴|方向|分量|平面|域|阶|个|点|处|值为|=\s*\d+\s*Ω)")
BARE_DELTA = re.compile(r"δ(?![(\[′″])")
YOU_EVAL = re.compile(r"^(@\S+\s*)?(你(的[^，。]{0,8})?(说得|写得|理解得|想得)?(对了|对|没错)(?![象应])|你对|你说得对)")
LABEL = re.compile(r"^\s*(验证|思路|自检|错在[^，：:]{0,6}|例)[：:]|^\s*自检")
LOOKUP = re.compile(r"你对一下|对一下书|你翻翻|你查一下|翻翻真题")


CJK = re.compile(r"[\u4e00-\u9fff，。：；？、（）！]")


def quoted(line, start, end, inp):
    """原样引用：token 所在的整段公式（两侧到汉字或中文标点为止）去掉空白后，在输入里原样出现。"""
    a, b = start, end
    while a > 0 and not CJK.match(line[a - 1]):
        a -= 1
    while b < len(line) and not CJK.match(line[b]):
        b += 1
    span = re.sub(r"\s", "", line[a:b])
    return len(span) >= 3 and span != re.sub(r"\s", "", line[start:end]) and span in re.sub(r"\s", "", inp)


def bare(text, allowed, inp=""):
    hits = []
    # 误报先剔掉：SVG/HTML 标记里的 g、x、y 属性
    text = re.sub(r"<svg.*?</svg>", "", text, flags=re.S | re.I)
    text = re.sub(r"<[^>\n]+>", "", text)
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
            if inp and quoted(line, m.start(), m.end(), inp):
                continue
            # skip lone letters used as names of constants in 'a、b、c' lists etc.
            hits.append(tok + "｜" + line[max(0, m.start() - 12):m.end() + 12].strip())
        for m in BARE_DELTA.finditer(line):
            hits.append("δ｜" + line[max(0, m.start() - 12):m.end() + 12].strip())
    return hits


def main():
    out = ["# 新规则机检", "", "疑似没带自变量是正则找的，会有误报，逐条看。题干方程（输入里原样出现的整条方程）不算。", ""]
    total = {"self": 0, "bare_copy": 0, "bare_expl": 0, "over": 0, "you_eval": 0, "label": 0, "period_end": 0, "semicolon": 0, "long_line": 0, "lookup": 0, "title": 0}
    lens = {}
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
                    n, lines = nows(c), sum(1 for l in c.splitlines() if l.strip())
                    lens.setdefault(f"{label}-{variant}", []).append(n)
                    cl = [l for l in c.splitlines() if l.strip()]
                    ye = bool(cl) and bool(YOU_EVAL.search(cl[0]))
                    lab = [l for l in cl if LABEL.search(l)]
                    pe = [l for l in cl if l.rstrip().endswith("。")]
                    sc = [l for l in cl if "；" in l or ";" in l]
                    ll = [l for l in cl if nows(l) > 40]
                    lk = [l for l in cl if LOOKUP.search(l)]
                    ti = [w for w in ("老师", "学长") if w in c and w not in inp]
                    for k, v in (("you_eval", ye), ("label", len(lab)), ("period_end", len(pe)), ("semicolon", len(sc)), ("long_line", len(ll)), ("lookup", len(lk)), ("title", len(ti))):
                        total[k] += v
                    s = [l for l in c.splitlines() if SELF.search(l)]
                    bc, be = bare(c, allowed, inp), bare(e, allowed, inp)
                    over = n > 220 or lines > 5
                    total["self"] += bool(s); total["bare_copy"] += len(bc); total["bare_expl"] += len(be); total["over"] += over
                    out.append(f"- {f.stem} 第{i + 1}轮：复制 {n} 字 {lines} 行{'（超上限）' if over else ''}；自己验 {len(s)}；复制段疑似 {len(bc)}；讲解疑似 {len(be)}"
                               f"；开头评价 {int(ye)}；标签 {len(lab)}；行末句号 {len(pe)}；分号 {len(sc)}；超 40 字行 {len(ll)}；让查书 {len(lk)}；自加称呼 {len(ti)}")
                    if ye:
                        out.append(f"  - 开头：{cl[0]}")
                    for x in lab + sc + lk:
                        out.append(f"  - 行：{x}")
                    for x in ll:
                        out.append(f"  - 长行（{nows(x)}）：{x}")
                    for x in ti:
                        out.append(f"  - 称呼：{x}")
                    for x in s:
                        out.append(f"  - 自己验：{x}")
                    for x in bc:
                        out.append(f"  - 复制段：{x}")
                    for x in be[:8]:
                        out.append(f"  - 讲解：{x}")
                    if len(be) > 8:
                        out.append(f"  - 讲解：……另 {len(be) - 8} 处")
            out.append("")
    import statistics
    out.insert(3, f"合计：带「自己验」的轮次 {total['self']}，复制段疑似 {total['bare_copy']}，讲解疑似 {total['bare_expl']}，复制段超 220 字或 5 行 {total['over']}。"
                  f"开头评价学生 {total['you_eval']} 轮，标签词 {total['label']} 行，行末句号 {total['period_end']} 行，分号 {total['semicolon']} 行，超 40 字 {total['long_line']} 行，让查书 {total['lookup']} 行，自加称呼 {total['title']} 处。")
    out.insert(4, "复制段字数中位数：" + "，".join(f"{k} {statistics.median(v)}" for k, v in lens.items()))
    out.insert(5, "")
    name = "机检-" + "-".join(sys.argv[1:]) + ".md"
    (R / name).write_text("\n".join(out), encoding="utf-8")
    print(name, total)


if __name__ == "__main__":
    main()
