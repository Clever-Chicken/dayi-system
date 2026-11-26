"""TikZ 主体的白名单检查：编译前逐个认控制序列，不在白名单里的整张图不编。

为什么要这一层：TeX Live 2026 起 openin_any 是空操作（texmf.cnf 原文：「as of 2026, openin_any no longer has any effect」），
\\input、\\openin、\\read、\\filedump 能读任何本机文件。所以读文件这件事只能靠两样挡：这里的白名单，和台式机上的低权限账号。

规则（任何一条不合就拒）：
- 控制序列：\\ 加一串 ASCII 字母，或 \\ 加一个非字母字符。字母串要在 ALLOWED 里，或者是主体里用 \\def、\\foreach、
  \\pgfmathsetmacro 等自己定义的名字（只许小写字母、1–12 个字符，且不和 FORBIDDEN_NAMES 撞）。
  自定义的名字除了 SAFE_REDEFINE 里那几个，编译时还要在 TeX 里查一遍「原来没有定义」（render_tikz.py 在主体前写 \\ifdefined），
  否则像 \\foreach \\includegraphics in {a}{} 这样借循环「声明」一个已有命令、循环外再用它原来的意思，就绕过了白名单。
  \\ 后面跟非 ASCII 字母（XeTeX 里会拼进控制序列名）一律拒。
- ^^ 记法一律拒（^^5c 在读入时就变成反斜杠，能拼出任何命令）。
- \\begin{…}、\\end{…} 的环境名要在 ENVIRONMENTS 里（LaTeX 的 \\begin{x} 会执行 \\x）。
- plot file、plot function（gnuplot）读写文件，拒。
- 主体最长 MAX_LEN 字符，tikzpicture / circuitikz 环境恰好一个。
"""
from __future__ import annotations

import re

MAX_LEN = 20000

# TikZ / pgf 绘图命令和本仓库 tikz-preamble.tex 里的宏
TIKZ = """
draw path node fill filldraw shade shadedraw clip coordinate foreach pic tikzset ctikzset
pgfmathsetmacro pgfmathtruncatemacro pgfmathparse pgfmathresult pgfmathsetlengthmacro
examaxis xtick ytick axisbreaksep spanbreak impup impdn filtup filtdn dblup dbldn dblgap
sequp seqdn seqzero periodots pole zero overlapspan ncrow roclines addersigma mixercross
vbarv vbarh ibarv ibarh insetbox groupframe subfig groupfit tap port
x y
"""
# LaTeX 文字和排版
TEXT = """
begin end def relax par hspace vspace quad qquad hfill phantom hphantom vphantom
small footnotesize scriptsize tiny normalsize large Large textbf textit textrm textsf texttt textup emph
color textcolor kern raisebox makebox mbox strut centering
"""
# 公式里常用的命令
MATH = """
frac dfrac tfrac cfrac sqrt left right middle big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr
cdot cdots ldots dots vdots ddots times div pm mp ast star circ bullet oplus otimes
le leq ge geq ne neq approx equiv sim simeq propto ll gg in notin subset subseteq cup cap
to rightarrow leftarrow Rightarrow Leftarrow leftrightarrow Leftrightarrow longrightarrow mapsto uparrow downarrow
infty partial nabla sum prod int oint iint lim limits nolimits max min sup inf arg det exp ln log lg
sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh
alpha beta gamma Gamma delta Delta epsilon varepsilon zeta eta theta Theta vartheta iota kappa lambda Lambda
mu nu xi Xi pi Pi varpi rho varrho sigma Sigma varsigma tau upsilon Upsilon phi Phi varphi chi psi Psi omega Omega
Re Im angle perp parallel mid prime hbar ell imath jmath forall exists neg wedge vee
hat widehat tilde widetilde bar overline underline dot ddot vec overrightarrow overbrace underbrace
mathrm mathit mathbf mathsf mathtt mathcal mathbb boldsymbol bm text operatorname mathop
displaystyle textstyle scriptstyle scriptscriptstyle
"""
ALLOWED = frozenset((TIKZ + TEXT + MATH).split())
# 控制符号（\ 加一个非字母）：间距、转义的特殊字符、换行
SYMBOLS = frozenset(r"\,;:! {}%$&#_|()[]" + "\n")

