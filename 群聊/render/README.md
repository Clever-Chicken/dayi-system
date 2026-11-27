# 群聊卡片渲染

会话 1 做的。读一段完整的模型群聊回复，按 `docs/群聊机器人计划.md`「接口约定」拆出第 1 条文字和卡片，出卡片 PNG 和一份 JSON 报告。Mac 和台式机都能跑，核心只用 Python 标准库。

## 怎么调

```bash
python3 群聊/render/render_reply.py 回复.txt --out 输出目录
```

- 也能 `- ` 从标准输入读，或在 Python 里 `from render_reply import render_reply; report = render_reply(文本, Path(输出目录))`。
- 退出码：有卡片且卡片出成了、或者本来就没卡片，是 0；拆不出文字或卡片没出成，是 1。
- 台式机上正式用时不直接调它，而是调 `windows/jail_client.py` 的 `render_in_jail(文本)`：交给低权限账号 texjail 下常驻的 `windows/jail_worker.py` 渲染（见 `windows/低权限账号.md`）。

输出目录里：

| 文件 | 内容 |
|---|---|
| `text.txt` | 第 1 条文字。会话 7 起过了一遍 `unicode_fix.fix_text` 的兜底转写（第 74 条，见下），别的不改；删 `MEDIA:` 和本机路径是插件的事（第 55 条） |
| `card.png` | 卡片，375 宽 3 倍，1125 px 宽。没有卡片块就没有这个文件 |
| `figs/figN.png` | 每张图单独的透明底 PNG（已嵌进卡片） |
| `build/figN.{tex,pdf,log}` | 编译留下的，排错用。图自动修留下了新图时，原图的改名成 `figN.orig.*` |
| `report.json` | 见下 |

## 报告 report.json

| 字段 | 意思 |
|---|---|
| `ok` | 文字拆出来了，且该有的卡片出成了 |
| `format_ok` | 严格按约定写对：标记、模板名都对，步骤里没有 `$` 公式、`**`、没配对的 `\( \)`（这些也记进 `repairs`），`errors` 为空 |
| `katex_errors` | 写坏的公式（KaTeX 解析错误），照样以红字显示，不算进 `format_ok` |
| `formulas_shrunk` | 比栏宽（343 px，会话 6 之前是 307 px）、缩小字号后放下了的公式：`display`（是不是单独一行）、`scale`（缩到原字号的几倍）、`over_px`（0）、`tex`（原式前 80 字） |
| `formulas_clipped` | 缩到下限（原字号的 0.65 倍）还超宽、截图里右边仍被裁掉的公式，字段同上，`over_px` 是还超出的像素。不算进 `ok`、`format_ok`，要看的人自己查 |
| `repairs` | 解析时修过的地方（代码块包着、模板名写错、没写 `CARD>>>` 等），修过照样出卡片 |
| `errors` | 修不了的（没有第 1 条文字、卡片里没步骤） |
| `has_card`、`steps`、`text_chars` | 有没有卡片块、几步、第 1 条多少字（会话 7 起按转写后的算） |
| `unicode_fixes` | 会话 7 加：兜底转写改了哪些行，每项 `line`（从 1 数）、`before`、`after`；认出但没转的（3½ 这种带分数）多一个 `skipped` |
| `headings` | 会话 7 加：认出来的小标题，每项 `step`（第几步）、`kind`（`part` 题号 / `ask` 学生的第几问）、`label` |
| `figures[]` | 每张图：`template`、`ok`、`stage`（失败在哪一步：filter 白名单 / xelatex / size / pdftocairo）、`reason`（白名单理由或 log 里第一处 `!` 错误）、`cm`（宽、高）、`seconds`、`checks` |
| `figures[].checks` | 两个检查（`figure_geometry.py`、`check_overlap.py`），只记不拦：`ran`、`problems`（「不合」「警告」开头的行和压线、字近）；没装 pymupdf 时 `ran: false`（台式机就是这样） |
| `figures[].autofix` | 会话 7 加，只有检查报了「轴名」「横轴两端」的图才有：`changes`（改了 `\examaxis` 的哪个数）、`before`（改前的问题）、`after`（重编后的问题）、`kept`（留没留新图）、`why`（没留或没修的理由）、`seconds`。留了新图时 `checks` 是新图的 |
| `card` | `ok`、`height`（CSS px）、`px`（PNG 宽高）、`katex_errors`（写坏的公式，照样以红字显示）、`formula_fit`（缩过字号的公式，上面两项就是从它分出来的）、`seconds`、`reason` |
| `notes` | 卡片文字里删掉的网址、去掉的 `**`、按文字显示的 HTML 标签、用了 `$` 的公式 |
| `seconds` | 渲染总用时 |

