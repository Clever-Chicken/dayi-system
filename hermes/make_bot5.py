"""Create bot5 (decision 160): a private-chat spare for the user only, same prompt and plugins as bot2. Run on the desktop with Hermes' python.

  python make_bot5.py stage                    build profiles\\.staging-bot5 from bot2 (config, SOUL, plugins, skills; NOT .env, chats, memories)
  (the user then runs set_bot_env.ps1 and push_keys.py, which write .env in the staging folder)
  python make_bot5.py publish                  rename it to profiles\\bot5. A running multiplexed gateway picks it up within 30 s by itself
  python make_bot5.py allow <openid>           once the user has written to bot5: allowlist with only this id, replaces the temporary
                                               pairing mode. The id is in the log line "Unauthorized user: <openid> on qqbot"; check that
                                               it is the user's own message (time, and the pairing code the bot answered with), a stranger
                                               writing first leaves the same line. Then the user also runs set_bot_env.ps1 -AllowUser
  python make_bot5.py remove --stamp <name>    rename profiles\\bot5 to profiles\\.removed-bot5-<name> (rollback; the gateway ignores
                                               names with a dot; the keys stay inside that folder). Stops if a file is in use: stop the
                                               gateway first
  --home <dir>   another hermes home (offline test)
A QQ openid is per bot, so the user's id for bot5 is not known before the first message; with dm_policy allowlist an unknown sender is
dropped without a log line, so bot5 starts in pairing mode: strangers get a pairing code and no answer."""
import argparse, os, re, shutil, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import set_fallback as S
COPY_FILES, COPY_DIRS = ("SOUL.md",), ("plugins", "skills")
EXTRA_OK = {"markdown_support", "dm_policy", "allow_from"}   # anything else under platforms.qqbot.extra (credentials, group access) is not copied blindly
DONE = ".staged"                                             # written last by stage


def qq_access(text, policy, ids):
    """Set platforms.qqbot.extra.dm_policy / allow_from as text; everything else must parse unchanged."""
    import copy
    old = S.yaml_load(text)
    lines = S.Lines(text)
    a, b = S.top_block(lines, "platforms")
    pol = [i for i in range(a, b) if re.match(r"\s+dm_policy:", lines[i])]
    alw = [i for i in range(a, b) if re.match(r"\s+allow_from:", lines[i])]
    if len(pol) != 1 or len(alw) != 1:
        raise SystemExit("platforms.qqbot.extra: need exactly one dm_policy and one allow_from line")
    ind = lambda i: re.match(r"\s*", lines[i]).group(0)
    lines.put(pol[0], pol[0] + 1, [f"{ind(pol[0])}dm_policy: {policy}"])
    i, pad = alw[0], ind(alw[0])
    end = i + 1
    while end < b and re.match(rf"{pad}\s*- ", lines[end]):
        end += 1
    lines.put(i, end, [f"{pad}allow_from: []"] if not ids else [f"{pad}allow_from:"] + [f'{pad}  - "{x}"' for x in ids])
    out = lines.text()
    want = copy.deepcopy(old)
    want["platforms"]["qqbot"]["extra"].update({"dm_policy": policy, "allow_from": list(ids)})
    if S.yaml_load(out) != want:
        raise SystemExit("the parsed result is not exactly the planned change, nothing written")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["stage", "publish", "allow", "remove"])
    ap.add_argument("openid", nargs="?")
    ap.add_argument("--stamp")
    ap.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes"))
    ap.add_argument("--agent", help="hermes-agent folder (default: <home>\\hermes-agent)")
    a = ap.parse_args()
    sys.path.insert(0, a.agent or os.path.join(a.home, "hermes-agent"))
    try:
        import hermes_bootstrap  # noqa: F401
    except ImportError:
        pass
    root = os.path.join(a.home, "profiles")
    src, st, dst = os.path.join(root, "bot2"), os.path.join(root, ".staging-bot5"), os.path.join(root, "bot5")
    if a.action == "stage":
        if os.path.exists(st) or os.path.exists(dst):
            raise SystemExit("bot5 or its staging folder already exists")
        text = open(os.path.join(src, "config.yaml"), "rb").read().decode("utf-8")
        plats = S.yaml_load(text).get("platforms") or {}
        odd = sorted(set((plats.get("qqbot") or {}).get("extra") or {}) - EXTRA_OK)
        odd += sorted(set(plats.get("qqbot") or {}) - {"enabled", "extra"}) + sorted(set(plats) - {"qqbot"})
        if odd:
            raise SystemExit(f"bot2's config has platform settings this script does not know ({', '.join(odd)}); nothing staged")
        text = S.edit(qq_access(text, "pairing", []), "bot5")
        os.makedirs(st)
        open(os.path.join(st, "config.yaml"), "wb").write(text.encode("utf-8"))
        open(os.path.join(st, "profile.yaml"), "wb").write("description: QQ 答疑机器人 5\ndescription_auto: false\n".encode("utf-8"))
        for f in COPY_FILES:
            shutil.copyfile(os.path.join(src, f), os.path.join(st, f))
        for d in COPY_DIRS:
            if os.path.isdir(os.path.join(src, d)):
                shutil.copytree(os.path.join(src, d), os.path.join(st, d), ignore=shutil.ignore_patterns("__pycache__"))
        open(os.path.join(st, DONE), "w").close()
        print("staged:", st)
    elif a.action == "publish":
        if os.path.exists(dst):
            raise SystemExit("profiles\\bot5 already exists")
        env = os.path.join(st, ".env")
        if not os.path.exists(os.path.join(st, DONE)):
            raise SystemExit("staging is not complete. If it already has a .env, keep that file before removing .staging-bot5 and staging again")
        if not os.path.isfile(env) or not os.path.getsize(env):
            raise SystemExit("no .env in the staging folder: the user has to run set_bot_env.ps1 first")
        need = S.keys_missing(a.home, os.path.abspath(st))
        if need:
            raise SystemExit(f"key variables not set yet: {', '.join(need)}; the user has to run push_keys.py first")
        os.rename(st, dst)
        os.remove(os.path.join(dst, DONE))
        print("published:", dst)
    elif a.action == "allow":
        if not re.fullmatch(r"[0-9A-Fa-f]{32}", a.openid or ""):
            raise SystemExit("the openid is 32 hex characters")
        f = os.path.join(dst, "config.yaml")
        raw = open(f, "rb").read()
        new = qq_access(raw.decode("utf-8"), "allowlist", [a.openid]).encode("utf-8")
        bk = os.path.join(a.home, "backups", "bot5-allow-" + time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(bk)
        open(os.path.join(bk, "config.yaml"), "wb").write(raw)
        S.replace(f, new)
        print("backup:", bk)
        print("bot5 answers only this id now (after a restart, or at once if Hermes reloads the list live)")
    else:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", a.stamp or ""):
            raise SystemExit("--stamp is needed")
        to = os.path.join(root, f".removed-bot5-{a.stamp}")
        if os.path.exists(to):
            raise SystemExit(f"{to} already exists")
        os.rename(dst if os.path.exists(dst) else st, to)      # all or nothing; never a copy
        print("renamed to", to)


if __name__ == "__main__":
    main()
