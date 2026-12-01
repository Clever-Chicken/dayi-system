#!/usr/bin/env python3
"""把本地 main 的每个提交过滤成「只含核心代码和文档」的对应提交，推到 GitHub 私有仓库。

    python3 -I tools/github_sync.py            # 同步（提交钩子跑的就是这句）
    python3 -I tools/github_sync.py --no-push  # 只生成和扫描，不联网，结果在 refs/github-sync/preview
    python3 -I tools/github_sync.py --list     # 列出 HEAD 里会上传的文件
    python3 -I tools/github_sync.py --recheck  # 用现在的规则重扫已经推上去的全部历史（名单变多时同步会自动先跑一遍）
    python3 -I tools/github_sync.py --install  # 装钩子：复制到 .git/github-sync-hooks，core.hooksPath 指过去

- 本地 main、工作区、暂存区都不动。对应提交保留原作者、时间和提交信息，末尾加一行 Local-Commit: <本地提交号>。
  已推到哪记在 refs/github-sync/pushed，每次从那里重新生成，没推的不留着，规则改了就按新规则来。
- 白名单见 RULES，没列进去的一律不上传。图片、软链接、子模块一律拒绝；katex 按 vendor_blobs.txt 固定。
- 先扫描再上传：学生昵称、QQ 号、连续 10 字的原话、密钥。名单取自本地的 data/，不进 git。
  最新的提交没过扫描，就不推；修干净以后补推，中间那些提交里不干净的文件用上一个干净的版本，没有就不放。
- 推送前确认 GitHub 仓库是私有的；不强推，历史对不上就停。
退出码：0 同步完，1 停下了。打印的内容不含学生信息。
"""
from __future__ import annotations

import argparse
import fcntl
import html
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Clever-Chicken/dayi-system"
HOOKS = [("sync", "post-commit"), ("sync", "post-merge"), ("sync", "post-rewrite"), ("pre-push", "pre-push")]
PREVIEW = "refs/github-sync/preview"
PUSHED = "refs/github-sync/pushed"
TRAILER = "Local-Commit: "
WINDOW, MIN_HAN = 10, 6
# 学生也发过、但不是学生写的话：QQ 加好友的系统文字、教材章节名
NOT_QUOTES = ("我们已成功添加为好友", "零输入响应零状态响应")
STAFF = {"小呆", "阿乐", "老师"}

# 按顺序匹配，先中先算；前面带 ! 的是排除。
RULES = [
    "!hermes/test_offline\\.py",       # 里面有学生原话
    "!回归测试/build_inputs\\.py",      # 同上
    "!群聊/题集/build_sets\\.py",       # 同上
    "!pipeline/draft/.*",
    "!群聊/render/(会话\\d+|补修)/.*",
    "!群聊/回放/make_(gallery_s\\d+|mini_gallery)\\.py",
    "\\.gitignore",
    "\\.claude/launch\\.json",
    "(AGENTS|CLAUDE|README)\\.md",
    "docs/[^/]+\\.md",
    "tools/[^/]+\\.(py|txt)",
    "tools/hooks/[^/]+",
    "hermes/[^/]+\\.(py|ps1)",
    "hermes/SOUL\\.new\\.md",
    "hermes/(qq-[^/]+|switch-gpt)/[^/]+\\.(py|ps1|yaml)",
    "pipeline/[^/]+\\.py",
    "回归测试/[^/]+\\.py",
    "回归测试/judge_prompt\\.md",
    "回归测试/prompts/[^/]+\\.md",
    "复盘/build_packs\\.py",
    "群聊/render/[^/]+\\.(py|md)",
    "群聊/render/(selftest|templates|windows)/[^/]+\\.(py|tex|ps1|md)",
    "群聊/render/windows/warmup_reply\\.txt",
    "群聊/render/katex/.*",
    "群聊/回放/[^/]+\\.py",
    "群聊/题集/机检/[^/]+\\.py",
    "群聊/通路验证\\.md",
    "群聊/[^/]+/README\\.md",
]
COMPILED = [(r.startswith("!"), re.compile(r.lstrip("!"))) for r in RULES]
TEXT_EXT = {".md", ".py", ".ps1", ".yaml", ".json", ".tex", ".css", ".js", ".txt"}
TEXT_NAMES = {".gitignore", "sync", "pre-push"}
# katex 的文件不扫，按 blob 号逐个固定。换 katex 版本时，重新生成：
# git ls-files -s 群聊/render/katex 的第 2 列和路径，一行一个，写进 tools/vendor_blobs.txt
VENDOR = "群聊/render/katex/"
SECRET = re.compile(
    r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY|Bearer [A-Za-z0-9._-]{24,}"
    r"|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}")
