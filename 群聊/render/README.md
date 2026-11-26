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
| `text.txt` | 第 1 条文字，原样。删 `MEDIA:` 和本机路径是插件的事（第 55 条），这里不改 |
| `card.png` | 卡片，375 宽 3 倍，1125 px 宽。没有卡片块就没有这个文件 |
| `figs/figN.png` | 每张图单独的透明底 PNG（已嵌进卡片） |
| `build/figN.{tex,pdf,log}` | 编译留下的，排错用 |
| `report.json` | 见下 |

## 报告 report.json

| 字段 | 意思 |
|---|---|
| `ok` | 文字拆出来了，且该有的卡片出成了 |
| `format_ok` | 严格按约定写对：标记、模板名都对，步骤里没有 `$` 公式、`**`、没配对的 `\( \)`（这些也记进 `repairs`），`errors` 为空 |
| `katex_errors` | 写坏的公式（KaTeX 解析错误），照样以红字显示，不算进 `format_ok` |
| `repairs` | 解析时修过的地方（代码块包着、模板名写错、没写 `CARD>>>` 等），修过照样出卡片 |
| `errors` | 修不了的（没有第 1 条文字、卡片里没步骤） |
| `has_card`、`steps`、`text_chars` | 有没有卡片块、几步、第 1 条多少字 |
| `figures[]` | 每张图：`template`、`ok`、`stage`（失败在哪一步：filter 白名单 / xelatex / size / pdftocairo）、`reason`（白名单理由或 log 里第一处 `!` 错误）、`cm`（宽、高）、`seconds`、`checks` |
| `figures[].checks` | 两个检查（`figure_geometry.py`、`check_overlap.py`），只记不拦：`ran`、`problems`（「不合」「警告」开头的行和压线、字近）；没装 pymupdf 时 `ran: false`（台式机就是这样） |
| `card` | `ok`、`height`（CSS px）、`px`（PNG 宽高）、`katex_errors`（写坏的公式，照样以红字显示）、`seconds`、`reason` |
| `notes` | 卡片文字里删掉的网址、去掉的 `**`、按文字显示的 HTML 标签、用了 `$` 的公式 |
| `seconds` | 渲染总用时 |

编译失败的图跳过，卡片照出（第 48、49 条）。

## 文件

| 文件 | 作用 |
|---|---|
| `render_reply.py` | 入口 |
| `reply_format.py` | 按接口约定拆回复，记严格格式对不对和修了什么 |
| `render_tikz.py` | 编一张图：白名单 → xelatex → pdftocairo。`--templates-selftest` 把 11 个模板各编一遍 |
| `texfilter.py` | TikZ 主体的白名单 |
| `card.py` | 卡片 HTML（A 样式）和无头 Chrome 截图 |
| `figure_geometry.py`、`check_overlap.py`、`overlap_core.py` | 两个检查，从波哥画图 skill 改来 |
| `templates/` | 11 个模板和 `tikz-preamble.tex`（从波哥画图 skill 拷来，字体按平台换，去掉了规格、图审、Word 排版的说明） |
| `katex/` | KaTeX 0.16.22（本地，渲染时内联进页面） |
| `写法说明.md` | 给模型看的回复格式和 11 个模板写法，会话 2 放进群聊版提示词 |
| `selftest/run_selftest.py` | 自测：恶意输入、格式解析、写法说明的例子 |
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

2026-11-27 的结果：Mac 和台式机（Administrator 下）都全过。33 条恶意 TeX（台式机多一条 UNC 路径）全部挡住：31 条被白名单拦下，「用宏把 plot file 关键字拆开」那 2 条能过白名单，被包装层里改成报错的 `\pgfplotxyfile`、`\pgfplotgnuplot` 拦下（这是审查时找到的口子，已补）；关掉白名单的对照组里，Mac 有 14 条、台式机有 12 条真的读到了假密钥（证明 openin_any 确实无效，也证明检测本身灵）；`$变量` 那条被环境变量白名单挡住，`\write18`、`\openout` 被 TeX 自己挡住。卡片 11 条恶意输入渲染后 DOM 里都没有链接、图片、脚本和事件属性。texjail 账号下的隔离自测要等账号建好（`windows/setup_texjail.ps1` 最后一步）。
