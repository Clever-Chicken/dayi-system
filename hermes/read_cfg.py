"""Print only the non-secret keys we need from each profile's config.yaml."""
import json, os, sys
h = os.path.join(os.environ["LOCALAPPDATA"], "hermes")
sys.path.insert(0, os.path.join(h, "hermes-agent"))
import hermes_bootstrap  # noqa
import hermes_yaml as yaml
out = {}
for p in ["default", "bot2", "bot3", "bot4", "bot5"]:
    f = os.path.join(h, "config.yaml") if p == "default" else os.path.join(h, "profiles", p, "config.yaml")
    if not os.path.exists(f): continue
    d = yaml.safe_load(open(f, encoding="utf-8")) if hasattr(yaml, "safe_load") else None
    if d is None:
        from ruamel.yaml import YAML; d = YAML(typ="safe").load(open(f, encoding="utf-8"))
    pl = d.get("plugins") or {}
    out[p] = {"plugins": {k: pl.get(k) for k in ("enabled", "disabled", "isolation")},
              "model": (d.get("model") or {}).get("default") if isinstance(d.get("model"), dict) else d.get("model"),
              "key_env": (d.get("model") or {}).get("key_env") if isinstance(d.get("model"), dict) else None,   # the variable's name
              "fallback": [(e.get("model"), e.get("key_env")) for e in d.get("fallback_providers") or []],
              "api_max_retries": (d.get("agent") or {}).get("api_max_retries"),
              "mute_notices": (d.get("display") or {}).get("suppress_warning_notifications"),
              "busy": (d.get("display") or {}).get("busy_input_mode"),
              "retention": (d.get("sessions") or {}).get("retention_days")}
print(json.dumps(out, ensure_ascii=False, indent=1))
