#!/usr/bin/env python3
"""Write config/bazarr/settings.toml to Bazarr. Runs once on each deploy (compose service bazarr-sync).

It writes only what is different, reads it back, and prints only the settings that are in the file. Exit 1: not written.
Env: BAZARR_API_KEY (required), BAZARR_URL (default http://bazarr:6767), SETTINGS_FILE, DRY_RUN=1, WAIT_SECONDS (default 300).
"""
import json
import os
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("BAZARR_URL", "http://bazarr:6767").rstrip("/")
KEY = os.environ["BAZARR_API_KEY"]
FILE = os.environ.get("SETTINGS_FILE", "/config/settings.toml")
DRY_RUN = os.environ.get("DRY_RUN", "") not in ("", "0", "false")
WAIT_SECONDS = int(os.environ.get("WAIT_SECONDS", "300"))


def log(msg):
    print(f"bazarr-sync: {msg}", flush=True)


def api(method, path, form=None):
    data = None if form is None else urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(f"{URL}/api/{path}", method=method, data=data, headers={"X-API-KEY": KEY})
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path}: HTTP {e.code}") from None
    return json.loads(raw) if raw else None


def live():
    deadline = time.time() + WAIT_SECONDS
    while True:
        try:
            return api("GET", "system/settings")
        except Exception as e:  # noqa: BLE001 - it still starts
            if time.time() > deadline:
                raise RuntimeError(f"Bazarr does not answer: {e}") from None
            time.sleep(3)


def differences(have, cfg):
    """[(section, name, old, new)]"""
    out = []
    for section, values in cfg["settings"].items():
        for name, new in values.items():
            if section not in have or name not in have[section]:
                raise RuntimeError(f"Bazarr has no setting {section}.{name}")
            if have[section][name] != new:
                out.append((section, name, have[section][name], new))
    now = have["general"]["enabled_providers"]
    want = now + [p for p in cfg["providers"]["enabled"] if p not in now]
    if want != now:
        out.append(("general", "enabled_providers", now, want))
    return out


def form_value(value):
    return str(value).lower() if isinstance(value, bool) else value


def main():
    with open(FILE, "rb") as f:
        cfg = tomllib.load(f)
    todo = differences(live(), cfg)
    for section, name, old, new in todo:
        log(f"{section}.{name}: {old!r} -> {new!r}")
    if todo and not DRY_RUN:
        form = []
        for section, name, _, new in todo:
            for value in new if isinstance(new, list) else [new]:
                form.append((f"settings-{section}-{name}", form_value(value)))
        api("POST", "system/settings", form)
        left = differences(live(), cfg)
        if left:
            raise RuntimeError(f"not written: {[f'{s}.{n}' for s, n, _, _ in left]}")
    log(f"{len(todo)} changes{' (dry run)' if DRY_RUN else ''}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001 - the log has the reason
        log(f"ERROR: {e}")
        sys.exit(1)