# 键名后面跟一个字母数字混排的长值，引号可有可无
ASSIGN = re.compile(r"(?i:secret|token|password|passwd|pwd|cookie|(?:api|app|access)_?key)[\w-]*[\"']?[ \t]*[:=][ \t]*[\"']?([A-Za-z0-9+/=_.-]{12,})")


BAD_PATH = "路径"


class Stop(Exception):
    """停下，等人处理。信息里不放学生信息本身。"""


def allowed(path: str) -> bool:
    for neg, rx in COMPILED:
        if rx.fullmatch(path):
            return not neg
    return False


class Git:
    def __init__(self, root: Path):
        # 钩子里 git 会设 GIT_DIR、GIT_INDEX_FILE 等，留着会写到正在用的暂存区里
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env["GIT_TERMINAL_PROMPT"] = "0"
        self.root = root

    def __call__(self, *args, data: bytes | None = None, env=None, check=True) -> str:
        p = subprocess.run(["git", "-C", str(self.root), "-c", "core.quotepath=false", *args], input=data,
                           capture_output=True, env={**self.env, **(env or {})})
        if check and p.returncode:
            raise Stop(f"git {args[0]} 失败：{p.stderr.decode('utf-8', 'replace').strip()[-300:]}")
        return p.stdout.decode("utf-8", "surrogateescape") if p.returncode == 0 else ""

    def ok(self, *args) -> bool:
        return subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, env=self.env).returncode == 0

    def blob(self, sha: str) -> bytes:
        return subprocess.run(["git", "-C", str(self.root), "cat-file", "blob", sha], capture_output=True,
                              env=self.env, check=True).stdout


def _bytes(m: re.Match) -> str:
    raw = re.findall(r"[0-9a-fA-F]{2}", m[0]) if m[0][0] == "%" or "x" in m[0] else None
    data = bytes(int(x, 16) for x in raw) if raw else bytes(int(x, 8) & 255 for x in re.findall(r"[0-7]{3}", m[0]))
    return data.decode("utf-8", "ignore") or m[0]


def norm(s: str) -> str:
    """还原转义、全角、零宽这些写法，免得换个写法就查不出来。"""
    for _ in range(4):          # 有的套两层
        t = re.sub(r"\\U([0-9a-fA-F]{8})|\\u([0-9a-fA-F]{4})",
                   lambda m: chr(int(m[1] or m[2], 16)) if int(m[1] or m[2], 16) < 0x110000 else m[0], s)
        t = re.sub(r"(?:%[0-9A-Fa-f]{2}){2,}|(?:\\x[0-9a-fA-F]{2}){2,}|(?:\\[0-7]{3}){2,}", _bytes, t)
        t = html.unescape(t)
        if t == s:
            break
        s = t
    s = s.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    s = unicodedata.normalize("NFKC", s)
    return "".join(c for c in s if unicodedata.category(c) not in ("Cf", "Mn")).casefold()


def letters(s: str) -> str:
    return "".join(c for c in s if c.isalnum())


def windows(s: str):
    """连续 WINDOW 个字（去掉标点空白），其中至少 MIN_HAN 个汉字。"""
    han = [1 if "\u4e00" <= c <= "\u9fff" else 0 for c in s]
    k = sum(han[:WINDOW])
    for i in range(len(s) - WINDOW + 1):
        if i:
            k += han[i + WINDOW - 1] - han[i - 1]
        if k >= MIN_HAN:
            yield s[i:i + WINDOW]