编译失败的图跳过，卡片照出（第 48、49 条）。

## 卡片版式（2026-11-27 会话 6，决策第 64 条）

照波哥真题解析排：每步是「一行短引导语 + 下面居中的公式」，不再有海蓝圆圈编号，栏宽从 307 px 放宽到 343 px（卡片左右边距各 16 px），单独一行的公式约 25 个字符宽就满。步骤文字以 `(1)`、`（2）`（1–9）开头的，是那一问的第一步：`card.part_label()` 把编号拿出来排成海蓝的小标题，这一步上面多留一点空；`(12)` 这类不认。回复格式不变。（会话 7 起小标题改成红色、编号后面要带空格，另认「1. 识别词：」，见上一节。）图框宽 325 px（`FIG_BOX_PX`）。

## 样式、小标题、图自动修、Unicode 兜底（2026-11-27 会话 7，决策第 70–75 条）

- **配色**照波哥真题解析成品：正文和公式黑色；左边竖条、「补充讲解」标签底色和分问小标题（加粗）都是红 `#EE0000`（小标题原定紫 `#7030A0`，用户看样张后改成红，第 85 条）；图框白底、浅灰边 `#D9D9D9`。图里的红线 `#FF0000` 不动。
- **标题行**：只有左边红竖条和「补充讲解」标签（字 15 px，原来 12 px，内边距和圆角跟着放大）。去掉了「结论怎么来的」和斜放的水印；第一版右上角放过黑色楷体「通信考研波哥」，用户看样张后说先不加（第 84 条），撤掉了。
- **正文不动**：15 px、栏宽 343 px、一行公式约 25 个字符。
- **`\boxed{}`**：KaTeX 默认的边线 0.04em 写在行内样式里，用 `!important` 改成 1 px 黑色。比栏宽的框照「超宽公式缩字号」处理。
- **两种小标题**，认法在 `reply_format.heading()`（卡片和插件、机检共用）：
  - 题号：`(1) `、`（2） `，编号后面**要带空格**；`(5)说明…`、`（3）极点…` 不认，照普通文字排。
  - 学生的第几问：`1. 识别词：`，编号、点、空格、识别词、冒号都要有，识别词 1–12 个字（去掉 `\( \)` 和空格数），里面不能有句中标点；识别词里的公式照样交给 KaTeX。`1.5 倍：`、`1. 先求 X(z)，再看：`、`1. 引导语` 不认。
  - 两种都排成红色加粗，这一步上面多留一点空。红色给整个小标题（「(1)」「1. H(z)：」连识别词和冒号），后面的引导语照正文黑色。
  - 学生分几问时照学生的问法写「1. 识别词：」，就算对应题目的 (1)、(3)（第 86 条）；这是提示词的事，渲染两种都认。
- **图自动修**（`figure_fix.py`）：`figure_geometry.check` 报「不合 轴名」或「不合 横轴：」时，同时给出要放长多少厘米（目标约 0.2 cm）和量出来的轴长；`figure_fix.patch` 按轴长 ÷ 坐标跨度换成坐标单位，ymax 加（轴名）、xmin 减（左端）、xmax 加（右端），再编一次、再查一次。编成、这两类不再报、问题总数没变多才留新图，否则留原图，理由记进 `autofix.why`。只修主体里恰好一个 `\examaxis`、前四个参数都是写死的数的图。别的问题（压线、字近）照旧只记。检查要 pymupdf：Mac 是 1.28.2；台式机 `C:\Python314` 2026-11-27 按用户要求装了 2.2（第 87 条，装在系统 site-packages，texjail 账号也用这个 python），台式机上同样自动修，修出来和 Mac 一样，一张图的卡片连自动修 4.2–4.3 秒。
- **Unicode 兜底**（`unicode_fix.py`，只用标准库，能单独 import，插件先发文字时也调它）：½ 这类分数字符写成 1/2（两边都是空格、汉字和全角标点、= + − · < >、括号的内侧时直接写，别的一律加括号；3½ 带分数不转）；`∫₀¹`、`∫₀^∞`、`∫₀^{+∞}`、`∫_(a)^(b)`、`∫_{a}^{b}` 写成 `∫[a→b]`（限里的 0₋ 写 0⁻；`^2π`、`^T/2`、`^t₀` 这种不带括号、认不全的上限不转）；0₋、0₊ 写成 0⁻、0⁺。Σ、lim、下标不转。转两遍和一遍结果一样。`python3 unicode_fix.py 文件…` 打印改了哪些行。
- 顺手修了 `figure_geometry.py` 的一个潜伏错误：`GROUP_TOL` 没定义（从波哥画图 skill 改来时漏了，原值 0.05），纵轴伸多了的那条判断一走到就抛 NameError，整张图的检查记成「没跑成」。自动修放长纵轴后可能走到这里，所以补上。

