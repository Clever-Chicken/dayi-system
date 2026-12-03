# 答疑系统：答疑记录清洗、复盘和 Hermes 机器人

这个仓库管三样东西：QQ 答疑记录的清洗和复盘，Mac 端和 Hermes 的回归测试，台式机上 4 个 Hermes 机器人的插件和运维工具。答疑提示词 skill 本身不在这里，见下面「答疑提示词」。

时间一律是北京时间。核心代码和文档随提交同步到 GitHub 私有仓库 `Clever-Chicken/dayi-system`，学生数据只在本地，见 `AGENTS.md`「同步到 GitHub」。

- 决策：`docs/决策记录.md`
- 复盘工作流以后怎么做：`docs/复盘工作流计划.md`
- 第一阶段（11-24 skill 原位优化和数据分析）交接：`docs/第一阶段交接.md`
- 最新的主会话交接（11-29：通路验证过了、4 个机器人换成 GPT、GPT 版验收过线，下一步针对 GPT 优化画图）：`docs/主会话交接-2026-11-29.md`
- QQ 群里直接 @ 的答疑机器人（bot4）执行计划：`docs/群聊机器人计划.md`，决定见决策记录第三轮；第一轮盲测后的回复改版见第四轮（第 57–69 条）；看完会话 6 图集后的样式和写法改版见第五轮（第 70–83 条）；看完 s7 图集后的写法调整见第六轮（第 88–99 条），之后的补充见第六轮补（第 100–105 条）、第六轮再补（第 106–109 条，框和新测试集验收）

## 仓库布局

```
答疑系统/
├─ README.md
├─ docs/        决策记录、复盘工作流计划、第一阶段交接
├─ pipeline/    清洗、复核、MinerU、Hermes 快照脚本（原 scripts/）
├─ hermes/      Hermes 插件 qq-forward-threads 和部署、回滚、重启、健康检查工具（原 hermes-plugin/）
├─ 回归测试/    提示词回归：题目、新旧提示词、运行结果、对照、机检脚本
├─ 复盘/        每期候选清单和分析数据包，如 2026-11-候选清单.md、2026-11/
├─ 群聊/        群聊机器人：渲染、题集、回放、通路验证
├─ tools/       GitHub 同步脚本 github_sync.py、提交钩子、自测
└─ data/        数据（只有 review/ 进 git）
   ├─ raw/      只读原始快照：claude/、hermes/、mineru/
   ├─ days/     日文件，days/resources 软链接到 QQ 导出的 resources
   ├─ threads.jsonl
   ├─ review/   复核包和复核结果
   └─ backup/   改动前的备份
```

- 脚本按自己所在位置找仓库根目录，数据都在 `data/` 下，在哪个目录执行都行。下面的命令默认在仓库根目录执行。
- 只有两个外部路径写死在脚本里：QQ 导出目录 `/Users/shaohongji/Documents/QQChatExporter/exports`，以及 Mac 答疑文件夹 `/Users/shaohongji/Documents/日常对话/答疑`（回归测试用）。
- 2026-11-24 从 `日常对话/11-16/答疑记录` 搬过来。`回归测试/runs/*/*.jsonl` 和 `data/raw/mineru/*.log` 里的旧路径是运行当时的记录，没有改，这两类文件也不进 git。

## 产物在哪

| 产物 | 位置 | 说明 |
|---|---|---|
| 日文件 | `data/days/2026-09-22.md` 到 `data/days/2026-11-30.md`，共 70 个 | 每个文件先写线程层，再写全量层。`data/days/resources` 软链接到 QQ 导出的 `resources`，图片用相对路径。缺数据的天在文件开头标「数据缺口」 |
| 线程表 | `data/threads.jsonl`，1440 行，一行一个线程 | 字段有编号、提问人、回复人角色、首次回复用时、结尾信号、知识点（`topics`）、`subject`（是否学科问题）、小呆回复的来源标签、题图的 MinerU 摘要和全文 |
| 复核结果 | `data/review/week-XX.json`（复核员写的）、`data/review/week-XX.final.json`（换成 QQ 消息 id 的版本） | 每周 1–2 份，共 17 份。复核员拿不准的地方写在各自 final 的 `notes` 里 |
| 固定的线程编号 | `data/review/thread_ids.json`，1398 个 | 线程第一条消息的 id → 线程编号。`clean.py` 只读不写，见「怎么重跑」 |
| MinerU 原始结果 | `data/raw/mineru/<md5>.md`，共 2837 张，索引在 `data/raw/mineru/index.jsonl` | |
| 原始数据快照 | `data/raw/claude/`（Claude 答疑会话，`other/` 是后补的）、`data/raw/hermes/`（4 个机器人的 `state.db`，`snap-*` 是后来补拷的） | 只读副本 |
| 答疑提示词 | `/Users/shaohongji/Pictures/skill 中心仓库/skills/signal-systems-qa/` | 不在本仓库，见「答疑提示词」 |
| 回归测试 | `回归测试/` | 7 道题（原 5 道，加 q6、q7）。最近一轮看 `对照-mac-2611.md`、`对照-hermes-2611.md`、`机检-r2.md`；合并那轮看 `评审.md`、`对照-mac.md`、`对照-hermes.md` |
| 复盘 | `复盘/2026-11-候选清单.md` | 15 条候选修改，等你挑。证据在 `复盘/2026-11/`，数据包由 `复盘/build_packs.py` 生成 |
| Hermes 插件和工具 | `hermes/` | 插件本体 `qq-forward-threads/`，部署和回滚用 `deploy.py`，重启用 `restart.ps1`，健康检查用 `health.py`，更新后检查用 `check_compat.py` |
| 改动前的备份 | `data/backup/2026-11-25/` | 旧 `SKILL.md`、旧 `SOUL.md`、答疑文件夹旧的 `settings.local.json`；第一阶段改动前的 Claude 设置和全局 skill 链接 |

### 数字

下面两条是 2026-11-30 补导出后的数。再往下的来源标签、题图和 MinerU 明细还是 11-24 那次的，没有重算。

- 全量 13824 条消息。去噪：表情 475 条，系统消息 160 条，学生撤回提示 157 条，广告 2 条，讲义邮寄通知 1 条。
- 线程 1440 个，其中 1398 个复核过：第 01 周是试跑，由主代理的 fork 复核；第 02–10 周由 16 个 Sonnet 复核员复核。复核过的里面，学科问题 1319 个。没复核的 42 个是补回的消息：10-31 有 18 个，11-06 有 2 个，11-07 有 11 个，11-13 有 9 个，11-14 有 2 个，里面都没有小呆的发言。全部 1440 个按主答人分：小呆 666，阿乐 692，老师 51，无人回复 18，同学 13。
- 小呆 11 月在群里主答 264 道学科问题（另有 2 道老师先答、小呆也参与），逐题表在 `日常对话/11-30/答疑统计.csv`，口径见决策第 144 条。
- 小呆回复的来源标签（`clean.py` 的汇总口径）：
  - 手写 2314 条，agent 原样 49 条，agent 改过 47 条，疑似 agent 6 条。疑似 agent 是找不到对应的复制段，只能凭公式符号判断的。
  - 只发了图片的 286 条回复没有文字可比，不打标签。
- 题图 2682 处引用：
  - 已解析 2377 处；
  - 无文字 180 处，是 MinerU 只认出图形、没认出文字的；
  - 图缺失 121 处，是导出里本来就没有这些图；
  - 跳过 4 处，是表情或过小的图。
- 标了「识别差」的手写图 215 处。
- MinerU 共 2444 张：
  - 云端解析 2363 张；
  - 本地解析 15 张，是云端返回 HTTP 403 之后补的；
  - 66 张云端返回无内容，记为空结果。
- 旋转后识别出更多文字的有 46 张：第一轮 20 张，11-25 补做旋转重试时又多了 26 张。补做的 76 张里，有 2 张转两个方向都识别不出内容，下次运行 `mineru_rotate_retry.py` 会再试。

## 怎么重跑

命令都在仓库根目录 `/Users/shaohongji/Documents/Project/答疑系统` 执行。

**有了新导出**：把 QQChatExporter 的 HTML 放进 `/Users/shaohongji/Documents/QQChatExporter/exports`，然后：

