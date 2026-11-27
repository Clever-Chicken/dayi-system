# 群聊回放和盲测

会话 3 做的。用群聊版提示词（skill 仓库 `signal-systems-qa/dist/SOUL-group.md`）把题集里的题一道道喂给模型，渲染出学生会收到的两条（文字加卡片），记用时和 token；训练集拿来找问题改提示词，测试集两个模型盲测打分。含学生照片、昵称和原话，只在本机看，不传外部网站。

## 现状（2026-11-27 北京时间）

- **会话 6 改版（最新，停在图集等用户看）**：第一轮盲测没过（选中的回复能直接发 19/29 = 66%，见 `结果-2026-11-27.md`），按决策第四轮改成「第 1 条短文字 + 波哥式卡片」。
  - 第一次重跑（`train-s6`、`test-s6`，提示词 skill `f87ec6d7`）卡片多了、图反而少了（测试集 4 张降到 1 张，test-08 没画等效电路）。补了一条什么时候照旧画图（`a810da11`），整轮重跑 `train-s6b`、`test-s6b`，**图集和下面的数用这一轮**。
  - `s6b`：Sonnet 5.5、xhigh，71 轮严格格式全对，图 9/9 编成（测试集 6 张），被裁公式 0；出卡片 55 轮；整段用时训练集中位 62.9 秒、最长 187.8，旧测试集中位 84.0、p90 172.3、最长 222.9 秒，没有超 4 分钟的。累计标价约 17.6 美元（含试跑 `s6-try1-*` 和第一次重跑）。
  - 机检（新规则）真问题：两问没用 1. 2. 分组 4 道（train-04、train-32、test-03、test-28），test-15 横拍但看得清的图回了「看不清」固定句，test-01 第 1 条 83 字，3 张卡片有引导语超 20 字（train-02、train-06、sim-04），2 行超 40 字（train-02、train-06）。其余是自变量误报。明细在 `回放-train-s6b.md`、`回放-test-s6b.md`。
  - 图集：`python3 -I 群聊/回放/serve_gallery.py`，内置浏览器开 `http://127.0.0.1:8771/`。
  - 下面几条是会话 3 的记录。
- **训练集**：40 道按推荐改了 11 条候选。
  - 前 10 条改完（`33db37ca`）重跑：答错从 3 道降到 0，能直接发从 25 道升到 37 道（审查子代理判的，不是盲审）。
  - 定稿（`3931c6dc`）上 40 道又跑了一遍：没全审，读过的 19 道没看到退步；用时最长 186 秒，没有超 4 分钟的。
  - 详见 `候选-2026-11-27.md`。
  - 提示词在 skill 仓库 `33db37ca`、`3931c6dc`，私聊两份逐字不变。
- **测试集**：用 `3931c6dc` 的提示词，Sonnet 5.5 和 Opus 5.5 各跑了 30 道（xhigh）。
  - 两边严格格式都是 30/30，图全编成，没有公式被裁，没有超 4 分钟的。
  - 打分页已生成，等用户打分。
- **打分前别看** `回放-test-*.md` 和 `runs/test-*/`：里面按模型列了每道的回答和用时，看了就不盲了。

## 待你做的

1. **打分**：
   - 服务现在已经开着，内置浏览器里也已打开 `http://127.0.0.1:8772/群聊/回放/打分.html`。
   - 关掉以后再打，先执行 `python3 -I 群聊/回放/serve.py`，再开这个地址。
   - 每道给 A、B 各点一档，看错图的勾上；备注可不填。
   - 打完告诉 agent 跑 `summarize.py`。
2. **定用哪个模型**：看 `结果-<日期>.md`。
3. **定思考强度**：现在是 xhigh。high 的对照数据在 `候选-2026-11-27.md`「用时」一节。
4. **看候选里代你定的几条**：`候选-2026-11-27.md` 末尾「代用户定的」，要推翻的说一声。

## 怎么用

都在仓库根目录执行。

**回放**（后台、多道并发；一道题的所有轮在一个 `claude -p` 进程里一轮轮发）：

```bash
python3 -I 群聊/回放/replay.py --set train --label train-s2 --jobs 6
```

```bash
python3 -I 群聊/回放/replay.py --set test --label test-opus --model claude-opus-5-5
```

- `--effort` 默认 xhigh，`--only` 只跑几道，`--render-only` 不重跑模型、只按 `reply.txt` 重新渲染（会话 1 修了渲染器后用）。
- 统计（用时分布、token、格式、出图，外加 `群聊/题集/机检/machine_check.py` 的规则）：`python3 -I 群聊/回放/stats.py train-s2 [--compare train-s1]`，出 `回放-<label>.md`。
- 卡片里被裁掉的公式：`python3 -I 群聊/回放/check_clip.py train-s2`，写 `runs/<label>/clip.json`。