ENVIRONMENTS = frozenset("""
tikzpicture circuitikz scope pgfinterruptboundingbox pgfonlayer
aligned array cases matrix pmatrix bmatrix vmatrix smallmatrix gathered split
""".split())

# 自己定义的宏不许用这些名字（覆盖了会改掉预导言或 LaTeX 的行为，或者本来就是危险原语）
FORBIDDEN_NAMES = frozenset("""
input include openin read readline openout write immediate special csname endcsname catcode font
filedump mdfivesum filesize filemoddate jobname string meaning detokenize scantokens expandafter
lowercase uppercase let edef gdef xdef futurelet afterassignment everypar everymath shipout output
""".split()) | ALLOWED

# 原来就有定义、被自定义覆盖或借用了也无害的名字（文字重音、点去掉的 i、j，模板里的 \\top）
SAFE_REDEFINE = frozenset("a b c d e f g h i j k l m n o p q r s t u v w x y z top".split())

_DEFINERS = re.compile(
    r"\\(?:def|pgfmathsetmacro|pgfmathtruncatemacro|pgfmathsetlengthmacro)\s*\{?\s*\\([a-z]{1,12})(?![A-Za-z])"
    r"|\\foreach\s*\\([a-z]{1,12})(?![A-Za-z])"
    r"|(?:count|evaluate|remember|variable)\s*=\s*\\([a-z]{1,12})(?![A-Za-z])"
    r"|\bas\s*\\([a-z]{1,12})(?![A-Za-z])"
    r"|/\s*\\([a-z]{1,12})(?![A-Za-z])")   # \foreach \x/\y in …
_CS = re.compile(r"\\([A-Za-z]+|[^A-Za-z])")
_ENV = re.compile(r"\\(?:begin|end)\s*(\{)?")
_PLOTFILE = re.compile(r"\bplot\b[^;]*?\b(?:file|function)\b|gnuplot|\bfile\s*\{", re.S)


def user_macros(body: str) -> set[str]:
    names = {n for m in _DEFINERS.finditer(body) for n in m.groups() if n}
    return names - FORBIDDEN_NAMES


def must_be_undefined(body: str) -> list[str]:
    """要在 TeX 里查「原来没有定义」的自定义名字。"""
    return sorted(user_macros(body) - SAFE_REDEFINE)


def check(body: str) -> list[str]:
    """返回拒绝的理由，空表就是通过。"""
    problems: list[str] = []
    if len(body) > MAX_LEN:
        return [f"主体 {len(body)} 字符，超过 {MAX_LEN}"]
    if "^^" in body:
        problems.append("用了 ^^ 记法")
    if _PLOTFILE.search(body):
        problems.append("用了 plot file / plot function（读写文件）")
    mine = user_macros(body)
    for m in _CS.finditer(body):
        name = m.group(1)
        end = m.end()
        if len(name) == 1 and not name.isalpha():
            if name not in SYMBOLS:
                problems.append(f"控制符号 \\{name!r} 不在白名单")
            continue
        if end < len(body) and body[end].isalpha() and not body[end].isascii():
            problems.append(f"\\{name} 后面紧跟非 ASCII 字母")
            continue
        if name not in ALLOWED and name not in mine:
            problems.append(f"\\{name} 不在白名单")
    for m in _ENV.finditer(body):
        if not m.group(1):
            problems.append("\\begin / \\end 后面没有紧跟 {环境名}")
            continue
        close = body.find("}", m.end())
        env = body[m.end():close].strip() if close >= 0 else ""
        if env not in ENVIRONMENTS:
            problems.append(f"环境 {env!r} 不在白名单")
    pictures = len(re.findall(r"\\begin\s*\{\s*(?:tikzpicture|circuitikz)\s*\}", body))
    if pictures != 1:
        problems.append(f"tikzpicture / circuitikz 环境有 {pictures} 个，要恰好 1 个")
    return list(dict.fromkeys(problems))