```bash
python3 -I pipeline/clean.py
```

它会：

- 读全部 `group_*.html` 和 `friend_*.html`，按消息 id 合并；
- 套用所有 `data/review/*.final.json`，已复核过的线程边界保留；
- 重打来源标签，重写 `data/days/` 和 `data/threads.jsonl`。

没出现在任何 final 里的新消息，只有规则切分的结果，在 `data/threads.jsonl` 里是 `"reviewed": false`。

- **处理到哪天**：默认到最新一条消息那天，要提前截止再加 `--end`。
- **线程编号**：`data/review/thread_ids.json` 里的编号不变，新线程接着当天最大的固定编号往后编。`clean.py` 不会往这个文件里加，所以没固定的编号重跑后可能会变；新的一周复核完，把新线程的「第一条消息 id → 编号」加进去，已有的不要改。
- **同一条消息有几份**：用文件名排在前面的那份，也就是旧的。重导同一段以后，把旧文件移出导出目录（11 月的三份旧文件在 `data/backup/2026-11-30-补导出前/旧导出/`）。
- **导出可能漏消息**：QCE 显示「导出完成」也可能不全。重导一两次看条数变不变；要确认就导一份 JSON，核对 `seq` 有没有缺。

**补导出落在已复核的周里**（比如 10-31 的群聊在第 06 周）：要复核新消息，就得把这一周整周重新复核一遍。

1. 先出包。final 还在，包里显示的就是已复核过的边界：

   ```bash
   python3 -I pipeline/clean.py --packs --weeks 06
   ```

2. 把这一周旧的复核结果挪走，比如挪到 `data/backup/`：`data/review/week-06*.json`，以及 `data/review/week-06*.final.json`。

   一定要挪：新包分成几份可能和旧的不一样（比如 06a、06b 变成 06a、06b、06c），旧 final 留着会和新 final 重叠。
3. 按下面「复核新的一周」第 2–4 步做。

**新图片要解析**（可以续跑，已有结果的图会按哈希跳过）：

```bash
python3 -I pipeline/mineru_all.py
```

云端拒绝的图用下面这条逐张走本地 MinerU：

```bash
python3 -I pipeline/mineru_local_rest.py
```

给还没做过旋转重试、而且识别出的文字很少的 jpg 补做 90° 和 270° 重试：

```bash
python3 -I pipeline/mineru_rotate_retry.py
```

`mineru_all.py` 现在会自己做这一步，这个脚本是给 11-25 之前解析的图补的。

解析完后只重新渲染，不重新切线程：

```bash
python3 -I pipeline/merge_mineru.py
```

**复核新的一周**（比如第 10 周；11-24 算在第 09 周里，所以第 10 周是 11-25 到 11-30）：

1. 出复核包：

   ```bash
   python3 -I pipeline/clean.py --packs --weeks 10
   ```

   不加 `--weeks` 时，会给所有还没有 final 的周出包。
2. 让复核员按包开头的说明写 `data/review/week-10.json`。
3. 校验，errors 和 warnings 都要为空：

   ```bash
   python3 -I pipeline/apply_review.py --check 10
   ```

4. 写 final，并重建 `data/days/` 和 `data/threads.jsonl`：

   ```bash
   python3 -I pipeline/apply_review.py 10
   ```

- **顺序不能乱**：复核结果还没 apply 之前，不要给同一周重出包。重出会改写 keys 文件，之前写的 `week-XX.json` 就对不上了，会被拒绝。
- **超长的周**：单份超过 12 万字时，会按天切成 a、b 两份，每份单独复核，各自出 final。

**拷 Hermes 快照**：`pipeline/hermes_snapshot.py` 要在台式机上用 Hermes 自带的 python 跑，用法见文件开头。Hermes 会话保留 90 天，Claude 会话保留 60 天，至少每月拷一次。

## 答疑提示词

- 源文件在 `/Users/shaohongji/Pictures/skill 中心仓库/skills/signal-systems-qa/`，git 历史在 `skill 中心仓库/skills` 这个仓库里，由 skills-manager 自动备份。
- 由 skills-manager 管理（id `c04c4f76`），只部署到项目 agent「答疑」（key `dayi`），也就是 `日常对话/答疑/.claude/skills`。别的文件夹里看不到它。
- 编辑 `src/qa.md`，然后在 skill 目录执行：

  ```bash
  python3 scripts/build.py
  ```

  它从 `src/qa.md` 生成 `SKILL.md`（Mac 用）和 `dist/SOUL.md`（Hermes 用）。术语表在 `references/术语.md`。