class Scanner:
    """学生信息取自 data/days/.state.json 和 data/threads.jsonl（都只在本地）。缺一个、角色不认识、人数变少都不同步。"""

    def __init__(self, root: Path, store: Path | None = None):
        """store：本地累积的名单。改名、换人以后旧昵称也还要查，所以只增不减。"""
        names, staff, uins, texts = set(), set(), set(), set()
        for p in self.people(root):
            role = p.get("role")
            n = norm(p.get("name") or "").strip()
            if role in STAFF:
                staff.add(n)
                continue
            if role != "同学":
                raise Stop(f"学生名单里有不认识的角色 {role!r}，不同步")
            names.add(n)
            for k in ("uin", "uid"):
                if len(str(p.get(k) or "")) >= 5:
                    uins.add(norm(str(p[k])))
            for t in (p.get("text") or "").splitlines():
                texts.add(t)
        names = {n for n in names if n and n != "系统消息"}
        if not names or not texts or not uins:
            raise Stop("学生名单里没读到昵称、QQ 号或原话，格式可能变了，不同步")
        old = json.loads(store.read_text(encoding="utf-8")) if store and store.exists() else {}
        for k, now in (("names", names), ("uins", uins), ("texts", texts)):
            if len(now) < old.get("count", {}).get(k, 0):
                raise Stop("学生名单比上次少，可能没导全，请用户确认")
        count = {"names": len(names), "uins": len(uins), "texts": len(texts)}
        names |= set(old.get("names", []))
        uins |= set(old.get("uins", []))
        if names & staff:
            raise Stop("有学生和答疑人同名，没法区分，不同步")
        at = re.compile("[@＠](?:" + "|".join(sorted(map(re.escape, names | staff), key=len, reverse=True)) + r")")
        self.windows = {w for t in texts for w in windows(letters(at.sub("", norm(t))))} - set(NOT_QUOTES)
        self.windows |= set(old.get("windows", [])) - set(NOT_QUOTES)
        self.grown = old.get("count") is not None and (
            names != set(old["names"]) or uins != set(old["uins"]) or self.windows != set(old["windows"]))
        self.state = {"count": count, "names": sorted(names), "uins": sorted(uins), "windows": sorted(self.windows)}
        han, word, spot = [], [], []
        for n in names:
            flat = letters(n)
            if re.search(r"[^\W\d_]", flat) and not flat.isascii() and len(flat) >= 2:
                han.append(re.escape(flat))
            elif re.search(r"[a-z]", flat) and len(flat) >= 3 and flat.isascii():
                word.append(r"\s+".join(map(re.escape, n.split())))
            elif flat:          # 一个字、一两个字母、纯数字：只在 @ 后面和「同学」前面查；纯符号的没法查
                spot.append(re.escape(n))
        alt = lambda xs: "(?:" + "|".join(sorted(xs, key=len, reverse=True)) + ")"
        self.han = re.compile(alt(han)) if han else None
        self.word = re.compile(r"(?<![a-z0-9_])" + alt(word) + r"(?![a-z0-9_])") if word else None
        self.spot = re.compile(r"[@＠]" + alt(spot) + r"(?=[\s:：]|$)|(?<!\w)" + alt(spot) + "同学", re.M) if spot else None
        qq = [u for u in uins if u.isdigit()]
        uid = [u for u in uins if not u.isdigit()]
        self.qq = re.compile(r"(?<!\d)" + alt(map(re.escape, qq)) + r"(?!\d)") if qq else None
        self.uid = re.compile(r"(?<![a-z0-9_])" + alt(map(re.escape, uid)) + r"(?![a-z0-9_])") if uid else None

    @staticmethod
    def people(root: Path):
        f, g = root / "data/days/.state.json", root / "data/threads.jsonl"
        for x in (f, g):
            if not x.exists():
                raise Stop(f"没有 {x.relative_to(root)}，没法核对学生信息，不同步")
        try:
            yield from json.loads(f.read_text(encoding="utf-8"))["msgs"].values()
            for line in g.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    yield r["asker"]
                    yield from r["messages"]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Stop("学生名单读不出来（可能正在重写或格式变了），不同步") from None

    def save(self, store: Path) -> None:
        tmp = store.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(store)

    def scan(self, text: str) -> list[str]:
        hit = []
        n = norm(text)
        if any(rx and rx.search(x) for rx, x in ((self.han, letters(n)), (self.word, n), (self.spot, n))):
            hit.append("学生昵称")
        digits = re.sub(r"(?<=\d)[\s\-.,_]+(?=\d)", "", n)        # 号中间插空格、短横的
        if self.qq and (self.qq.search(n) or self.qq.search(digits)) or self.uid and self.uid.search(n):
            hit.append("学生 QQ 号")
        if any(w in self.windows for w in windows(letters(n))):
            hit.append("学生原话")
        if SECRET.search(text) or SECRET.search(n) or any(
                re.search(r"\d", v) and re.search(r"[A-Za-z]", v) for v in ASSIGN.findall(text)):
            hit.append("密钥")
        if re.search(r"data:image/[a-z+]+;base64,[A-Za-z0-9+/]{20,}|[A-Za-z0-9+/_-]{200,}"
                     r"|(?:[A-Za-z0-9+/_-]{60,}[ \t]*\n){4,}", text):
            hit.append("内嵌图片或长编码")
        return hit