**会话 6 图集**（改前改后对照）：

```bash
python3 -I 群聊/回放/make_gallery.py --train train-s6b --test test-s6b
```

```bash
python3 -I 群聊/回放/serve_gallery.py
```

然后在内置浏览器里开 `http://127.0.0.1:8771/`（跳到图集页）。

**盲测打分**：

```bash
python3 -I 群聊/回放/make_blind.py --labels test-sonnet,test-opus
```

```bash
python3 -I 群聊/回放/serve.py
```

然后在内置浏览器里开 `http://127.0.0.1:8772/群聊/回放/打分.html`。每点一下就存进 `打分.json`，可以关掉再接着打。打完：

```bash
python3 -I 群聊/回放/summarize.py
```

出 `结果-<北京时间日期>.md`：每个模型的答错率、能直接发的比例、分类别结果、平均 token 和用时、超时次数、看错图的题，和第 53 条的通过标准比。

## 口径

- **调用**：`claude -p --system-prompt-file SOUL-group.md --tools "" --setting-sources ""`，题图作为 base64 图片块，在空的临时目录里跑，不存会话。
  - 加 `--setting-sources ""` 是因为不加时 claude -p 会把用户自己的输出风格（Concise）和 advisor 说明塞进上下文。会话 1 的画图实测和会话 2 的机检 g1–g3 没加，用时和本目录的不能直接比。
  - 加了以后上下文里还剩 claude -p 自己的环境段和一段账号提醒；Hermes 也会加自己的平台提示。两边都不是纯 SOUL。
- **思考强度**：`--effort xhigh`，对齐 bot4 的 `reasoning_effort: xhigh`。Hermes 怎么把它换成 API 参数没在台式机上核（会话 3 不动台式机），按名字推断是同一档。
- **用时**：
  - 文字：从发出到流里出现单独一行 `<<<CARD` 的时刻，插件这时发第 1 条；没卡片就是写完的时刻。
  - 整段：模型写完加 Mac 上渲染卡片的时间。台式机渲染一张卡片要 2.5–4.4 秒，比 Mac 慢 1–2 秒，没加进来。
  - 超 4 分钟按第 50 条只发文字、卡片作废；超 5 分钟超过总上限；文字就超 5 分钟是学生什么都收不到。
- **token**：从 stream-json 的 result 事件读，思考 token 是 `output_tokens_details.thinking_tokens`，已含在输出里。费用是 claude -p 报的标价，中转站实际扣的另算。
- **引用追问**（题集里 `quote: prev` 的那轮）：在文字前加一行「（引用了你上一条回复）」，同 `machine_check.py`。插件真实怎么写由会话 4 定。

## 文件

| 文件 | 作用 |
|---|---|
| `replay.py` | 回放：跑模型、调 `群聊/render/render_reply.py`、记用时 token |
| `stats.py` → `回放-<label>.md` | 每轮回放的统计和机检 |
| `check_clip.py` | 查卡片里比卡片宽、被裁掉的公式（render 的 report.json 查不出来） |
| `make_blind.py` → `打分.html`、`盲测/对应.json` | 测试集两份回答按固定种子打乱成 A、B；对应关系只在 `对应.json`，页面里没有模型名、用时、token |
| `serve.py` | 只听 127.0.0.1 的打分服务，只给打分页、`盲测/img/`、`data/days/resources/`；分数写 `打分.json` |
| `summarize.py` → `结果-<日期>.md` | 打完分后的汇总。会话 6 起主口径是「选中的回复」：用户一般只给较好的那份打档，每份打了档的回复各算一份 |
| `批注处理-2026-11-27.md` | 第一轮盲测的批注逐条怎么处理的（写进提示词、渲染、特例不写） |
| `make_gallery.py` → `图集-会话6.html` | 会话 6 的改前改后图集：学生原话和题图、改前用户选中的回复、改后的文字和卡片、用时、机检 |
| `serve_gallery.py` | 只听 127.0.0.1 的只读服务，只给图集页、题图、卡片 PNG，默认端口 8771 |
| `候选-<日期>.md` | 训练集回放找到的问题和提示词候选修改 |
| `runs/<label>/` | 每道题一个目录：`meta.json`（用时、token、渲染结果）、`t<N>/reply.txt`（模型原样回复）、`t<N>/render/`（`text.txt`、`card.png`、`report.json`）；`run.json` 记模型、思考强度、提示词 md5 和 skill 仓库提交号。`stream.jsonl`、`stderr.txt`、`build/`、`figs/` 不进 git |