- 要推到台式机的 4 个机器人，改为执行：

  ```bash
  zsh scripts/sync_hermes.sh
  ```

  这一步会先构建，再推 SOUL，并把每个机器人的旧 SOUL 备份到 `%LOCALAPPDATA%\hermes\backups\soul-<时间>\`。新会话就会用上，要让开着的会话也立刻切换，才需要重启 gateway。改完在 `skill 中心仓库/skills` 这个仓库里提交。
- 改之前先在本仓库 `回归测试/` 跑一遍新旧对照。

## Hermes 现状和回滚

- **已部署**：4 个机器人（default、bot2、bot3、bot4）都是新 SOUL（`5560dd3b` 那一版），都装了 `qq-forward-threads` 插件。
  - 11-24 第一阶段把 `retention_days` 从 3 改成 90，重启了 gateway（新 pid 9772），健康检查通过。旧 config 备份在 `%LOCALAPPDATA%\hermes\backups\retention-20261125-1016\<机器人>\config.yaml`。
  - 插件部署时的健康检查记录在 `hermes/health-20261125.json`。
  - 台式机上合并前旧 SOUL 的备份在 `%LOCALAPPDATA%\hermes\backups\qa-20261125\<机器人>\SOUL.md`，`5560dd3b` 之前那版在 `%LOCALAPPDATA%\hermes\backups\soul-20261124-1843\`。
  - 2026-11-29 通路验证时，按你的决定把 bot4 的模型换成 `gpt-6.2-sol`（思考强度照旧 xhigh），换了一次 key，换之前整份 `.env` 拷在同目录 `.env.bak-s0`。bot4 的群配置测完已撤掉，测试前的 config 备份在 `%LOCALAPPDATA%\hermes\backups\s0-20261129-1017\bot4\config.yaml`。
  - **2026-11-29 12:43 起，4 个机器人都用 `gpt-6.2-sol`，共用你 12:40 前后新开的那个 key**（决策第 133 条）。思考强度照旧 xhigh，SOUL、插件没动。
    - 只改了两处：每个机器人 `config.yaml` 第 85 行的 `model.default`（bot4 原来就是 gpt-6.2-sol），以及 `.env` 里 `LAOGOU_KIRO_API_KEY` 那一行。四个机器人的 `model.key_env` 都指向这个变量。
    - 改前的 config 在 `%LOCALAPPDATA%\hermes\backups\gpt-20261129-1240\<机器人>\config.yaml`，sha256 前 16 位：default `9b1f5ed5a5ada269`、bot2 `e28ccf44cc787afa`、bot3 `baa46b6f31cdb34d`、bot4 `d1d06ecdabd5930a`。改前的 `.env` 在各自目录的 `.env.bak-gpt-20261129-1240`，里面是旧 key，确定不用了可以自己删。
    - 用的脚本在 `hermes/switch-gpt/`：`backup_cfg.py`、`set_model.py`、`set_key.ps1`（你自己粘贴 key，输入不显示）、`peek_models.py`（只读，不打印密钥）。
    - 私聊版 SOUL 是在 Claude 上调的，换 GPT 以后私聊答疑没做回归测。
    - **只退模型**：把备份的 `config.yaml` 原样拷回，再重启、跑 `health.py`。拷工具、记 pid、跑健康检查照下面「回滚」第 1、2、4 步，第 1 步把 `restart.ps1`、`health.py` 拷到 `%TEMP%\hermes\`；重启用第 3 步的第二条命令（`restart.ps1`），不跑第一条 `deploy.py rollback`，它不管 config，还会退掉 SOUL 和插件。

      ```bash
      ssh win '$h="$env:LOCALAPPDATA\hermes"; foreach($p in "default","bot2","bot3"){ $d = if($p -eq "default"){$h}else{"$h\profiles\$p"}; Copy-Item "$h\backups\gpt-20261129-1240\$p\config.yaml" "$d\config.yaml" -Force }'
      ```

    - **退 key**：把 `.env.bak-gpt-20261129-1240` 拷回 `.env`。旧 key 要是已经在中转站作废了，退回去也用不了，这时只退模型、key 留新的。
- **2026-12-01 改配置，default、bot2 又退回 gpt-6.2-sol**：bot3、bot4 按决策第 158 条用 GPT 1 号（备用 Opus、GPT 兜底），19:37 起；default、bot2 19:37 换成 Opus，19:39 起答题报错，19:43 退回改前的 config（用 `LAOGOU_KIRO_API_KEY`，值是 GPT 1 号），没有备用。gateway 没重启（pid 23908）。
  - 18:01 你录的 key，stamp `key-20261201-180152`；18:10 四个机器人用新 key 各答了一次（当时还是 gpt-6.2-sol），没重启就生效。
  - 19:37 改 config，stamp `20261201`，备份在 `backups\fallback-20261201\`。改前 → 改后的 sha256 前 16 位：default `610e4ad442ed7ac9` → `14383b83e01ec565`、bot2 `88d51cfcecb3efeb` → `93c49bee5eba3a5b`、bot3 `03bb947df6cbc214` → `37961f21d1c2be05`、bot4 `d1d06ecdabd5930a` → `1ef13afa320882ff`。
  - 改后 `health.py` PASS（没重启，旧 pid 填的 0），`fallback check --live` 6 个备用都通（每个一次最小请求）。
  - **报错**：default、bot2 在原来的会话里（历史是 GPT 答的，里面带 GPT 的 `reasoning_content`）用 Opus 答，第一次是空回复（out=0），重试后中转站回 HTTP 200 加一段英文「The selected model cannot continue this conversation…」，Hermes 当成正常答案发给了用户，**没有切到备用**。SOUL 没变，11-25 用 Opus 答题是正常的。原因没查清：是 GPT 的 `reasoning_content`、图片，还是新 Opus key 的线路，要发真的 Opus 请求才分得开。bot3、bot4 的备用里也有 Opus，GPT 1 号坏了切过去可能同样报错；离线模拟没测到，因为是假服务器。
  - 读代码：模型、key、备用链每条消息重读；`api_max_retries` 建 agent 时才读，bot3、bot4 正在用的会话可能要等新会话或重启。
- **备用 key、bot5、离线提醒（会话 11 线二，2026-12-01）**：第 1、2 步做完了（见上一条）；第 3 步的 bot5 12-01 23:47 已发布、已连上，允许名单只有你，12-02 00:00 你私聊它，gpt-6.2-sol 答了；补丁 12-02 装好、已重启；离线提醒 12-02 你定不装。顺序照决策第 158 条，写在 `hermes/fallback_plan.py`。步骤：
  1. **录 key**（你自己运行，key 存在 `~/.config/laogou/` 的 `opus`、`gpt1`、`gpt2`，权限 600；`gpt2` 是 GPT 兜底）。先用每个 key 各试调一次中转站（很短的一句，防文件存反），再列出要改什么，输入 y 才写，终端里只显示长度：

     ```bash
     python3 hermes/switch-gpt/push_keys.py
     ```

     - 往 default、bot2、bot3、bot4 的 `.env` 加三个新变量（`LAOGOU_OPUS_API_KEY`、`LAOGOU_GPT1_API_KEY`、`LAOGOU_GPTBK_API_KEY`），19:37 起的配置就用它们；另外把这四个现在在用的 `LAOGOU_KIRO_API_KEY` 换成 GPT 1 号，旧 key 作废后照现在的配置（gpt-6.2-sol）也能接着答。bot5 还没有 `.env`，会跳过并打印，建好后再跑一次同一条命令。不动 `config.yaml`。
     - **不用重启**：Hermes 每条消息都重读 `.env`，连在内存里的 agent 也按 key 的指纹重建（`agent/secret_scope.py`、`gateway/run_agent_cache.py`）。2026-12-01 在台式机用 Hermes 自己的函数、临时目录和假 key 实测：改 `.env` 以后不重启，default 和 bot2 都读到新值。12-01 18:10 在线上也试过，四个机器人没重启就答了。改 `.env` 会让 gateway 在 30 秒内重扫那个机器人，日志里 11-21 13:32 以后每次重扫都写着 0 个新连接，没有重连。
     - 原 `.env` 留成同目录的 `.env.bak-key-<时间>`，命令会打印这一次的 stamp。半途断了：按机器人列出哪些写了，再跑一次会补上。要退回：`python3 hermes/switch-gpt/push_keys.py --restore key-<时间>`，退回的是旧 key（作废了就答不了）；`config.yaml` 已经用上新变量、或 `.env` 后来又改过的机器人它会拒绝，加 `--force` 才退。当前的留成 `.env.bak-key-<时间>-undone-<时刻>`。这些备份里有能用的 key，确认没问题后可以自己删。
     - 先只看三个文件对不对：加 `--check`；只加新变量、不动 `LAOGOU_KIRO_API_KEY`：加 `--new-only`；不试调：加 `--no-test`。
  2. **改配置**（12-01 19:37 已做）：工具照下面「回滚」第 1 步拷到 `%TEMP%\hermes\`，先 `set_fallback.py plan` 给你看要改的行，再 `apply --stamp <名字>`。每个机器人只改 `model.default`、`model.key_env`、`agent.api_max_retries`（2）、文件末尾一段 `fallback_providers`，bot4 另把 `display.suppress_warning_notifications` 改成 true。没录 key 的机器人它拒绝改。备份在 `backups\fallback-<名字>\`。
  3. **bot5**（12-01 22:15 `stage`；23:44 你录 AppID、AppSecret，23:45 录 key，stamp `key-20261201-234516`；23:47:42 你同意后 `publish`，4 秒后 gateway 自己接上，没重启（还是 pid 23908），日志里 `Now serving profile 'bot5'`，五个都连着，四份 config 没变。SOUL 和 bot2 一样，config 和 bot2 比只差 key 变量、重试 2 次、备用链、配对模式和空的允许名单，sha256 前 16 位 `104ec684670e4623`；插件还是旧版。录 key 那次 Opus 试调超时，两个 GPT 通。退回：`make_bot5.py remove --stamp <名字>`。23:55:58 用配对码核对过 openid（码的哈希一致，bot5 日志里只有这一个陌生号），跑了 `allow`，只改 `dm_policy` 和 `allow_from`，sha256 前 16 位变成 `d9c930167f1428c7`，备份 `backups\bot5-allow-20261201-235558`；gateway 重扫了 bot5，没重启。12-02 00:11 重启后 bot5 读的是允许名单，陌生人私聊它什么都收不到（读代码得的，没拿别的号试）。每个机器人有自己的日志目录 `profiles\<机器人>\logs`，bot5 的报错在那里，`health.py` 只看主日志。23:58 你跑 `-AllowUser`，备份 `.env.bak-allow-20261201-235857`；12-02 00:00:18 你私聊它，走的 gpt-6.2-sol，12.7 秒，没有报错；00:02 `fallback check --live` 两个备用都通（Opus 13.3 秒、GPT 1 号 4.2 秒，各一次最小请求），config 没变）：agent 跑 `make_bot5.py stage`；你运行 `set_bot_env.ps1`（AppID 明文、AppSecret 隐藏输入），再跑一次第 1 步的命令；agent 跑 `make_bot5.py publish`，gateway 30 秒内自己接上。先是配对模式，你私聊它一句，核对日志里的 openid 和配对码，agent 跑 `make_bot5.py allow <openid>`，你跑 `set_bot_env.ps1 -AllowUser <openid>`。之后 skill 仓库的 `sync_hermes.sh` 要把 bot5 加进私聊那一行（现在没改）。

     ```bash
     ssh -t win 'powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\hermes\switch-gpt\set_bot_env.ps1'
     ```

  4. **重启**（单独问你）后跑 `health.py`；每个备用用 Hermes 自带的 `hermes -p <机器人> fallback check --live` 各发一次最小请求，主力由你私聊一句确认；bot4 的切换提示再看一次聊天窗口。
  5. **离线提醒**（12-02 你定不装，以后考虑把机器人部署到服务器上，脚本留着，从没装过）：`python3 -I hermes/watch_offline.py --install`，每 10 分钟只读看一次，连续 2 次不对弹一次通知，恢复再弹一次；`--test` 弹一条试试，`--uninstall` 撤掉。脚本里 `BOTS` 已加上 bot5（12-02）。撤掉 bot5（`make_bot5.py remove`）时要把它从 `BOTS` 去掉、再 `--install` 一次，不然它一直算没连上，提醒一次以后别的机器人再掉线也不会弹。
  - **退回**：`set_fallback.py rollback --stamp <名字>`（退回后又用 `LAOGOU_KIRO_API_KEY`，第 1 步录过以后它是 GPT 1 号，能用），然后重启、跑 `health.py`；bot5 用 `make_bot5.py remove --stamp <名字>`，改名成 `profiles\.removed-bot5-<名字>`，gateway 不认；`.env` 用第 1 步的 `--restore`。
  - **测过的**（都在临时目录、假 key、本机假服务器，没联中转站）：
    - **中转站把拒绝写成正常文字**（12-01 的报错）：补丁在 `hermes/qq-forward-threads/relay_refusal.py`（插件 1.1 版），12-02 00:10 装到五个机器人（插件 1.1 版），00:11 重启生效（约 11 秒断线）。
      - 认法：整段回复就是那段固定文字（只有时间可以不同，两处要一样），而且中转站报了用量、输入加输出合计 0 个 token。两个机器人会话里存的 4 条真实拒绝都认得出来，5 条正常答案都不认。学生让模型照抄那段话不会触发（照抄要花 token）；没报用量的回复也不动。别的说法照旧当答案发出去。
      - 认出来后走 Hermes 自己的拒绝路线：换下一个备用，那一轮不存进会话。会话里 Opus 一直拒绝时，每条消息先问一次 Opus 再切。答案写到一半被拒，前半段留着，后半段由备用接着写；备用也都这样时，前半段丢掉，用户看到下一条的提示。
      - 全部拒绝时，用户看到 Hermes 的英文「safety filter」提示，**末尾带着那段英文原文**；bot4 进群前要在发送那一步拦，和「三跳全坏」那句英文一起。
      - 它对整个 gateway 进程生效（四个机器人都管）；改它、撤它都要重启。只在回复不逐字流式发出时管用（QQ 的 `streaming.enabled` 是 false）。
      - **测过的**（台式机，假 key、假服务器）：`test_fallback.py --refusal-only`（不装补丁时复现了报错；装上后各种拒绝都由下一跳答，正常答案不动）、`test_offline.py`、`check_compat.py`；故意改坏 13 处，测试每处都报错。`deploy.py rollback` 原来退回旧插件以后不重新启用，一起修了（用假目录测过）。
      - **审查**：两轴审查和安全审查共三遍，意见都改了（匹配收成固定文字、用量改成必须报了且为 0、测试补成改坏就会失败）；第三遍之后只按意见修、重跑了全部测试，没再审。安全审查认为装到私聊机器人没有要拦的；群里要先把拒绝提示换成固定中文、在发送那一步过滤。
      - 装的经过：12-02 00:10 先备份五份 config、SOUL、旧插件到 `backups\relay-20261202\`，再 `deploy.py deploy --stamp relay-20261202 --plugin`（自己又备份到 `backups\qa-relay-20261202\`，`plugins enable` 打印 already enabled），五份 config、SOUL 的 sha256 都没变；00:11 重启，`health.py` PASS（新 pid 12556，`relay_refusal_active` 为 true），五个机器人自己的日志里没有报错；00:22 你私聊 default、bot2、bot5，都由 gpt-6.2-sol 答了（7–18 秒，没有报错）。装插件会清掉 default 插件目录里的 `health.py`、`deploy.py`、`restart.ps1`、`check_compat.py`，已拷回。
      - **退回**：`deploy.py rollback --stamp relay-20261202`（退插件、SOUL，重新启用），再重启、跑 `health.py`；config 没动过，不用退，万一被改了从 `backups\relay-20261202\` 拷回。
      - 真 Opus 拒绝没法主动造，装上以后要等它真发生，才能在日志里看到 `qa-relay-refusal`。
      - 没做：Hermes 会把历史里 GPT 的 `reasoning_content` 原样发给中转站上的 Opus（12-01 用 Hermes 自己的转换函数离线量到的，字段在请求里）。它是不是被拒的原因，要发真的 Opus 请求才知道。
    - `test_fallback.py`：每个机器人从第一跳到最后一跳逐个弄坏，走的顺序和用的 key 都对；500、401、402、429、断流、直接断开都接得上；图和 xhigh 每一跳都带着；`suppress_warning_notifications` 打开后切换提示和「自动重试」提示都过不了 gateway 那道判断，关着时过得了。
    - `api_max_retries` 实测（主力坏掉、备用答上来）：500 时主力收到 2、3、4 次请求（设 1、2、3），用 0.1、3.1、7.5 秒；断流时 3、6、9 次，3.1、8.3、16.1 秒。设 2 比现在的 3 快约一倍。
    - 三跳全坏时 Hermes 会自己等 15、30、60、60、60 秒再试最多 5 轮（`agent.auto_recovery_cycles` 默认 5，没改），最后给聊天发一句英文的报错，bot4 接群前要在插件里接住。
    - `test_set_fallback.py`、`switch-gpt/test_set_key.ps1`（台式机上跑）、`switch-gpt/test_push_keys.py --desktop`（Mac 上跑，走真的 ssh）：改配置、回滚、建 bot5、录 key、退回、离线判断。`set_fallback.py plan` 在真配置上只读跑过，认得出（真配置混着 CRLF 和 LF）。
- **插件的作用**：每条转发进来的聊天记录各开一个会话，几条转发可以同时答。你直接打的纯文字，接到最近那条转发的会话里。引用机器人某条答复再打字的，按被引用的文字找到它属于哪个会话。
- **插件放在哪**：插件、`deploy.py`、`restart.ps1`、`health.py`、`check_compat.py` 在台式机的 `%LOCALAPPDATA%\hermes\plugins\qq-forward-threads\` 下各有一份。
- **`hermes update` 之后**：先跑一遍 `check_compat.py`，退出码是 1 就先别重启，或者先停用插件，修好再说。

**回滚**（插件和 SOUL 一起退回 11-25 部署前的状态），在 Mac 上执行。回滚会删掉台式机上的插件目录，所以要从 Mac 把工具拷到 `%TEMP%\hermes\` 再跑。

1. 把工具拷过去：

   ```bash
   cd "/Users/shaohongji/Documents/Project/答疑系统" && scp -q -r hermes 'win:AppData/Local/Temp/'
   ```

2. 记下当前 gateway 的 pid 和台式机的当前时间，第 4 步要用：

   ```bash
   ssh win '"OLD_PID=" + (Get-Content "$env:LOCALAPPDATA\hermes\gateway_state.json" | ConvertFrom-Json).pid; "NOW=" + (Get-Date -Format "yyyy-MM-dd HH:mm:ss")'
   ```

3. 执行回滚，然后重启：

   ```bash
   ssh win '$py="$env:LOCALAPPDATA\hermes\tools\python-3.14.9+20261021-win32-x64\python.exe"; $env:PYTHONIOENCODING="utf-8"; & $py "$env:TEMP\hermes\deploy.py" rollback --stamp 20261125'
   ```

   ```bash
   ssh win 'powershell -NoProfile -ExecutionPolicy Bypass -File "$env:TEMP\hermes\restart.ps1"'
   ```

4. 等一两分钟，跑健康检查。把 `<OLD_PID>` 和 `<NOW>` 换成第 2 步打印的值。时间参数让它只看重启之后的日志，不加的话，日志里以前的 traceback 也会被算进去：

   ```bash
   ssh win '$py="$env:LOCALAPPDATA\hermes\tools\python-3.14.9+20261021-win32-x64\python.exe"; $env:PYTHONIOENCODING="utf-8"; & $py "$env:TEMP\hermes\health.py" <OLD_PID> "<NOW>"'
   ```

   回滚之后插件不在了，所以 `plugin_loaded` 是 false、`PASS` 也是 false，这是正常的。只要看前面几项都对：`pid_changed`、`gateway_state` 是 running、`all_connected` 是 true、`tracebacks` 为空。

**只退回 Mac 这边**：

- 提示词：在 `skill 中心仓库/skills` 里 revert 对应提交：
  - `5560dd3b`：函数带自变量、复制段不留「自己验」；
  - `07964e36`：加 `sync_hermes.sh`；
  - `ceabc23b`：合并提示词。也可以把 `data/backup/2026-11-25/SKILL.md` 拷回 skill 目录。
- 答疑文件夹配置：用 `data/backup/2026-11-25/答疑-settings.local.json` 覆盖 `日常对话/答疑/.claude/settings.local.json`，再删掉 `日常对话/答疑/CLAUDE.md`。
- Claude 会话保留期（第一阶段加的 `cleanupPeriodDays: 60`）：原设置在 `data/backup/2026-11-25/claude-settings/`。
- 恢复全局 skill 部署：把 `data/backup/2026-11-25/global-skill-links/` 下的链接挪回原位。现在 skill 由 skills-manager 管，改部署优先用 `skills-manager-direct`。

## 和交接文档不一样的地方

- **skill 没有单独 `git init`**：skill 目录本来就在 `skill 中心仓库/skills` 这个 git 仓库里，那是 skills-manager 的自动备份仓库。在里面再嵌一个仓库会弄坏自动备份，所以提交都做在这个外层仓库里。
- **Hermes 4 个机器人都部署了**：你在交接时说 Hermes 可以直接改，所以没有按保守做法只装 bot4，也就不存在「从 bot4 推广到其余三个」这一步。
- **Mac 端回归测试用的是真实环境**：在 `日常对话/答疑/` 里用无头模式 `claude -p` 跑，加载的是答疑 output style 和那里的 skill 开关。已确认 explain-simply 是关着的。
- **回归测试的遗留问题**：
  - 合并那一轮，评审结论是新版不比旧版差：Mac 9 格新版好、3 格持平；Hermes 6 格新版好、5 格持平、1 格旧版好。四套回答的最终答案都验算过，全对。
  - 评审提的 8 条修改都已并入。之后用最终版又机检了一遍，复制段的标点、字数、开场白都没问题，只有 Mac q1 的讲解是 910 到 931 字，略超 800 字的上限。
  - `5560dd3b` 那一轮机检：复制段里还有 4 处没带自变量（q2 的 X、q6 的 (jω)²X = G），判断为可以接受，照样同步了。
- **旋转重试的漏洞已修**：决策第 13 条要求字数偏少的 jpg 转 90° 和 270° 重试。`mineru_all.py` 原来按原始 markdown 长度判断，可只认出图形的结果光图片链接就有 80 字左右，结果有 76 张漏掉了重试。现在改成只数识别出的文字，这 76 张已用 `mineru_rotate_retry.py` 补做。
  - 复核员看到的是补做之前的摘要，所以这 26 张的「识别差」判断可能略有偏差。
- **图片的「无文字」状态**：是这次新加的。MinerU 把整张图当成图形、没认出文字时，以前显示成「已解析」加空摘要，字数也算错了，现在单列为「无文字」。

## 待办（只有你能做）

1. **挑候选**：`复盘/2026-11-候选清单.md` 里 15 条，挑出要改的，再让 agent 改 `src/qa.md`、跑回归、同步。
2. ~~**补导出**~~：群聊 10-31 和 11 月（到 11-30 22:28）2026-11-30 已补，第 10 周已复核；私聊不补（决策第 141 条）。还剩：
   - 第 06、07、08 周补回的 42 个线程没复核，不影响小呆的题数。要复核就按「补导出落在已复核的周里」做；
   - 11-25 以后的 Claude、Hermes 记录没拷，这几天的来源标签不准；
   - 10 月的群聊导出可能不全：10-30 那天导了两次，第二次多了 49 条，之后没再导过。要确认就导一份 10 月的 JSON，核对 `seq`。
3. **看显示名**（决策第 16 条）：给 Hermes 发一条包含你自己消息的转发，看发送者显示成「小呆学长」还是「许昊龙」。如果两个都不是，告诉 agent 改 `src/qa.md` 里认人那一段。
4. **在 QQ 上实测插件**：
   - 一口气转发 3 条，看是不是同时答、各答各的；
   - 打一条纯文字追问，看接到的是不是最近那条转发；
   - 引用机器人的某条答复再追问，看接对了没有。

   目前只做过离线测试，10 项全过，还没在真实 QQ 上试过。
5. **看回归测试对照**：`回归测试/对照-mac-2611.md`、`对照-hermes-2611.md`。不满意就按上面的步骤回滚。
6. **MinerU 云端额度**：最后那 17 张，云端返回了 HTTP 403。下次大批量解析之前，先确认两个 token 还有额度。
7. **看群聊画图实测的图集**：`python3 -I 群聊/画图实测/serve.py`，在内置浏览器里开 `http://127.0.0.1:8771/群聊/画图实测/图集.html`（有学生照片，只在本机看）。说哪类图不行（标注挤得最多的是零极点、冲激谱、频谱、框图），agent 改 `群聊/render/写法说明.md` 再测一轮。
8. **在台式机上建低权限账号 texjail**（要管理员权限；试点不带 TeX，先不用做，第 154 条；要上 TeX 的图之前再做）：群聊卡片的 TeX 编译和截图要在读不到 `C:\Users\Administrator` 的账号下跑，因为 TeX Live 2026 的 `openin_any` 已经不起作用（决策第 55 条）。步骤在 `群聊/render/windows/低权限账号.md`：
   - 先在 Mac 上执行：

     ```bash
     ssh win 'Remove-Item -Recurse -Force $env:TEMP\qqrender -ErrorAction SilentlyContinue'
     ```

     ```bash
     cd "/Users/shaohongji/Documents/Project/答疑系统/群聊" && scp -q -r render 'win:AppData/Local/Temp/qqrender'
     ```

   - 再在台式机「以管理员身份运行」的 PowerShell 里执行：

     ```powershell
     powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\qqrender\windows\setup_texjail.ps1 -Source $env:TEMP\qqrender
     ```

   - 最后应当打印「== 全过」，其中 hermes 目录「列目录被拒，打开 .env 被拒」，隔离自测对照组读到 0 条。脚本还没实跑过，哪一步报错就把输出给 agent 看。撤掉用同一个脚本加 `-Uninstall`。
