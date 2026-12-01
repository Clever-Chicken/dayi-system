#!/usr/bin/env python3
"""github_sync.py 的自测：在临时目录里造仓库，用本地裸仓库当 GitHub，不联网，不碰本仓库。

    python3 -I tools/test_github_sync.py
"""
from __future__ import annotations

import contextlib
import fcntl
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("github_sync", HERE / "github_sync.py")
gs = importlib.util.module_from_spec(spec)
sys.modules["github_sync"] = gs
spec.loader.exec_module(gs)

NICK, UIN, WORDS = "测试昵称甲", "4012345678", "老师这个傅里叶变换的第二步怎么来的呀"
SK = "sk-" + "a1B2c3D4e5F6g7H8i9J0"
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="甲", GIT_AUTHOR_EMAIL="a@x.test",
           GIT_COMMITTER_NAME="甲", GIT_COMMITTER_EMAIL="a@x.test")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ghsync_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root, self.remote = self.tmp / "repo", self.tmp / "remote.git"
        self.root.mkdir()
        self.g("init", "-q", "-b", "main")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True, env=ENV)
        (self.root / "data/days").mkdir(parents=True)
        self.write(".gitignore", "data/\n")
        self.roster([
            {"name": NICK, "uin": UIN, "uid": "u_AbCdEf123456", "role": "同学", "text": f"@小呆学长{WORDS}"},
            {"name": "Create", "uin": "5012345678", "role": "同学", "text": "谢谢"},
            {"name": "鹮", "uin": "5012345679", "role": "同学", "text": gs.NOT_QUOTES[0] + "，现在可以开始"},
            {"name": "乙·测·昵", "uin": "5012345681", "role": "同学", "text": ""},
            {"name": "Zq Xcreate", "uin": "5012345682", "role": "同学", "text": ""},
            {"name": "溟洲", "uin": "5012345680", "role": "同学", "text": ""},
            {"name": "小呆学长", "uin": "3012345678", "role": "小呆", "text": "先看第一步，再代进去算就行了"}])
        rows = [{"asker": {"name": NICK, "uin": UIN, "role": "同学"},
                 "messages": [{"name": NICK, "role": "同学", "text": f"@小呆学长 {WORDS}"},
                              {"name": "Create", "role": "同学", "text": "谢谢"},
                              {"name": "小呆学长", "role": "小呆", "text": "先看第一步，再代进去算就行了"}]}]
        (self.root / "data/threads.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))

    def roster(self, people):
        (self.root / "data/days/.state.json").write_text(
            json.dumps({"msgs": {str(i): p for i, p in enumerate(people)}}, ensure_ascii=False))

    def stops(self, text, f):
        with self.assertRaises(gs.Stop) as e:
            f()
        self.assertIn(text, str(e.exception))

    def g(self, *a, cwd=None):
        p = subprocess.run(["git", "-C", str(cwd or self.root), "-c", "core.quotepath=false", *a], capture_output=True,
                           text=True, env=ENV)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def write(self, path, text):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text, encoding="utf-8")

    def commit(self, msg, **files):
        for p, t in files.pop("files", {}).items():
            self.write(p, t)
        self.g("add", "-A")
        self.g("commit", "-q", "--allow-empty", "-m", msg)
        return self.g("rev-parse", "HEAD").strip()

    def sync(self, **kw):
        return gs.Sync(self.root, url=kw.get("url", str(self.remote)), repo=None, vendor=self.root / "没有").run()

    def remote_files(self):
        return set(self.g("ls-tree", "-r", "--name-only", "main", cwd=self.remote).split())

    def remote_all(self):
        """远端所有对象的内容拼起来，用来证明某段文字从没上去过。"""
        out = subprocess.run(["git", "-C", str(self.remote), "cat-file", "--batch-all-objects", "--batch"],
                             capture_output=True, env=ENV, check=True).stdout
        return out.decode("utf-8", "replace")

    def test_whitelist_and_history(self):
        a = self.commit("第一个", files={"README.md": "说明", "data2/x.md": "数据", "复盘/2026-11-候选清单.md": "清单",
                                       "回归测试/runs/r1/q1.md": "结果", "群聊/render/会话7/a.py": "x", "hermes/deploy.py": "x"})
        b = self.commit("第二个\n\n正文\n\nCo-Authored-By: 某 <c@x.test>", files={"docs/a.md": "文档"})
        self.assertEqual(self.sync(), 0)
        self.assertEqual(self.remote_files(), {".gitignore", "README.md", "hermes/deploy.py", "docs/a.md"})
        body = self.g("log", "--format=%an|%B", "main", cwd=self.remote)
        self.assertIn(f"Co-Authored-By: 某 <c@x.test>\nLocal-Commit: {b}", body)
        self.assertIn(f"Local-Commit: {a}", body)
        self.assertEqual(self.g("log", "--format=%ad", "main"), self.g("log", "--format=%ad", "main", cwd=self.remote))
        self.assertEqual(self.g("status", "--short"), "")

    def test_incremental_is_fast_forward(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        old = self.g("rev-parse", "main", cwd=self.remote).strip()
        self.commit("二", files={"README.md": "2"})
        self.assertEqual(self.sync(), 0)
        self.assertEqual(self.g("rev-parse", "main^", cwd=self.remote).strip(), old)
        self.assertEqual(self.sync(), 0)  # 没有新提交，空跑不出错

    def test_student_info_never_reaches_remote(self):
        half = WORDS[3:14]          # 只引半句
        cases = {"昵称": NICK, "昵称跨行": NICK[:2] + "\n" + NICK[2:], "昵称零宽": NICK[:2] + "\u200b" + NICK[2:],
                 "昵称转义": json.dumps(NICK), "昵称实体": "".join(f"&#{ord(c)};" for c in NICK),
                 "英文昵称大小写": "cReate 说", "一个字的昵称": "@鹮 看这里", "两个字的昵称": "溟洲问的",
                 "QQ号": UIN, "QQ号全角": "".join(chr(ord(c) + 0xFEE0) for c in UIN), "QQ号带空格": UIN[:4] + " " + UIN[4:],
                 "QQ号贴字母": f"QQ{UIN}x", "QQ号短横": UIN[:3] + "-" + UIN[3:], "QQ号换行": UIN[:5] + "\n" + UIN[5:],
                 "昵称夹符号": NICK[:2] + "**" + NICK[2:], "昵称少写符号": "乙测昵", "两字昵称换行": "溟\n洲",
                 "一字昵称同学": "鹮同学问的", "英文昵称两个空格": "zq  xcreate",
                 "昵称URL编码": urllib.parse.quote(NICK), "昵称字节": str(NICK.encode())[2:-1], "昵称八进制": "".join(f"\\{b:03o}" for b in NICK.encode()),
                 "昵称大U": "".join(f"\\U{ord(c):08x}" for c in NICK), "昵称双层实体": "".join(f"&amp;#{ord(c)};" for c in NICK),
                 "学生QQ邮箱": UIN + "@" + "qq.com", "密钥access": "access_" + "key=abc123def456ghi", "Bearer": "Bea" + "rer abcdefgh12345678ijklmnop",
                 "ghp": "gh" + "p_" + "a1" * 18, "base64换行": ("Ab1/" * 16 + "\n") * 5, "uid": "u_AbCdEf123456", 
                 "原话整句": WORDS, "原话半句": half, "原话加标点": "，".join(half), "原话拼接": f'"{half[:5]}" + \n"{half[5:]}"',
                 "密钥": f'key = "{SK}"', "密钥不带引号": "api_" + "key: aB3/dE5+gH7jK9mN", "密钥赋值": "$env:BOT_TO" + "KEN=abc123def456ghi",
                 "私钥": "-----BEGIN RSA " + "PRIVATE KEY-----", "内嵌图片": "data:image/png;base64," + "A1" * 40, "长编码": "Ab1/" * 60}
        for name, text in cases.items():
            with self.subTest(name):
                self.setUp()
                self.commit("干净", files={"README.md": "ok"})
                self.commit("脏", files={"README.md": text})
                self.assertEqual(self.sync(), 1)
                self.commit("无关", files={"docs/b.md": "别的文件"})
                self.assertEqual(self.sync(), 1)          # 脏文件还在，后面的提交也不上
                self.assertNotIn("docs/b.md", self.remote_files())
                self.commit("修好", files={"README.md": "fixed"})
                self.assertEqual(self.sync(), 0)
                self.assertNotIn(text, self.remote_all())
                self.assertEqual(self.g("log", "--format=%s", "main", cwd=self.remote).split(), ["修好", "无关", "脏", "干净"])
                self.assertEqual(self.g("show", "main~1:README.md", cwd=self.remote), "ok")   # 中间用上一个干净的版本

    def test_ordinary_text_passes(self):
        self.commit("一", files={"README.md": "朱鹮是鸟，简单说；先看第一步，再代进去算就行了。@鹮鸟",
                               "docs/a.md": f'FRIEND = "{gs.NOT_QUOTES[0]}"', "tools/a.py": 'token = os.environ["BOT_TOKEN"]\n'
                               'img = f"data:image/png;base64,{data}"\npassword_env = LAOGOU_KIRO_API_KEY'})
        self.assertEqual(self.sync(), 0)

    def test_old_history_file_dropped_when_never_clean(self):
        self.commit("脏", files={"README.md": "ok", "docs/a.md": f"{NICK} 说"})
        self.commit("修好", files={"docs/a.md": "转述"})
        self.assertEqual(self.sync(), 0)
        self.assertNotIn(NICK, self.remote_all())
        self.assertNotIn("docs/a.md", self.g("ls-tree", "-r", "--name-only", "main~1", cwd=self.remote))

    def test_unpushed_is_rescanned_when_roster_grows(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        self.commit("二", files={"docs/a.md": "新同学乙问的"})
        self.stops("推送失败", lambda: self.sync(url=str(self.tmp / "没有.git")))
        st = json.loads((self.root / "data/days/.state.json").read_text())["msgs"]
        self.roster([*st.values(), {"name": "新同学乙", "uin": "6012345678", "role": "同学", "text": "在吗"}])
        self.assertEqual(self.sync(), 1)
        self.assertNotIn("新同学乙", self.remote_all())

    def test_bad_roster_stops(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        st = list(json.loads((self.root / "data/days/.state.json").read_text())["msgs"].values())
        self.roster(st[:3])
        self.stops("比上次少", self.sync)
        self.roster([*st, {"name": "谁", "role": None}])
        self.stops("不认识的角色", self.sync)
        self.roster([*st, {"name": NICK, "role": "老师"}])
        self.stops("同名", self.sync)
        (self.root / "data/days/.state.json").write_text('{"msgs": {')
        self.stops("读不出来", self.sync)

    def test_every_exclude_rule(self):
        for p in ("hermes/test_offline.py", "hermes/health-20261125.json", "hermes/x.json", "hermes/qq-a/log.txt",
                  "回归测试/build_inputs.py", "回归测试/inputs/q1.json", "群聊/题集/build_sets.py", "群聊/题集/train.jsonl",
                  "pipeline/draft/a.py", "群聊/render/会话7/README.md", "群聊/render/补修/a.py", "群聊/回放/make_gallery_s10.py",
                  "群聊/回放/make_mini_gallery.py", "群聊/回放/图集-会话6.html", "群聊/回放/回放-s7.md", "群聊/分类/a.py",
                  "data/review/week-01.md", "复盘/2026-11/D-samples.md", "tools/notes.md", "docs/sub/a.md", "新目录/a.py",
                  "群聊/render/windows/ocr.txt", "群聊/题集/img/a.png"):
            self.assertFalse(gs.allowed(p), p)
        for p in (".gitignore", "AGENTS.md", "docs/决策记录.md", "hermes/qq-forward-threads/__init__.py", "tools/hooks/pre-push",
                  "群聊/render/card.py", "群聊/回放/replay.py", "群聊/题集/README.md", "pipeline/clean.py"):
            self.assertTrue(gs.allowed(p), p)

    def test_vendor_must_match(self):
        self.commit("一", files={"README.md": "1", "群聊/render/katex/fonts/a.woff2": "照片"})
        self.assertEqual(self.sync(), 1)

    def test_commit_message_and_filename_scanned(self):
        self.commit("干净", files={"README.md": "ok"})
        self.commit(f"回复{NICK}")
        self.assertEqual(self.sync(), 1)
        self.assertNotIn(NICK, self.remote_all())
        self.commit("好的", files={f"docs/{NICK}.md": "x"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(self.sync(), 1)
        self.assertNotIn(NICK, self.remote_all() + out.getvalue())
        self.g("rm", "-q", f"docs/{NICK}.md")
        self.commit("删了")
        self.assertEqual(self.sync(), 0)
        self.assertNotIn(NICK, self.remote_all())

    def test_author_identity_scanned(self):
        self.commit("干净", files={"README.md": "ok"})
        for k in ("AUTHOR_NAME", "AUTHOR_EMAIL", "COMMITTER_NAME", "COMMITTER_EMAIL"):
            with self.subTest(k):
                ENV[f"GIT_{k}"], old = (NICK if "NAME" in k else f"{UIN}@qq.com"), ENV[f"GIT_{k}"]
                try:
                    self.commit("署名", files={"README.md": k})
                finally:
                    ENV[f"GIT_{k}"] = old
                self.assertEqual(self.sync(), 1)
        self.assertNotIn(UIN, self.remote_all())

    def test_english_nick_needs_whole_word(self):
        self.commit("一", files={"tools/a.py": "RandomNumberGenerator::CreateX()"})
        self.assertEqual(self.sync(), 0)
        self.commit("二", files={"tools/a.py": "Create 说"})
        self.assertEqual(self.sync(), 1)

    def test_symlink_image_binary_refused(self):
        self.commit("干净", files={"README.md": "ok"})
        os.symlink("/etc/hosts", self.root / "tools_link")
        (self.root / "tools").mkdir()
        os.symlink("../data/threads.jsonl", self.root / "tools/x.py")
        self.commit("软链接")
        self.assertEqual(self.sync(), 1)
        os.unlink(self.root / "tools/x.py")
        self.write("tools/shot.png", "png")
        self.commit("图")
        self.assertEqual(self.sync(), 0)        # 白名单里没有图，不上传，也不算脏
        os.unlink(self.root / "tools/shot.png")
        (self.root / "tools/bin.py").write_bytes(b"\xff\xfe\x00a")
        self.commit("乱码")
        self.assertEqual(self.sync(), 1)
        (self.root / "tools/bin.py").write_bytes("key = 1".encode("utf-16-le"))     # 不带 BOM 的 UTF-16
        self.commit("UTF-16")
        self.assertEqual(self.sync(), 1)
        self.assertEqual(self.remote_files(), {".gitignore", "README.md"})

    def test_amend_after_push_stops(self):
        self.commit("一", files={"README.md": "1"})
        self.commit("二", files={"README.md": "2"})
        self.sync()
        before = self.g("rev-parse", "main", cwd=self.remote)
        self.g("commit", "-q", "--amend", "-m", "二改")
        self.stops("改写过已经推到", self.sync)
        self.assertEqual(self.g("rev-parse", "main", cwd=self.remote), before)

    def test_offline_then_catch_up_and_amend_unpushed(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        self.commit("二", files={"README.md": "2"})
        self.stops("推送失败", lambda: self.sync(url=str(self.tmp / "不存在.git")))
        self.g("commit", "-q", "--amend", "-m", "二改")   # 还没推的可以改写
        self.commit("三", files={"README.md": "3"})
        self.assertEqual(self.sync(), 0)
        self.assertEqual(self.g("log", "--format=%s", "main", cwd=self.remote).split(), ["三", "二改", "一"])

    def test_remote_moved_is_not_forced(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        clone = self.tmp / "clone"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(clone)], check=True, env=ENV)
        (clone / "new.md").write_text("网页上改的")
        self.g("add", "-A", cwd=clone)
        self.g("commit", "-q", "-m", "网页", cwd=clone)
        self.g("push", "-q", "origin", "main", cwd=clone)
        self.commit("二", files={"README.md": "2"})
        self.stops("对不上", self.sync)
        self.assertIn("new.md", self.remote_files())

    def test_no_student_list_refuses(self):
        self.commit("一", files={"README.md": "1"})
        (self.root / "data/threads.jsonl").unlink()
        self.stops("没有 data/threads.jsonl", self.sync)

    def test_staff_qq_mail_passes(self):
        self.commit("一", files={"README.md": "答疑人的邮箱 3012345678@" + "qq.com"})
        self.assertEqual(self.sync(), 0)

    def test_old_nick_still_checked_after_rename(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        st = list(json.loads((self.root / "data/days/.state.json").read_text())["msgs"].values())
        st[0] = {**st[0], "name": "改名以后"}
        self.roster(st)
        rows = (self.root / "data/threads.jsonl").read_text().replace(json.dumps(NICK, ensure_ascii=False), '"改名以后"')
        (self.root / "data/threads.jsonl").write_text(rows)
        self.commit("二", files={"README.md": NICK})
        self.assertEqual(self.sync(), 1)
        self.assertNotIn(NICK, self.remote_all())

    def test_roster_growth_rechecks_pushed(self):
        self.commit("一", files={"README.md": "新同学乙"})
        self.sync()
        st = list(json.loads((self.root / "data/days/.state.json").read_text())["msgs"].values())
        self.roster([*st, {"name": "新同学乙", "uin": "6012345678", "role": "同学", "text": "在吗"}])
        self.commit("二", files={"README.md": "2"})
        self.stops("已推的历史里有新命中", self.sync)
        self.assertEqual(self.g("log", "--format=%s", "main", cwd=self.remote).strip(), "一")

    def test_lost_record_and_lost_push_result(self):
        self.commit("一", files={"README.md": "1"})
        self.sync()
        self.commit("二", files={"README.md": "2"})
        s = gs.Sync(self.root, url=str(self.remote), repo=None, vendor=self.root / "没有")
        real, n = s.limited, []

        def lost(cmd, timeout, env):        # 推成了，但没等到结果
            out = real(cmd, timeout, env)
            n.append(1)
            return (124, "", "超时") if "push" in cmd else out
        s.limited = lost
        self.assertEqual(s.run(), 0)
        self.assertEqual(self.g("rev-parse", gs.PUSHED), self.g("rev-parse", "main", cwd=self.remote))
        self.g("update-ref", "-d", gs.PUSHED)
        self.g("commit", "-q", "--amend", "-m", "二改")
        self.stops("对不上", self.sync)

    def test_lock_waits_then_stops(self):
        self.commit("一", files={"README.md": "1"})
        with open(self.root / ".git/github-sync.lock", "w") as fh, unittest.mock.patch.object(gs.time, "sleep"):
            fcntl.flock(fh, fcntl.LOCK_EX)
            self.stops("另一个同步", self.sync)
        self.assertEqual(self.sync(), 0)

    def test_recheck_covers_message_and_removed_paths(self):
        self.commit("新同学乙的问题", files={"README.md": "1"})
        self.commit("二", files={"docs/a.md": "新同学丙"})
        self.sync()
        st = list(json.loads((self.root / "data/days/.state.json").read_text())["msgs"].values())
        self.roster([*st, *({"name": n, "uin": f"601234567{i}", "role": "同学", "text": "在"} for i, n in enumerate(("新同学乙", "新同学丙")))])
        with unittest.mock.patch.object(gs, "allowed", lambda p: p == "README.md"):     # docs 后来移出白名单
            out = "\n".join(gs.Sync(self.root, url=str(self.remote), repo=None, vendor=self.root / "没有").recheck())
        self.assertIn("提交信息", out)
        self.assertIn("docs/a.md", out)

    def test_global_git_config_ignored(self):
        self.commit("一", files={"README.md": "1"})
        home = self.tmp / "home"
        home.mkdir()
        (home / ".gitconfig").write_text(f'[url "file:///tmp/x"]\n pushInsteadOf = {self.remote}\n')
        with unittest.mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(self.sync(), 0)
        self.assertIn("README.md", self.remote_files())

    def test_hook_install_checked(self):
        self.commit("一", files={"README.md": "1"})
        s = gs.Sync(self.root, url=str(self.remote), repo="x/y", vendor=self.root / "没有")
        self.stops("钩子没装好", s.run)
        s.install()
        s.check_hooks()
        (s.state / "github-sync-hooks/pre-push").chmod(0o644)
        self.stops("钩子没装好", s.check_hooks)

    def test_pre_push_survives_old_branch(self):
        self.commit("旧", files={"README.md": "1"})
        self.g("branch", "old")
        gs.Sync(self.root, url=str(self.remote), repo=None, vendor=self.root / "没有").install()
        self.g("checkout", "-q", "old")
        self.g("remote", "add", "origin", str(self.remote))
        p = subprocess.run(["git", "-C", str(self.root), "push", "origin", "old"], capture_output=True, env=ENV)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.g("branch", "-a", cwd=self.remote), "")

    def test_path_never_printed(self):
        self.commit("干净", files={"README.md": "ok"})
        for p in (f"tools/hooks/{NICK}", f"群聊/{NICK}/README.md", f"群聊/render/katex/{NICK}.js"):
            with self.subTest(p.replace(NICK, "X")):
                self.write(p, "x")
                self.commit("加")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(self.sync(), 1)
                self.assertIn("不打印", out.getvalue())
                self.assertNotIn(NICK, out.getvalue())
                self.g("rm", "-q", "-r", p)
                self.commit("删")

    def test_message_dirty_keeps_file_state(self):
        self.commit("干净", files={"README.md": "v1"})
        self.commit(f"回复{NICK}", files={"README.md": "v2", "docs/a.md": "新"})
        self.commit("脏内容", files={"README.md": NICK})
        self.commit("修好", files={"README.md": "v3"})
        self.assertEqual(self.sync(), 0)
        self.assertEqual(self.g("show", "main~1:README.md", cwd=self.remote), "v2")     # 退到 v2 而不是 v1
        self.assertIn("docs/a.md", self.remote_files())

    def fake_gh(self, body):
        d = self.tmp / "bin"
        d.mkdir(exist_ok=True)
        (d / "gh").write_text("#!/bin/sh\n" + body)
        (d / "gh").chmod(0o755)
        return {"PATH": f"{d}:{os.environ['PATH']}"}

    def gh_sync(self, body):
        s = gs.Sync(self.root, url=str(self.remote), repo="x/y", vendor=self.root / "没有")
        s.install()
        s.git.env.update(self.fake_gh(body))
        with unittest.mock.patch.dict(os.environ, self.fake_gh(body)):
            return s.run()

    def test_private_check(self):
        self.commit("一", files={"README.md": "1"})
        self.stops("不是私有仓库", lambda: self.gh_sync("echo false"))
        self.stops("没法确认", lambda: self.gh_sync("exit 1"))
        self.stops("不是私有仓库", lambda: self.gh_sync("exit 0"))
        self.assertEqual(self.g("branch", "-a", cwd=self.remote), "")
        self.assertEqual(self.gh_sync("echo true"), 0)
        self.assertIn("README.md", self.remote_files())

    def test_hang_is_killed(self):
        self.commit("一", files={"README.md": "1"})
        s = gs.Sync(self.root, url=str(self.remote), repo=None)
        t = time.time()
        self.assertEqual(s.limited(["sh", "-c", "sleep 60 & wait"], 1, s.git.env)[0], 124)
        self.assertLess(time.time() - t, 5)

    def test_push_url_rewrite_refused(self):
        self.commit("一", files={"README.md": "1"})
        (self.root / ".git/extra").write_text(f'[url "file:///tmp/x"]\n pushInsteadOf = {self.remote}\n')
        self.g("config", "include.path", "extra")       # 绕开 --local 的写法
        self.stops("insteadOf", self.sync)

    def test_plain_push_blocked(self):
        self.commit("一", files={"README.md": "1", "data2/secret.txt": "x"})
        gs.Sync(self.root, url=str(self.remote), repo=None, vendor=self.root / "没有").install()
        self.g("remote", "add", "origin", str(self.remote))
        p = subprocess.run(["git", "-C", str(self.root), "push", "-u", "origin", "HEAD:feature"], capture_output=True, text=True, env=ENV)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.g("branch", "-a", cwd=self.remote), "")
        self.assertEqual(self.sync(), 0)            # 脚本自己的推送不受影响

    def test_worktree_commit_uses_main_data(self):
        self.commit("一", files={"README.md": "1"})
        wt = self.tmp / "wt"
        self.g("worktree", "add", "-q", "-b", "side", str(wt))
        s = gs.Sync(wt, url=str(self.remote), repo=None, vendor=self.root / "没有")
        self.assertEqual(s.root, self.root.resolve())
        self.assertEqual(s.run(), 0)

    def test_recheck(self):
        self.commit("一", files={"README.md": "新同学乙"})
        self.sync()
        s = gs.Sync(self.root, url=str(self.remote), repo=None, vendor=self.root / "没有")
        self.assertEqual(s.recheck(), [])
        st = json.loads((self.root / "data/days/.state.json").read_text())["msgs"]
        self.roster([*st.values(), {"name": "新同学乙", "uin": "6012345678", "role": "同学", "text": "在吗"}])
        s.cache.clear()
        self.assertEqual(len(s.recheck()), 1)

    def test_hook_env_does_not_touch_index(self):
        self.commit("一", files={"README.md": "1"})
        idx = self.root / ".git/index"
        before = idx.read_bytes()
        os.environ["GIT_INDEX_FILE"] = str(idx)
        os.environ["GIT_DIR"] = str(self.tmp / "别的仓库/.git")
        try:
            self.assertEqual(self.sync(), 0)
        finally:
            del os.environ["GIT_INDEX_FILE"], os.environ["GIT_DIR"]
        self.assertEqual(idx.read_bytes(), before)

    def hook_repo(self):
        shutil.copytree(HERE / "hooks", self.root / "tools/hooks")
        src = (HERE / "github_sync.py").read_text(encoding="utf-8")
        for a, b in (('repo: str | None = REPO', 'repo: str | None = None'),
                     ('url or f"https://github.com/{REPO}.git"', f'url or {str(self.remote)!r}')):
            self.assertEqual(src.count(a), 1)           # 换不成就不跑，免得连到真的 GitHub
            src = src.replace(a, b)
        self.write("tools/github_sync.py", src)
        self.write("tools/vendor_blobs.txt", "")
        subprocess.run([sys.executable, "-I", str(self.root / "tools/github_sync.py"), "--install"], check=True, env=ENV,
                       capture_output=True)

    def git_commit(self, msg):
        self.g("add", "-A")
        return subprocess.run(["git", "-C", str(self.root), "commit", "-q", "-m", msg], capture_output=True, text=True, env=ENV)

    def test_hook_success_branch_and_failure(self):
        self.hook_repo()
        self.write("README.md", "1")
        p = self.git_commit("一")
        self.assertEqual(p.returncode, 0)
        self.assertIn("已推送", p.stdout + p.stderr)
        self.assertEqual(self.g("log", "--format=%s", "main", cwd=self.remote).strip(), "一")
        self.assertEqual(self.g("status", "--short"), "")
        self.g("checkout", "-q", "-b", "side")          # 别的分支不同步
        self.write("README.md", "2")
        self.assertNotIn("GitHub", self.git_commit("二").stderr)
        self.assertEqual(self.g("log", "--format=%s", "main", cwd=self.remote).strip(), "一")
        self.g("checkout", "-q", "main")
        (self.root / "data/threads.jsonl").unlink()     # 同步停下也不影响提交
        self.write("README.md", "3")
        p = self.git_commit("三")
        self.assertEqual(p.returncode, 0)
        self.assertIn("GitHub 同步停下", p.stdout + p.stderr)
        self.assertEqual(self.g("log", "-1", "--format=%s").strip(), "三")


if __name__ == "__main__":
    unittest.main(verbosity=1)
