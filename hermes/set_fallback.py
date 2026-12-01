"""Write the key / fallback plan (fallback_plan.py, decision 158) into config.yaml of the bots. Run on the desktop with Hermes' python.

  python set_fallback.py plan                        show what would change (nothing written)
  python set_fallback.py apply --stamp 20261202      back up every config.yaml, then write
  python set_fallback.py rollback --stamp 20261202   put the backed-up config.yaml back
  --profiles default,bot2    only these (default: every bot of the plan whose config.yaml exists)
  --home <dir>               another hermes home (offline test)

Text edits only, the YAML is never re-dumped: model.default, model.key_env, agent.api_max_retries, a fallback_providers block at
the end of the file, and for bot4 display.suppress_warning_notifications. The parsed result must differ from the old one in exactly
these keys, otherwise nothing is written for any bot. All bots are checked first, then all are written.
Never reads or writes .env; apply refuses a bot whose key variables have not been set (the .qa-keys mark that set_key.ps1 leaves, names only).
rollback refuses a config.yaml that changed after apply (someone else edited it, or make_bot5.py allow) unless --force; with --profiles only
the named bots are looked at. It also goes back to the old key variable LAOGOU_KIRO_API_KEY (push_keys.py puts the gpt1 key there).
Backups: %LOCALAPPDATA%\\hermes\\backups\\fallback-<stamp>\\<bot>\\config.yaml and written.json (sha256 of what apply wrote)."""
import argparse, copy, difflib, hashlib, json, os, re, shutil, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fallback_plan import CHAINS, MUTE_NOTICE, RETRIES, chain_entries
BEGIN, END = "# >>> qa fallback (set_fallback.py)", "# <<< qa fallback"


def yaml_load(text):
    import hermes_yaml
    try:
        return hermes_yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"config.yaml is not valid YAML ({type(exc).__name__}), nothing written") from None


class Lines(list):
    """The file's lines without their endings; each line remembers its own (the real config.yaml mixes CRLF and LF)."""
    def __init__(self, text):
        parts = text.split("\n")
        super().__init__(p[:-1] if p.endswith("\r") else p for p in parts)
        self.cr = [p.endswith("\r") for p in parts]
        self.main = sum(self.cr) * 2 > len(parts)           # ending for new lines: the more common one

    def put(self, a, b, new):
        """Replace lines a..b (b not included); a 1:1 replacement keeps that line's ending."""
        self.cr[a:b] = self.cr[a:b] if len(new) == b - a else [self.main] * len(new)
        self[a:b] = new

    def text(self):
        return "\n".join(l + ("\r" if cr else "") for l, cr in zip(self, self.cr))


def top_block(lines, key):
    """(first, last+1) line numbers of a top-level mapping `key:`; exactly one must exist."""
    at = [i for i, l in enumerate(lines) if re.match(rf"{key}:\s*(#.*)?$", l)]
    if len(at) != 1:
        raise SystemExit(f"expected exactly 1 top-level '{key}:' block, found {len(at)}")
    end = next((i for i in range(at[0] + 1, len(lines)) if re.match(r"[^\s#]", lines[i])), len(lines))
    return at[0], end


def set_scalar(lines, block, key, value, insert=False):
    """Replace `  key: old` inside a top-level block (exactly one line), or insert it right after the block's first line."""
    a, b = top_block(lines, block)
    hits = [i for i in range(a + 1, b) if re.match(rf"  {key}:(\s|$)", lines[i])]
    if len(hits) == 1:
        lines.put(hits[0], hits[0] + 1, [f"  {key}: {value}"])
    elif not hits and insert:
        lines.put(a + 1, a + 1, [f"  {key}: {value}"])
    else:
        raise SystemExit(f"{block}.{key}: found {len(hits)} lines")


def edit(text, bot):
    """(new text) for one bot. Pure text in, text out."""
    old = yaml_load(text)
    first, *rest = chain_entries(bot)
    lines = Lines(text)
    if BEGIN in lines or END in lines:       # a block from an earlier apply
        if lines.count(BEGIN) != 1 or lines.count(END) != 1 or lines.index(END) < lines.index(BEGIN):
            raise SystemExit(f"{bot}: the qa fallback block is damaged, fix it by hand; nothing written")
        lines.put(lines.index(BEGIN), lines.index(END) + 1, [])
    if any(re.match(r"(fallback_providers|fallback_model):", l) for l in lines):
        raise SystemExit("config already has its own fallback_providers / fallback_model")
    set_scalar(lines, "model", "default", f'"{first["model"]}"')
    set_scalar(lines, "model", "key_env", first["key_env"])
    set_scalar(lines, "agent", "api_max_retries", RETRIES, insert=True)
    if bot in MUTE_NOTICE:
        set_scalar(lines, "display", "suppress_warning_notifications", "true", insert=True)
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    block = [BEGIN, "fallback_providers:"]
    for e in rest:
        block += [f'  - provider: {e["provider"]}', f'    model: "{e["model"]}"', f'    base_url: "{e["base_url"]}"', f'    key_env: {e["key_env"]}']
    lines.put(end, len(lines), block + [END, ""])
    if end and not text.endswith("\n"):      # the old last line had no ending at all
        lines.cr[end - 1] = lines.main
    lines.cr[-1] = False
    out = lines.text()
    want = copy.deepcopy(old)
    want["model"].update({"default": first["model"], "key_env": first["key_env"]})
    want.setdefault("agent", {})["api_max_retries"] = RETRIES
    if bot in MUTE_NOTICE:
        want.setdefault("display", {})["suppress_warning_notifications"] = True
    want["fallback_providers"] = rest
    if yaml_load(out) != want:
        raise SystemExit(f"{bot}: the parsed result is not exactly the planned change, nothing written")
    if (old["model"].get("provider"), str(old["model"].get("base_url")).rstrip("/")) != (first["provider"], first["base_url"]):
        raise SystemExit(f"{bot}: model.provider / base_url are not the ones of the plan, nothing written")
    return out