9. **看卡片补修的对照页**（可选，会话 5）：在自己的浏览器里打开 `群聊/render/补修/对照.html`（直接开文件；内容是训练集的答疑卡片，只在本机看）。改的是公式被裁、标点折行、行内分式三处渲染，和写法说明四处；不满意哪处告诉 agent。
   - 现在 skill 仓库的群聊版提示词（`70cb05fb`）和测试集用的 `3931c6dc` 只差「卡片和配图的写法」这一段，测试集的打分照常有效。
   - 会话 6 之后卡片版式整个换了（第 64 条），这一页只剩对照价值，可以不看。
10. ~~**看会话 6 的改版图集**~~：已看完，定下第五轮（第 70–83 条），换成第 13 条看会话 7 的图集。下面留作记录：
    - 执行 `python3 -I 群聊/回放/serve_gallery.py`，在内置浏览器里开 `http://127.0.0.1:8771/`（有学生照片，只在本机看）。
    - 你批注过的 10 道排在最前：左边学生原话和题图，中间是你当时选中的那份，右边是改后的文字和卡片、用时、机检。
    - 满意就告诉 agent 往下走：做单模型打分页、旧测试集并进训练集、从大群候选池抽新的 30 道测试集（新种子），Sonnet 跑完给你打分。不满意的题直接说，agent 再改一轮。
    - 第一轮结果在 `群聊/回放/结果-2026-11-27.md`（选中的回复能直接发 66%，没过）。