class Sync:
    def __init__(self, root: Path = ROOT, url: str | None = None, repo: str | None = REPO,
                 vendor: Path = ROOT / "tools/vendor_blobs.txt"):
        self.repo = repo
        self.url = url or f"https://github.com/{REPO}.git"
        # 锁、状态、data/ 都跟主工作区走：在 worktree 里提交时 .git 是个文件，data/ 也不在那里
        self.state = Path(Git(root)("rev-parse", "--path-format=absolute", "--git-common-dir").strip())
        self.root = self.state.parent
        self.git = Git(self.root)
        self.vendor = {tuple(x.split(" ", 1))[::-1] for x in vendor.read_text(encoding="utf-8").splitlines() if x} \
            if vendor.exists() else set()
        self.cache: dict[tuple[str, str, str], list[str]] = {}

    def entries(self, commit: str) -> dict[str, tuple[str, str]]:
        out = {}
        for e in self.git("ls-tree", "-r", "-z", commit).split("\0"):
            if e:
                meta, path = e.split("\t", 1)
                mode, _, sha = meta.split()
                if allowed(path):
                    out[path] = (mode, sha)
        return out

    def check(self, path: str, mode: str, sha: str, scanner: Scanner) -> list[str]:
        if (path, mode, sha) not in self.cache:
            self.cache[path, mode, sha] = self._check(path, mode, sha, scanner)
        return self.cache[path, mode, sha]

    def _check(self, path: str, mode: str, sha: str, scanner: Scanner) -> list[str]:
        if scanner.scan(path):
            return [BAD_PATH]
        if mode not in ("100644", "100755"):
            return ["软链接或子模块"]
        if path.startswith(VENDOR):
            return [] if (path, sha) in self.vendor else ["和 vendor_blobs.txt 对不上"]
        name = path.rsplit("/", 1)[-1]
        if os.path.splitext(name)[1] not in TEXT_EXT and name not in TEXT_NAMES:
            return ["不在允许的文件类型里"]
        try:
            text = self.git.blob(sha).decode("utf-8-sig")
        except UnicodeDecodeError:
            return ["不是 UTF-8 文本"]
        return ["含 NUL"] if "\0" in text else scanner.scan(text)

    @staticmethod
    def show(path: str, hit: list[str]) -> str:
        return "（路径里有学生信息，不打印）" if BAD_PATH in hit else f"{path}：{'、'.join(hit)}"

    def last_local(self, tip: str) -> str:
        m = re.findall(rf"^{TRAILER}([0-9a-f]{{40}})$", self.git("log", "-1", "--format=%B", tip), re.M)
        if not m:
            raise Stop(f"已推的最后一个提交没有 {TRAILER}行，不知道同步到哪了")
        return m[-1]

    def write_tree(self, entries: dict[str, tuple[str, str]]) -> str:
        with tempfile.TemporaryDirectory(prefix="ghsync_") as d:
            env = {"GIT_INDEX_FILE": str(Path(d) / "index")}
            data = "".join(f"{m} {s}\t{p}\0" for p, (m, s) in sorted(entries.items()))
            self.git("update-index", "-z", "--index-info", data=data.encode("utf-8", "surrogateescape"), env=env)
            return self.git("write-tree", env=env).strip()

    def commit(self, src: str, entries, parent: str | None) -> str:
        f = self.git("log", "-1", "--date=raw", "--format=%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd%x00%B", src)
        an, ae, ad, cn, ce, cd, body = f.split("\0", 6)
        # 末段已经是 Co-Authored-By 这类尾行时，接在同一段里，GitHub 才都认得
        last = body.rstrip().splitlines()[-1] if body.strip() else ""
        gap = "\n" if re.match(r"[A-Za-z-]+: ", last) and "\n\n" in body.strip() else "\n\n"
        msg = body.rstrip() + gap + TRAILER + src + "\n"
        env = {"GIT_AUTHOR_NAME": an, "GIT_AUTHOR_EMAIL": ae, "GIT_AUTHOR_DATE": ad,
               "GIT_COMMITTER_NAME": cn, "GIT_COMMITTER_EMAIL": ce, "GIT_COMMITTER_DATE": cd}
        args = ["commit-tree", "--no-gpg-sign", self.write_tree(entries)] + (["-p", parent] if parent else [])
        return self.git(*args, data=msg.encode("utf-8", "surrogateescape"), env=env).strip()

    def build(self) -> tuple[str | None, list[str]]:
        """从已推的地方往后生成对应提交，返回（可以推的最新提交，最新那批没过扫描的说明）。"""
        head = self.git("rev-parse", "--verify", "refs/heads/main").strip()
        tip = self.git("rev-parse", "--verify", "-q", PUSHED, check=False).strip() or None
        rng = head
        if tip:
            done = self.last_local(tip)
            if not self.git.ok("merge-base", "--is-ancestor", done, head):
                raise Stop("本地 main 改写过已经推到 GitHub 的提交（amend 或 rebase）。要不要强推，请用户定")
            rng = f"{done}..{head}"
        scanner = Scanner(self.root, self.state / "github-sync-roster.json")
        if tip and scanner.grown and self.recheck(scanner):
            raise Stop("学生名单变多了，已推的历史里有新命中，跑 --recheck 看是哪些，请用户定")
        self.cache.clear()
        scanner.save(self.state / "github-sync-roster.json")
        clean = self.entries(tip) if tip else {}
        plan: list[tuple[str, dict, list[str]]] = []
        for c in self.git("rev-list", "--reverse", "--first-parent", rng).split():
            bad, ent = [], {}
            for p, (mode, sha) in sorted(self.entries(c).items()):
                hit = self.check(p, mode, sha, scanner)
                if not hit:
                    ent[p] = (mode, sha)
                    continue
                bad.append(self.show(p, hit))
                if p in clean and not self.check(p, *clean[p], scanner):
                    ent[p] = clean[p]
            hit = scanner.scan(self.git("log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", c))
            if hit:
                bad.append(f"提交信息或署名：{'、'.join(hit)}")
            clean = ent
            if hit:
                ent = None      # 这个提交整个不放，文件改动并进下一个
            plan.append((c, ent, bad))
        late: list[str] = []
        while plan and plan[-1][2]:
            c, _, bad = plan.pop()
            late = late or [f"{c[:7]} " + x for x in bad[:8]]
        for c, ent, _ in plan:
            if ent is not None:
                tip = self.commit(c, ent, tip)
        return tip, late

    def recheck(self, scanner: Scanner | None = None) -> list[str]:
        """已推的历史：不管现在的白名单，路径、内容、提交信息和署名都查。"""
        scanner, out = scanner or Scanner(self.root, self.state / "github-sync-roster.json"), []
        for c in self.git("rev-list", PUSHED).split():
            for e in self.git("ls-tree", "-r", "-z", c).split("\0"):
                if e:
                    meta, p = e.split("\t", 1)
                    hit = self.check(p, meta.split()[0], meta.split()[2], scanner)
                    out += [f"{c[:7]} {self.show(p, hit)}"] if hit else []
            hit = scanner.scan(self.git("log", "-1", "--format=%an%n%ae%n%cn%n%ce%n%B", c))
            out += [f"{c[:7]} 提交信息或署名：{'、'.join(hit)}"] if hit else []
        return out

    def limited(self, cmd: list[str], timeout: int, env: dict) -> tuple[int, str, str]:
        """限时跑联网命令，超时连子进程一起杀，免得拖住提交。"""
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=env, start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout)
            return p.returncode, out, err
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.communicate()
            return 124, "", "超时"

    def assert_private(self) -> None:
        if not self.repo:
            return  # 自测用本地目录当远端
        try:
            code, out, err = self.limited(["gh", "api", f"repos/{self.repo}", "-q", ".private"], 10, self.git.env)
        except OSError as e:
            code, out, err = 1, "", type(e).__name__
        if code:
            raise Stop(f"没法确认 {self.repo} 是不是私有的，没推：{err.strip()[-200:]}。下次提交时补推")
        if out.strip() != "true":
            raise Stop(f"{self.repo} 不是私有仓库，没推")

    def push(self, tip: str) -> bool:
        pushed = self.git("rev-parse", "--verify", "-q", PUSHED, check=False).strip()
        if pushed == tip:
            return False
        # 不读全局和系统配置（里面可能有 insteadOf），关掉钩子（pre-push 会拦）
        env = {**self.git.env, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        if self.git("config", "--get-regexp", r"^url\..*insteadof$", env=env, check=False).strip():
            raise Stop("git 配置里有 insteadOf，推送地址会被改写，没推")
        self.assert_private()
        helper = ["-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential"] if self.repo else []
        net = ["git", "-C", str(self.root), *helper, "-c", "core.hooksPath=/dev/null"]
        code, _, err = self.limited([*net, "push", "--quiet", self.url, f"{tip}:refs/heads/main"], 40, env)
        if code:
            c, out, _ = self.limited([*net, "ls-remote", self.url, "refs/heads/main"], 20, env)
            there = out.split()[0] if c == 0 and out.strip() else ""
            if there == tip:            # 其实推成了，只是没等到结果
                code = 0
            elif c == 0 and there != pushed:
                raise Stop("GitHub 上的历史和本地记录对不上（有人在网页上改过，或记录丢了），请用户定")
        if code:
            raise Stop(f"推送失败，下次提交时补推：{err.strip()[-300:]}")
        self.git("update-ref", PUSHED, tip)
        return True

    def install(self) -> None:
        """钩子放进 .git，路径写绝对：切到旧分支、worktree 里也拦得住直接 git push。"""
        d = self.state / "github-sync-hooks"
        d.mkdir(exist_ok=True)
        for src, dst in HOOKS:
            (d / dst).write_bytes((ROOT / "tools/hooks" / src).read_bytes())
            (d / dst).chmod(0o755)
        self.git("config", "core.hooksPath", str(d))

    def check_hooks(self) -> None:
        d = self.state / "github-sync-hooks"
        if self.git("config", "--get", "core.hooksPath", check=False).strip() != str(d) or any(
                not os.access(d / dst, os.X_OK) or (d / dst).read_bytes() != (ROOT / "tools/hooks" / src).read_bytes()
                for src, dst in HOOKS):
            raise Stop("钩子没装好或不是最新的，拦不住直接 git push。跑 --install")

    def run(self, push: bool = True) -> int:
        with open(self.state / "github-sync.lock", "w") as fh:
            for _ in range(15):     # 等前一个同步跑完，再按最新的 main 来
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    time.sleep(1)
            else:
                raise Stop("另一个同步跑了 15 秒还没完，下次提交时补推")
            if push and self.repo:
                self.check_hooks()
            tip, late = self.build()
            if tip and not push:
                self.git("update-ref", PREVIEW, tip)
            elif tip and self.push(tip):
                print(f"GitHub 同步：已推送 {tip[:7]}")
            if late:
                print("GitHub 同步：最新的提交没过扫描，没有上传。修好再提交一次就会补上：\n  " + "\n  ".join(late))
                return 1
            if not tip:
                raise Stop("没有一个提交能过扫描，什么都没生成")
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--recheck", action="store_true")
    ap.add_argument("--install", action="store_true")
    a = ap.parse_args()
    try:
        s = Sync()
        if a.list:
            print("\n".join(sorted(s.entries("HEAD"))))
            return 0
        if a.install:
            s.install()
            print("钩子装好了")
            return 0
        if a.recheck:
            bad = s.recheck()
            print("\n".join(bad) or "已推的历史没有命中")
            return 1 if bad else 0
        return s.run(push=not a.no_push)
    except Stop as e:
        print(f"GitHub 同步停下：{e}", file=sys.stderr)
    except Exception as e:      # 栈里可能带着扫描的内容，只报类型
        print(f"GitHub 同步出错：{type(e).__name__}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