## 卡片排版的三处处理（2026-11-27 会话 5 补修）

会话 3 回放时发现的，都在 `card.py` 的页面脚本里做，不改模型写的字：

- **超宽公式缩字号**：卡片栏宽 307 px（会话 6 起 343 px），`.katex-display` 是 `overflow:hidden`，原来比栏宽的公式右边直接被裁掉、报告还报正常（训练集第一轮 11 张卡片有 5 张）。现在字体加载完后逐个量（`.katex-html` 的 scrollWidth 和 clientWidth、右边界和栏的右边界，量法同 `群聊/回放/check_clip.py`），超了就把这个公式的字号缩到放得下，最多缩到 0.65 倍（`card.MIN_SCALE`）；还放不下的记进 `formulas_clipped`。行内公式也量。
- **标点不落行首**：公式是 inline-block，浏览器在它前后总能断行（CSS Text 3 为了兼容这么规定，标点禁则管不到），所以公式后紧跟的「，。、；：！？）」等会单独折到下一行行首。现在把紧跟的这几个标点挪进公式最后一段的末尾，跟公式一起换行。标点仍然转义，用 `textContent` 放进去。
- **行内 `\dfrac` 按 `\tfrac` 排**：行内的大号分式把行距撑开。KaTeX 渲染行内公式时把 `\dfrac` 定义成 `\tfrac`；单独一行的 `\[ \]` 照原样。写法说明里也改了口径（行内写 `\tfrac` 或 a/b）。

## 文件

| 文件 | 作用 |
|---|---|
| `render_reply.py` | 入口 |
| `reply_format.py` | 按接口约定拆回复，记严格格式对不对和修了什么 |
| `render_tikz.py` | 编一张图：白名单 → xelatex → pdftocairo。`--templates-selftest` 把 11 个模板各编一遍 |
| `texfilter.py` | TikZ 主体的白名单 |
| `card.py` | 卡片 HTML 和无头 Chrome 截图 |
| `figure_geometry.py`、`check_overlap.py`、`overlap_core.py` | 两个检查，从波哥画图 skill 改来 |
| `figure_fix.py` | 图的两类排版问题自动修（会话 7） |
| `unicode_fix.py` | 第 1 条的 Unicode 兜底转写（会话 7） |
| `会话7/` | 会话 7 用新样式重渲染 s6b 的脚本和统计（`README.md`），重渲染的 PNG 不进 git |
| `templates/` | 11 个模板和 `tikz-preamble.tex`（从波哥画图 skill 拷来，字体按平台换，去掉了规格、图审、Word 排版的说明） |
| `katex/` | KaTeX 0.16.22（本地，渲染时内联进页面） |
| `写法说明.md` | 给模型看的回复格式和 11 个模板写法，会话 2 放进群聊版提示词 |
| `selftest/run_selftest.py` | 自测：恶意输入、格式解析、写法说明的例子、排版、样式、Unicode 兜底、图自动修 |
| `windows/` | 台式机低权限账号：`jail_worker.py`、`jail_client.py`、`setup_texjail.ps1`、`低权限账号.md` |

和波哥画图 skill 不一样的地方：去掉了锁审、图审、规格；去掉了 Word 定宽（图高补到档、宽 16.6 cm、同组等高、下放）；去掉了「ω 印成 w、函数名改斜体」，因为卡片文字是 KaTeX，图里也照常写 `\omega`，两边一致。宽改成按卡片算：超过 9.8 cm 会缩小，检查里记一笔。

## 安全

- **TeX Live 2026 的 `openin_any` 已经是空操作**（`texmf.cnf` 原文：as of 2026, openin_any no longer has any effect）。实测 `openin_any=p` 下 `\input`、`\openin`、`\filedump` 照样能读绝对路径的文件，Mac 和台式机都一样。所以：
  - 模型写的 TikZ 主体先过白名单 `texfilter.py`：只认列出的绘图命令、预导言的宏和常见公式命令；`\begin{…}` 的环境名也要在单里；`^^`、`plot file` 一律拒；主体里自定义的名字编译时再在 TeX 里查一遍原来没有定义。不过白名单就整张图不编。
  - `plot file`、`plot function` 是路径关键字不是命令，能用宏拆开躲过正则，所以包装层另把 `\pgfplotxyfile`、`\pgfplotxyzfile`、`\pgfplotgnuplot` 改成直接报错。
  - 台式机上靠低权限账号 texjail 兜底：它读不到 `C:\Users\Administrator`（含 hermes 目录和 `.env`）。