11. ~~**看会话 7 第一步的样张**~~：已看，定下第 84–87 条（不写「通信考研波哥」、小标题红色、学生分问照学生的问法编号、台式机装 pymupdf），`群聊/样张/会话7/` 下 4 张已按这一版重出（只在本机看）。下面留作记录：
    - `sim-02.png`、`test-25.png`：s6b 原回复换新样式（黑字，红竖条、标签和小标题，白底图框，test-25 的图纵轴自动放长了）；
    - `sim-02-学生分问.png`：按第二步规矩手写的 sim-02（`\boxed` 框结果、「1. H(z)：」「2. h(n)：」小标题），是选定的写法；`sim-02-新规矩.png`：题号 (1)、(3) 的写法，没采用，留作对照。
    - 重渲染 s6b 的统计在 `群聊/render/会话7/README.md`。
12. ~~**台式机要不要装 pymupdf**~~：已装（第 87 条），台式机上图也会自动修。原来的说明：图的两类排版问题自动修（第 73 条）要先跑检查，检查要 pymupdf；台式机 `C:\Python314` 没装，所以上线后台式机上不会自动修，只有 Mac 上会。要的话告诉 agent，同意后在 `C:\Python314` 装（会话 4 部署前做，texjail 账号用的也是这个 python）。
13. ~~**看会话 7 的图集，决定要不要往下走**~~：已看，和主会话三轮追问定下第六轮（第 88–99 条），换成第 14 条。下面留作记录：
    - 图集已在内置浏览器里开着（`http://127.0.0.1:8773/`）。关掉以后执行 `python3 -I 群聊/回放/serve_gallery.py 8773` 再开这个地址（有学生照片，只在本机看；8771 上还开着会话 6 的旧服务）。
    - 每题左边学生原话和题图，中间是 s6b（会话 6 图集那一份），右边是 s7 的文字和卡片、用时、机检；你批注过的题排在最前。
    - 和 s6b 的对照在 `群聊/回放/回放-s7-对照.md`：每问一个框、第 1 条写法表、卡片里 0^±、学生分问的小标题都对上了；图从 9 张降到 4 张，test-25 照旧画了 f(t)。
    - 还没做到、要你定的：
      - 该画的图少画了：test-08 没画等效电路（第一轮你夸过那张），train-17 学生问「可以这样画吗」没画，test-26 学生问怎么画幅频相频只画了零极点图。原因多半是提示词里「一两步代数就说清的用式子讲就够」那条加用时依据压过了「通常值得画的」。建议下一轮把典型情况写成「属于这些就画」，用时依据只在拿不准时用；这次没改、没重跑（剩的预算不够干净地再跑一轮）。
      - test-21、test-28 超 4 分钟（266、274 秒），都是分成两组的理解类；train-14、train-18 这次新分成了两组，train-18 更像一问。
    - 满意就告诉 agent 往下走：做单模型打分页、旧测试集并进训练集、抽新的 30 道测试集，Sonnet 跑完给你打分。不满意的题直接说。