def keys_missing(home, bot):
    """Variables of this bot's chain that set_key.ps1 has not put into its .env yet. Looks at the mark file it leaves; the .env itself is only
    stat'ed, and a .env that is not the one that was written (put back from a backup, edited) counts as not set."""
    d = home if bot == "default" else bot if os.path.isabs(bot) else os.path.join(home, "profiles", bot)
    have = set()
    try:
        lines = [l.strip() for l in open(os.path.join(d, ".qa-keys"), encoding="utf-8-sig")]
        st = os.stat(os.path.join(d, ".env"))
        if lines and lines[0] == f"env {st.st_size} {int(st.st_mtime)}":
            have = set(lines[1:]) - {l for l in lines if l.startswith("stamp ")}
    except OSError:
        pass
    bot = "bot5" if os.path.isabs(bot) else bot
    return [e["key_env"] for e in chain_entries(bot) if e["key_env"] not in have]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["plan", "apply", "rollback"])
    ap.add_argument("--stamp")
    ap.add_argument("--profiles")
    ap.add_argument("--home", default=os.path.join(os.environ.get("LOCALAPPDATA", ""), "hermes"))
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--agent", help="hermes-agent folder (default: <home>\\hermes-agent)")
    a = ap.parse_args()
    sys.path.insert(0, a.agent or os.path.join(a.home, "hermes-agent"))
    try:
        import hermes_bootstrap  # noqa: F401
    except ImportError:
        pass
    cfg = lambda p: os.path.join(a.home, "config.yaml") if p == "default" else os.path.join(a.home, "profiles", p, "config.yaml")
    bots = [p.strip() for p in a.profiles.split(",")] if a.profiles else [p for p in CHAINS if os.path.exists(cfg(p))]
    if [p for p in bots if p not in CHAINS]:
        raise SystemExit(f"unknown bot in {bots}")
    if a.action != "plan" and not re.fullmatch(r"[A-Za-z0-9._-]+", a.stamp or ""):
        raise SystemExit("--stamp is needed (letters, digits, . _ -)")
    bk = os.path.join(a.home, "backups", f"fallback-{a.stamp}")
    if a.action == "rollback":
        written = json.load(open(os.path.join(bk, "written.json"), encoding="utf-8"))
        todo = []
        for p in bots:
            if p not in written:
                print(f"{p}: not in this backup, skipped"); continue
            now = sha(open(cfg(p), "rb").read())
            if now == written[p]["before"]:
                print(f"{p}: already the backed-up config"); continue
            if now != written[p]["after"] and not a.force:
                raise SystemExit(f"{p}: config.yaml changed after apply (sha {now[:16]}); look at it first, then --force, or leave it out with --profiles. Nothing rolled back")
            todo.append(p)
        for p in todo:
            replace(cfg(p), open(os.path.join(bk, p, "config.yaml"), "rb").read())
            print(f"{p}: restored, sha256 {sha(open(cfg(p), 'rb').read())[:16]}")
        return
    new = {}
    for p in bots:
        raw = open(cfg(p), "rb").read()
        out = edit(raw.decode("utf-8"), p).encode("utf-8")
        new[p] = (raw, out)
        print(f"===== {p}: {' -> '.join(CHAINS[p])}   {sha(raw)[:16]} -> {sha(out)[:16]}")
        show = lambda b: b.decode("utf-8").replace("\r\n", "\n").split("\n")
        for l in difflib.unified_diff(show(raw), show(out), lineterm="", n=0):
            if not l.startswith(("---", "+++")):
                print("  " + l[:160])
    if a.action == "plan":
        return
    if os.path.exists(bk):
        raise SystemExit(f"{bk} already exists, pick another --stamp")
    miss = {p: m for p in new if (m := keys_missing(a.home, p))}
    if miss:
        raise SystemExit("key variables not set yet (push_keys.py): " + "; ".join(f"{p}: {', '.join(m)}" for p, m in miss.items()) + ". Nothing written")
    for p, (raw, out) in new.items():
        os.makedirs(os.path.join(bk, p))
        with open(os.path.join(bk, p, "config.yaml"), "wb") as fh:
            fh.write(raw)
        if sha(open(os.path.join(bk, p, "config.yaml"), "rb").read()) != sha(raw):
            raise SystemExit(f"{p}: backup does not match, nothing written")
    json.dump({p: {"before": sha(r), "after": sha(o)} for p, (r, o) in new.items()}, open(os.path.join(bk, "written.json"), "w"), indent=1)
    for p, (raw, out) in new.items():
        try:
            if open(cfg(p), "rb").read() != raw:
                raise OSError("config.yaml changed meanwhile")
            replace(cfg(p), out)
        except OSError as exc:
            raise SystemExit(f"{p}: {exc}. Stopped here; the bots before it are written. Undo: set_fallback.py rollback --stamp {a.stamp}")
        print(f"{p}: written")
    print(f"backup: {bk}")


def replace(path, data):
    tmp = path + ".fbtmp"
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        shutil.copymode(path, tmp)
        for n in range(5):                   # Windows: a reader may hold the file for a moment
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if n == 4:
                    raise
                time.sleep(0.3)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


if __name__ == "__main__":
    main()