- 仍然照决定加着：`-no-shell-escape`、`shell_escape=f`、`openout_any=p`（这个还有效）、`openin_any=p`（无效，照设）、在新建的临时目录里编译。
- 子进程的环境变量只从白名单拷（不带 gateway 进程里的 key；否则 kpathsea 会把 `$变量` 展开进报错信息）。
- xelatex、pdftocairo、Chrome 都有超时，超时连子进程一起杀；图超过 40 cm 不出 PNG，PNG 长边不超过 2400 px。
- 卡片：步骤文字全部转义，公式放在 `data-tex` 属性里交给 KaTeX（`trust: false`、`maxExpand`、`maxSize`），渲染完删掉属性；`\href`、`\url`、网址先删；页面自包含、CSP `default-src 'none'`、Chrome 代理指向不存在的端口。

自测（每次改完都跑）：

```bash
python3 群聊/render/selftest/run_selftest.py
```

2026-11-27 的结果：Mac 和台式机（Administrator 下）都全过。33 条恶意 TeX（台式机多一条 UNC 路径）全部挡住：31 条被白名单拦下，「用宏把 plot file 关键字拆开」那 2 条能过白名单，被包装层里改成报错的 `\pgfplotxyfile`、`\pgfplotgnuplot` 拦下（这是审查时找到的口子，已补）；关掉白名单的对照组里，Mac 有 14 条、台式机有 12 条真的读到了假密钥（证明 openin_any 确实无效，也证明检测本身灵）；`$变量` 那条被环境变量白名单挡住，`\write18`、`\openout` 被 TeX 自己挡住。卡片 11 条恶意输入渲染后 DOM 里都没有链接、图片、脚本和事件属性。

2026-11-27 会话 5 改了卡片排版后在 Mac 上重跑：全过。卡片恶意输入加了一条「公式后标点接 HTML」，共 12 条；另加「排版」3 条（超宽公式缩小、缩到下限的记进报告；标点接进公式；行内 `\dfrac` 按 `\tfrac` 排、单独一行不变）；写法说明的例子多了一个双链流图，12 个都编得出。TeX 和模板没动；台式机在 Administrator 下、只在 `%TEMP%` 的临时目录里也重跑了一遍，全过（TeX 34 条含 UNC 路径），跑完删了临时目录。前后对照和回归数字见 `补修/README.md`。texjail 账号下的隔离自测要等账号建好（`windows/setup_texjail.ps1` 最后一步）。

2026-11-27 会话 6 改了卡片版式后重跑：Mac 和台式机都全过。「排版」改成 4 条：「超宽公式缩小」的测试式子加长一项（栏宽变宽后原来那条已经放得下）；新加「分问编号排成小标题、没有圆圈编号」。台式机用 `C:\Python314\python.exe` 在 `%TEMP%\qqrender-s6` 里跑（拷过去时去掉了 `补修/`），TeX 34 条全挡，对照组 12 条读到假密钥；同一份回复在台式机和 Mac 上渲染出的卡片都是 1125×2118。跑完删掉了临时目录，没碰 hermes 目录和 `.env`。

2026-11-27 会话 7 改了样式、小标题，加了图自动修和 Unicode 兜底后重跑：Mac 和台式机都全过。新加三组：「样式」3 条（配色、标题行只有「补充讲解」、`\boxed` 没有 KaTeX 错误且超宽时照样缩）；「Unicode 兜底」20 条（审查时补了 4 条 s6b 里没出现过、按旧规则会变意思的写法）；「图自动修」7 条（改 `\examaxis` 的纯函数 5 条，加 s6b 里 test-25、train-07 两张图编译后重查）。台式机装 pymupdf 之前「编译后重查」记跳过，装了以后 7 条都跑了、全过。「排版」里的分问用例改成两种小标题，加了 `(5)说明`、`（3）极点` 不算的。台式机用 `C:\Python314\python.exe` 在 `%TEMP%\qqrender-s7` 里跑（拷过去时去掉了 `补修/`、`会话7/`），TeX 34 条全挡，对照组 12 条读到假密钥；同一份回复在台式机和 Mac 上渲染出的卡片都是 1125×1482（那时还有右上角楷体）。跑完删掉了临时目录，没碰 hermes 目录和 `.env`。