14. ~~**看会话 8 的图集，决定要不要往下走**~~：已看，和主会话两轮追问定下第六轮补（第 100–105 条），会话 8 接着做第二轮，做完换成第 15 条。下面留作记录：
    - 会话 8 按第六轮改提示词（第 1 条加概念、并列结果各框一个、短式子进引导语、三类图属于就画；skill `6d713b6a`、`3017b6db`），只重跑 21 道加补的 test-05（`train-s8`、`test-s8`），每题左边 s7、右边 s8。结果和「代用户定的」在 `群聊/回放/README.md`「会话 8」。
    - 做到的：test-08、train-17、test-26 都画了图（train-17 只画了改对的常数 1 那一块），原来那三道照旧画了同模板的图；test-06 并列结果各框一个；22 轮格式全对，只发文字的 4 道没被带着出卡片。
    - 没验到的：「可以这样画吗」这类单点问法也出卡片画图，22 道里没有原来只发文字的这种题（test-10 是，没重跑）；纯计算题第 1 条照旧写短，18 轮没有一道这样写。
    - 图集已在内置浏览器里开着（`http://127.0.0.1:8774/`）。关掉以后执行 `python3 -I 群聊/回放/serve_gallery.py 8774` 再开这个地址（有学生照片，只在本机看；8773 上还开着会话 7 的旧服务）。
    - 22 道按「看什么」分组排（第 98 条那张表，加补的 test-05），每题标题旁写着这题看什么。逐题的数在 `群聊/回放/回放-s8-对照.md`「逐题」。
    - 要你看的、agent 定不了的：
      - 第 1 条的概念行：多数在讲这题用到的性质（test-06、train-08、test-11、test-08、test-26），也有几道写成了接着往下算（train-07、test-18、test-25），这算不算你要的「概念」。
      - train-14（A 点、D 点怎么看的）：第 93 条定为两问，s8 两次都写成一问、A 点和 D 点当并列结果各框一个。「问几个对象各怎么来的」算分问还是并列结果，提示词里分不开；第 93 条说不为分组改提示词，所以没改，要你定。
      - 用时：带图的卡片多了，整段中位 77.4 → 86.5 秒；超 4 分钟 2 轮（test-21 281 秒，test-26 271 秒），没有超 5 分钟的，但 test-26 试跑时 306 秒。test-26 按第 92 条举例画两张图，两次都在 270 秒以上。
    - 满意就告诉 agent 往下走：单模型打分页、旧测试集并进训练集、抽新的 30 道测试集，Sonnet 跑完给你打分。
15. ~~**看会话 8 第二轮的图集，决定要不要往下走**~~：已看，定下第六轮再补（第 106–109 条），交给会话 9。下面留作记录：
    - 按第六轮补改了提示词（概念行不写计算、第 1 条按意思分段空行、式子单独一行、按判断的几类拿不准就画；skill `28a6d12f`），train-14 标签改回一问，s8 那 22 道全部重跑成 `train-s9`、`test-s9`，每题左边 s8、右边 s9。结果和「代用户定的」在 `群聊/回放/README.md`「会话 8 第二轮」，逐题的数在 `群聊/回放/回放-s9-对照.md`。
    - 图集已在内置浏览器里开着（`http://127.0.0.1:8775/`）。关掉以后执行 `python3 -I 群聊/回放/serve_gallery.py 8775` 再开这个地址（有学生照片，只在本机看）。
    - 做到的：18 张卡片的第 1 条都分了段，没有一段超过 3 行；图 7 → 10 张（新画 test-01 频谱、test-06 两张框图，都核过）；只发文字的 4 道照旧只发文字；22 轮格式全对。
    - 要你看的：
      - 排版在 QQ 里的样子：空行在 QQ 里能不能显示还没验过（第六轮补推断），图集里是按原样显示的。
      - 概念行：test-18、train-07、test-25 还在写计算，这次提示词加了反例也没改过来。
      - 用时：整段中位 86.5 → 105.7 秒（不带图的卡片也慢了约 20 秒）；test-28 303.9 秒超 5 分钟（没超 6 分钟），test-06 多画两张框图后 157.5 秒。
    - 满意就告诉 agent 往下走：单模型打分页、旧测试集并进训练集、抽新的 30 道测试集，Sonnet 跑完给你打分。
16. ~~**给新测试集 30 道打分**~~：已打完，**过线**（能直接发 26/30，要小改 4，答错 0），汇总在 `群聊/回放/结果-新测试集-2026-11-27.md`，换成第 17 条挑批注的候选。下面留作记录（会话 9，决策第 109 条；过线标准照第 66 条：答错不超过 1 道，能直接发至少 21 道）：
    - 打分页已在内置浏览器里开着（`http://127.0.0.1:8776/`）。关掉以后执行 `python3 -I 群聊/回放/serve.py 8776 --single` 再开这个地址（有学生照片和昵称，只在本机看）。
    - 每道一份回复（Sonnet 5.5、xhigh），点「能直接发 / 要小改 / 答错了」，看错图的勾上，批注可不填。每点一下就存进 `群聊/回放/打分-新测试集.json`，可以分几次打。页面上没放用时和 token，免得影响打分。
    - 新测试集是新抽的 30 道（test-31～test-60，和训练集不重叠）；旧测试集 30 道已并进训练集。
    - 框的 7 道先按第 107 条重跑过，都写全了（`群聊/回放/README.md`「会话 9」有逐题对照）：train-07 整个分段 f(n) 框住；train-14 写成「A 点：F_A(w)=…」「D 点：F_D(w)=…」；train-23、test-01、test-12 推导链算完另起一行框「量 = 结果」；test-03 第 2 问整个分段式框住；test-28 两个初值加了标签。
    - 打的时候可以顺便看的：新 30 道里 5 道并列结果的框没写标签（test-33、37、48、51、57）；test-48 整段 340.6 秒、test-28（重跑）331.3 秒，超 5 分钟、没超 6 分钟，新测试集上超 5 分钟的 1/30。
    - 打完告诉 agent：给 `summarize.py` 加单模型口径、汇总，过线进会话 4。
