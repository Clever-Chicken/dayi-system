"""按「接口约定」拆模型的群聊回复：第 1 条文字，和可选的一张卡片（步骤加图）。

格式（docs/群聊机器人计划.md「接口约定」）：

    <复制段正文，就是第 1 条文字>
    <<<CARD
    @@ 这一步的文字，公式用 \\( \\) 和 \\[ \\]
    <<<FIG waveform
    \\begin{tikzpicture}[x=1cm,y=1cm] … \\end{tikzpicture}
    FIG>>>
    @@ 下一步的文字
    CARD>>>

parse() 先按严格格式认，认不出的地方能修就修，修过的每一处记进 repairs；strict_ok 只看严格格式，
修过的不算对（定稿要看模型能不能写对，不能让宽松解析把问题藏起来）。errors 是修不了的。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

TEMPLATES = ("waveform", "spectrum", "phase", "sequence", "impulse", "pole-zero", "pole-zero-roc",
             "signal-flow-graph", "block-diagram", "circuit", "nocarry")
ALIASES = {"polezero": "pole-zero", "pole-zeros": "pole-zero", "zero-pole": "pole-zero",
           "polezero-roc": "pole-zero-roc", "roc": "pole-zero-roc", "pole-zero-roc-outside": "pole-zero-roc",
           "sfg": "signal-flow-graph", "flow": "signal-flow-graph", "signal-flow": "signal-flow-graph", "flow-graph": "signal-flow-graph",
           "signalflowgraph": "signal-flow-graph", "block": "block-diagram", "blockdiagram": "block-diagram",
           "wave": "waveform", "magnitude": "spectrum", "seq": "sequence", "stem": "sequence", "no-carry": "nocarry"}

CARD_OPEN, CARD_CLOSE, FIG_CLOSE = "<<<CARD", "CARD>>>", "FIG>>>"
# 步骤开头的两种小标题（决策第 75、77 条，接口约定会话 7 补）：
# - 题目的小问号：(1)、（2）后面要带空格。「(5)说明是右边信号」的 (5) 是题里的条件编号，不认。
# - 学生一条问了几问：「1. 识别词：」，编号、点、空格、识别词、冒号都要有；识别词 1–12 个字（去掉 \( \) 和空格数），
#   里面不能有句中标点。「1.5 倍」「1. 先求」这类不认。
_PART = re.compile(r"^\s*[(（]\s*([1-9])\s*[)）][ \t\u3000\n]+(?=\S)")
_ASK = re.compile(r"^\s*([1-9])\.[ \t\u3000]+([^\n:：，。；！？,;!?]{1,40}?)[ \t]*[:：][ \t\u3000]*")
ASK_MAX = 12
_FIG_OPEN = re.compile(r"^<<<\s*FIG\b\s*(.*)$")
_FENCE = re.compile(r"^\s*```[\w-]*\s*$")


@dataclass
class Figure:
    template: str
    body: str
    raw_name: str = ""


@dataclass
class Heading:
    kind: str          # "part"：题号 (1)；"ask"：学生的第几问「1. 识别词：」
    num: str
    ident: str = ""    # 只有 ask 有：识别词，可能含 \( \) 公式
    rest: str = ""     # 去掉小标题后这一步剩下的文字

    @property
    def label(self) -> str:
        return f"({self.num})" if self.kind == "part" else f"{self.num}. {self.ident}："


def heading(text: str) -> Heading | None:
    """步骤文字开头的小标题；不是小标题给 None。"""
    m = _PART.match(text)
    if m:
        return Heading("part", m.group(1), rest=text[m.end():])
    m = _ASK.match(text)
    if m:
        ident = m.group(2).strip()
        visible = re.sub(r"\\[()]|\s", "", ident)
        paired = ident.count("\\(") == ident.count("\\)") and "\\[" not in ident and "\\]" not in ident
        if 1 <= len(visible) <= ASK_MAX and paired:
            return Heading("ask", m.group(1), ident, text[m.end():])
    return None


@dataclass
class Step:
    text: str = ""
    figures: list[Figure] = field(default_factory=list)


@dataclass
class Parsed:
    text: str = ""
    has_card: bool = False
    lead_figures: list[Figure] = field(default_factory=list)   # 写在第一个 @@ 之前的图，放在最上面
    steps: list[Step] = field(default_factory=list)
    strict_ok: bool = True
    repairs: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def repair(self, why: str) -> None:
        self.strict_ok = False
        self.repairs.append(why)

    def error(self, why: str) -> None:
        self.strict_ok = False
        self.errors.append(why)

    def figures(self) -> list[Figure]:
        return self.lead_figures + [f for s in self.steps for f in s.figures]


def normalize_name(raw: str) -> tuple[str, bool]:
    """(模板名, 是不是原样就对)。认不出的给 'unknown'。"""
    name = raw.strip().split()[0] if raw.strip() else ""
    if name in TEMPLATES:
        return name, True
    key = re.sub(r"[\s_]+", "-", name.strip().lower()).strip("-")
    if key in TEMPLATES:
        return key, False
    return ALIASES.get(key, ALIASES.get(key.replace("-", ""), "unknown")), False


def parse(reply: str) -> Parsed:
    p = Parsed()
    lines = reply.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if any(_FENCE.match(l) for l in lines):
        p.repair("用了 ``` 代码块，已去掉")
        lines = [l for l in lines if not _FENCE.match(l)]
    opens = [i for i, l in enumerate(lines) if l.strip().startswith(CARD_OPEN)]
    if not opens:
        p.text = "\n".join(lines).strip()
        if not p.text:
            p.error("回复是空的")
        if re.search(r"<<<\s*FIG|FIG>>>|CARD>>>|^@@", p.text, re.M):
            p.error("有图或步骤标记，但没有 <<<CARD 开头")
        return p
    p.has_card = True
    first = opens[0]
    p.text = "\n".join(lines[:first]).strip()
    if not p.text:
        p.error("<<<CARD 前面没有第 1 条文字")
    if lines[first].strip() != CARD_OPEN:
        p.repair("<<<CARD 那一行后面还有字，已忽略")
    if len(opens) > 1:
        p.repair(f"有 {len(opens)} 个 <<<CARD，已合成一张")
    body = lines[first + 1:]
    closes = [i for i, l in enumerate(body) if l.strip() == CARD_CLOSE]
    if not closes:
        loose = [i for i, l in enumerate(body) if CARD_CLOSE in l]
        if loose:
            p.repair("CARD>>> 不在单独一行")
            closes = loose
            body[loose[-1]] = body[loose[-1]].replace(CARD_CLOSE, "")
            body = body[:loose[-1] + 1]
        else:
            p.repair("没有 CARD>>> 结尾（可能被截断），读到末尾")
    else:
        tail = "\n".join(body[closes[-1] + 1:]).strip()
        if tail:
            p.repair(f"CARD>>> 后面还有 {len(tail)} 个字，已丢掉")
        body = body[:closes[-1]]
    _card(body, p)
    return p


def _card(body: list[str], p: Parsed) -> None:
    step: Step | None = None
    i = 0
    while i < len(body):
        line, s = body[i], body[i].strip()
        if s == CARD_OPEN or s == CARD_CLOSE:   # 多个卡片块合并时剩下的标记
            i += 1
            continue
        m = _FIG_OPEN.match(s)
        if m:
            template, exact = normalize_name(m.group(1))
            if not exact:
                p.repair(f"图的模板名「{m.group(1).strip()}」不是 11 个之一" + (f"，按 {template} 处理" if template != "unknown" else ""))
            j, closed = i + 1, False
            while j < len(body):
                t = body[j].strip()
                if t == FIG_CLOSE:
                    closed = True
                    break
                if t.startswith("@@") or _FIG_OPEN.match(t) or t == CARD_CLOSE:
                    break
                j += 1
            if not closed:
                p.repair("有一张图没有 FIG>>> 结尾")
            fig = Figure(template, "\n".join(body[i + 1:j]).strip(), m.group(1).strip())
            if not fig.body:
                p.error("有一张图是空的")
            elif step is None:
                p.repair("图写在第一个 @@ 之前，放在卡片最上面")
                p.lead_figures.append(fig)
            else:
                step.figures.append(fig)
            i = j + 1 if closed else j
            continue
        if s == FIG_CLOSE:
            p.repair("多出一个 FIG>>>")
            i += 1
            continue
        if s.startswith("@@"):
            step = Step(s[2:].strip())
            p.steps.append(step)
        elif s:
            if step is None:
                p.repair("<<<CARD 后面第一行不是 @@，当成第 1 步")
                step = Step("")
                p.steps.append(step)
            step.text = (step.text + "\n" + line.rstrip()) if step.text else line.strip()
        elif step is not None and step.text:
            step.text += "\n"
        i += 1
    for st in p.steps:
        st.text = st.text.strip()
    empty = [k for k, st in enumerate(p.steps, 1) if not st.text and not st.figures]
    if empty:
        p.repair(f"第 {'、'.join(map(str, empty))} 步是空的，已去掉")
        p.steps = [st for st in p.steps if st.text or st.figures]
    if not p.steps and not p.lead_figures:
        p.error("卡片里没有步骤")