17. ~~**挑新测试集批注的候选**~~：已挑，4 条都采纳，第 3 条按你的说法改（二次因式也用留数法），定下第七轮（第 110–115 条），会话 9 接着改。下面留作记录：`群聊/回放/候选-新测试集-2026-11-27.md`，4 条「要小改」的批注整理成 4 条，都推荐采纳，提示词还没改、没重跑：
    - 第 1 条（test-31）：学生自己给了原因来求证时，第一句连原因一起答，照他的说法。
    - 第 2 条（test-36）：提到性质写全名。要你定叫法：批注写的是「拉氏变换的积分性质」，这题用的其实是 s 域积分性质（单说积分性质多指时域积分），建议写「拉氏变换的 s 域积分性质」。
    - 第 3 条（test-37）：部分分式定系数的模板（留数法、二次因式代 x² = −1、两边乘 x 取 x→∞、代特殊值）。你说的那条极限性质验算过是对的，前提是左边是真分式。
    - 第 4 条（test-39）：画搬移、抽样后的频谱时，通带里的谱线全画出来；「画宽一点」建议不单写。
    - 挑完告诉 agent 改群聊段、只重跑这 4 道加训练集同类题。采纳以后这 4 道不再算检验，这次的验收结果照样有效。
    - 过线了，计划里下一步是会话 4 接群部署（要你在场）。先改候选还是先部署，你定。
18. ~~**看会话 9 第二轮的小图集，决定要不要开会话 0**~~：已看，定下第七轮补（第 116–119 条）：会话 9 做三处小修（不再出图集），同时开会话 0。下面留作记录：
    - 小图集已在内置浏览器里开着（`http://127.0.0.1:8777/`）。关掉以后执行 `python3 -I 群聊/回放/serve_gallery.py 8777` 再开这个地址（有学生照片，只在本机看）。
    - 按第七轮（第 110–113 条）改了群聊版提示词（skill `a201a1ce`），重跑你批注的 4 道和训练集同类 7 道。每道左边改前、右边改后，标题旁写着看什么。逐题的对照在 `群聊/回放/README.md`「会话 9 第二轮」。
    - 改到的：test-31 第一句「对的，全响应 y(t) 带 u(t)，读不出 0⁻ 的值」；test-37 完全照你的解法（留数法、代 x² = −1、x→∞、x = 0）；test-39 画了前后两张，9 根谱线都在；test-36 第 1 条写「拉氏变换的 s 域积分性质」。
    - 要你看的：
      - test-36、train-03 的卡片引导语只写「s 域积分性质」「时域微分性质」，没带「拉氏变换的」「傅里叶变换的」，第 1 条里写全了。这样行不行。
      - test-39 的图：谱线高度都画成 1（没按 (3/4)^|k|），下面那张负半轴的刻度挤在一起，没标 ±0.95π；整段 246.6 秒。
      - train-32（学生说「我感觉分子少了个 z」）第一句没回应这句，s9 回应了；问法不是「是不是因为」，第 110 条多半没触发。
    - 满意就告诉 agent 开会话 0（通路验证，要你准备自己当群主的小测试群和一个小号；重启 gateway 前会先问你）。不满意的题直接说。

19. ~~**准备会话 0 的测试群**~~：已准备、已测完（2026-11-29 会话 0 第二轮），8 项都有结论，bot4 在群里能收能发，记录在 `群聊/通路验证.md`。bot4 的群配置已撤掉，12:05 实测：小号在测试群 @ 它不回，你私聊它照常回（gpt-6.2-sol 加新 key）。剩下你要做的：
    - 「答疑测试群」留着，会话 4 部署前还要用；bot4 先别拉进别的群。
    - ~~bot4 换了模型要不要重跑验收~~：已定，在 GPT 上重跑（第 132 条，会话 10），打分见第 20 条。
    - 换 key 前整份 bot4 `.env` 拷在台式机 `%LOCALAPPDATA%\hermes\profiles\bot4\.env.bak-s0`（有旧 key 和 bot4 的其他密钥），确定不用了可以自己删掉。在聊天里贴过的那个 key 已经不用了（12:40 前后你重开了一个，4 个机器人都换上了），要是还没在中转站作废，可以去作废。
20. **会话 4 部署前要你定、要你做的**（2026-11-29 换 GPT 之后）：
    - ~~**给 GPT 跑的新测试集打分**~~：已打完，**过线**（能直接发 25/30，要小改 5，答错 0），汇总在 `群聊/回放/结果-新测试集-gpt-2026-11-29.md`，换成第 21 条挑候选。下面留作记录：
      - 打分页已在内置浏览器里开着（`http://127.0.0.1:8778/`，页面标题「新测试集打分（第二次）」）。关掉以后执行 `python3 -I 群聊/回放/serve.py 8778 --single --tag gpt` 再开这个地址（有学生照片和昵称，只在本机看）。
      - 和第 16 条那次一样：每道点「能直接发 / 要小改 / 答错了」，看错图的勾上，批注可不填。分数存进 `群聊/回放/打分-新测试集-gpt.json`，Sonnet 那份不动；页面上不放模型名、用时和 token。
      - 标准照第 66 条：答错不超过 1 道，能直接发至少 21 道。打完告诉 agent 汇总，过线才进会话 4。
      - 打的时候可以顺便看的：GPT 画图少得多（30 道里 2 张图，Sonnet 9 张；test-39 没画，test-54、55、56 只发了文字）；test-41、test-57 的第 1 条文字里有 LaTeX，在 QQ 里会露出反斜杠；第 1 条普遍比 Sonnet 短；test-48 这次说「三个代值没错」，和 Sonnet 一致。test-31、36、37、39 是按批注调过的题。
    - **key 和额度**：第 55 条要给 bot4 单独开 key、设额度上限；现在 4 个机器人共用一个 key（第 133 条），额度也是共用的。要不要给 bot4 单独开，部署前定。
    - 私聊的 3 个机器人换 GPT 后没做回归测，私聊答得不对劲就告诉 agent，回滚方法见上面「Hermes 现状和回滚」。
21. ~~**挑 GPT 版批注的候选**~~：已挑，4 条都照推荐（决策第 136–140 条），会话 10 第二轮做完，换成第 22 条。下面留作记录（决策第 135 条）：`群聊/回放/候选-GPT-2026-11-29.md` 一共 4 条，提示词还没改、没重跑。
    - 第 1 条：画图积极性。Sonnet 画了的 9 道里 GPT 只画了 2 道，你批注要图的 test-38、39、48 都在漏的里面。会话 10 推荐 A：把「拿不准就画」换成按看得见的信号列出的 6 种「就画」，只改群聊段。
    - 第 2 条：不写 mod（test-39、41）。
    - 第 3 条：部分分式照模板写四步（test-37）。
    - 第 4 条：第 1 条不写 LaTeX（test-41、57）。改法是渲染器兜底，再在群聊段加一句。
    - 挑完告诉 agent，它开会话 11 改群聊段，在 GPT 上重跑漏图的题和批注的题，约 1.8 美元。会话 4 排在这一轮之后还是先部署，你定。
22. ~~**看会话 10 第二轮的小图集，决定要不要往下走**~~：不用看了，方向改成第十一轮（第 152–162 条），换成第 23、24 条。下面留作记录（决策第 136–140 条）：
    - 小图集已在内置浏览器里开着（`http://127.0.0.1:8779/`）。关掉以后执行 `python3 -I 群聊/回放/serve_gallery.py 8779` 再开这个地址（有学生照片和昵称，只在本机看）。
    - 按第 136–139 条改了群聊版提示词（skill `990ae36e`，私聊两份不变）和渲染器的 LaTeX 兜底，在 GPT 上重跑 34 轮。每道左边改前（新测试集的题是你打了分的 GPT 那份，训练集的题是 Sonnet 最近一轮）、右边改后，标题旁写着看什么。结果和「代用户定的」在 `群聊/回放/README.md`「会话 10 第二轮」。
    - 改到的：漏图的 7 道两遍合计画了 11/14（改前 0/7），第二遍 7 道全画了；不该多画的 12 道一张没多画；mod、第 1 条 LaTeX 都是 0 次；训练集 4 道都照画。
    - 要你看的：
      - GPT 画不画还是不稳：test-38、39、42 第一遍没画、第二遍画了。原来画了零极点图的 test-33 这次没画。
      - test-48 两遍都超 5 分钟（447.1、320.6 秒），第一遍超 6 分钟，卡片会作废只发文字。
      - 图里挤不挤：17 张图的检查报了 95 处，test-44 两遍都是 19 处。
      - test-37 部分分式还是先写了通分后的整式，第 138 条只改到一半。
      - test-01（训练集）画的是 y(t) = 4/5 一条直线，没多少信息量。
    - 满意就告诉 agent 往下走（主会话再跟你确认先后，开会话 4）；不满意的题直接说。
23. **线二剩下的**（决策第 158–160 条；录 key、改配置、bot5、补丁都做完了，经过在「Hermes 现状和回滚」的「备用 key、bot5、离线提醒」）：
    - **Opus 在 Hermes 里为什么报错还没查清**：12-01 你判断是上游不稳，测试请求没发，default、bot2 先留在 gpt-6.2-sol。等 Claude 稳了再定 default、bot2 换不换回 Opus、bot3、bot4 的备用要不要保留 Opus；换之前先用全新的会话试一次。
    - ~~在 Mac 上装离线提醒~~：12-02 你定不装。
    - bot3、bot4 有空各私聊一句：12-02 00:11 重启后只试了 default、bot2、bot5（00:22，都是 gpt-6.2-sol 答的，没有报错）。
    - 各 key 设额度上限，兜底的另设额度提醒。
    - bot5 上线后要不要把它加进 `sync_hermes.sh`（以后推 SOUL 带上它）。
24. ~~**选三版卡片**~~：12-02 选完，另请 12 个 Sonnet 盲评，以 Sonnet 为主（决策第 163 条）：甲 > 乙 > 丙，甲不换，逐题对照在 `群聊/回放/会话11/Sonnet评审.md`。往下按方案 A 做（决策第 164 条），12-02 跑完：新版对甲 Sonnet 盲评 8:4，但 test-48 那一遍误判学生，答错 1，照你定的线（第 165 条）还不换，结果在 `群聊/回放/会话11/方案A/`。12-02 按你说的把「对学生的步骤」那条改严、重跑（决策第 166 条）：新版对甲 Sonnet 盲评 7:5，agent 核对答错 0，过线；结果在 `群聊/回放/会话11/方案A2/`。12-02 你定验收以 Sonnet 打分为主（决策第 167 条）；当天跑完 30 道新题验收，**没过线**：agent 核对答错 2 道（test-61、test-62），Sonnet 打能直接发 10 道（要 21 道），不进测试群，台式机没动。结果在 `群聊/回放/会话11/验收/`（`核对.md` 先看「答错」「存疑」两节）。你定先给现版在这 30 道上跑对照（决策第 168 条），12-02 跑完：**现版（甲）同样没过线**，agent 核对答错 3 道（test-61、62 两版错得一样，另多错 test-88），Sonnet 打能直接发 14 道（瘦身版 10）。两版都离 21 道很远，没过线主要是 Sonnet 打得比你严，不是瘦身版一家的问题；瘦身版比现版少 4 道，差在讲解偏简。**下一步要你定**，选项在 `群聊/回放/会话11/验收/现版对照/对照.md` 文末（A 先让 Sonnet 给你打过 25/30 的 `newtest-gpt` 打一遍，校准口径；B 验收线改成和现版比；C 你亲自给这 30 道两版打分；D 先改瘦身版的讲解再重跑）。你选了 A（决策第 169 条），12-02 跑完：**你 11-29 打过能直接发 25/30 的 `newtest-gpt` 那批回复，Sonnet 只打 12**，同档 14/30，Sonnet 严在把「漏了基础公式、跳了一步但结论对」降成改改能发。所以能直接发这条线按 Sonnet 口径定高了，换版验收的甲 14、乙 10 和这批的 12 差不多。答错那条线是 agent 核的，和 Sonnet 无关：你定了「否了学生对的理由、数值都对」不算答错（决策第 170 条），test-62、test-31 都不算，乙答错 1 道、过了这条，甲答错 2 道（61、88）。现在乙只差能直接发（Sonnet 10，要 21）。你定改打分提示词（决策第 171 条），12-02 写了 v2 重打：你打过 25 道能直接发的那批，v2 给 20（v1 给 12）；accept 上**乙能直接发 20、甲 19，还是没到 21**，乙只差 1 道。**下一步要你定**，选项在 `群聊/回放/会话11/验收/口径校准/v2对照.md` 文末（线按 v2 口径换算成 17 道，乙就过线；你亲自给乙这 30 份打分；每道多打两遍取多数；先改瘦身版）。另外 test-63（存疑）、test-82（Sonnet 判不能发、agent 没算答错）两处要你确认。你要加 Gemini 跑一遍（决策第 172 条），12-03 充值后跑完：**瘦身版 + Gemini 30 道 v2 打能直接发 27、答错 0，过线**（GPT 瘦身版 20、答错 1）；test-82 按 GPT 的口径算也有 26。结果在 `群聊/回放/会话11/验收/Gemini/结果.md`。你定换成「瘦身版 + Gemini」、先出部署方案（决策第 173 条）：方案在 `docs/部署方案-测试群.md`。群聊插件还没写、渲染器没上过台式机，所以先过两道关（Hermes 发的请求和回放比、追问和切备用各试一次真请求，约 1 美元，机器人不动），再在 Mac 上做插件和脚本，最后台式机一步一问。12-03 你说先做两道关，另开会话 12 做，交接在 `docs/会话12交接-两道关.md`；中转站后台的实际扣费和回放的估算对得上，单题约 0.13 美元。12-03 会话 12 跑完两道关（决策第 174 条，结果在 `群聊/回放/会话12/两道关.md`）：**第二关通**，历史里带着 Gemini 的思考文字，追问、切到 GPT 1 号都正常作答，没被拒；Hermes 遇 403 会切备用。**第一关差一段**：Hermes 每次请求都接上一段「会话上下文」，回放和验收都没带。带上它的 test-78 第一轮 3 次都没答成，2 次卡死、1 次回了请求里没有的工具调用；不带的 1 次正常作答。样本太少，分不清是那段的问题还是中转站不稳。**下一步要你定**：要不要照 Hermes 的请求重跑几道验收题，10 道约 1.3 美元。这次估花了 0.3～0.8 美元，实际扣了多少可以在中转站后台看。另外，方案建议的「Gemini → GPT 1 号 → GPT 兜底」实际只有两跳：Hermes 会丢掉挨着的第二个 GPT。方案末尾「要你定的」6 项做到那一步再问。上个会话另跑的 Opus 成了 12/30，要不要接着跑你定。打分页点不点自便：执行 `python3 -I 群聊/回放/serve.py 8782 --single --tag accept`，内置浏览器开打印出来的地址（有学生照片，只在本机看）。下面留作记录（决策第 156 条）：内置浏览器开 `http://127.0.0.1:8780/`（没开就执行 `python3 -I 群聊/回放/会话11/compare3.py serve`），12 道，每道三版并排，点哪张更容易看懂，再点「其次」就能排先后（可以不点）。有学生照片，只在本机看。选完告诉 agent。哪版答错了另列在 `群聊/回放/会话11/核对.md`，**选完再看**，免得影响。
    - 定版以后：胜出的那版用 Opus 再跑一遍查格式和渲染（第 156 条），再抽 30 道新题验收（第 157 条）。
    - 另外要你定：反复用的代码已超过 1 万行、独立测试脚本超过 3 个，到了 `AGENTS.md` 写的线，要不要加 ruff、pytest；三个新的 hermes 测试要不要写进 `AGENTS.md` 的「改了哪里就跑哪条」表。
