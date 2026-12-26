"""python -m honeydo demo | check | run | install | uninstall"""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import db
from .config import KEYCHAIN_CLAUDE, KEYCHAIN_EMAIL, ROOT, Config, keychain, load
from .engine import Engine

LABEL = "local.honeydo.bot"
PLIST = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"


def sources(cfg: Config) -> list:
    from .imessage import IMessage
    from .mail import Mail

    return ([IMessage(cfg.handles)] if cfg.imessage else []) + ([Mail(cfg)] if cfg.email else [])


def demo() -> None:
    from .brain import DemoBrain
    from .demo import SCRIPT, FakePhone
    from .web import make_server

    phone = FakePhone()
    eng = Engine(Config(demo=True, settle_seconds=0), db.connect(":memory:"), [phone], DemoBrain())
    eng.tick()

    def say(text):
        phone.say(text)
        eng.tick()

    for line in SCRIPT:
        say(line)
    print(f"Demo at http://localhost:{eng.cfg.port}  (Ctrl-C to stop)")
    make_server(eng, say).serve_forever()


def run() -> None:
    from .brain import ClaudeBrain
    from .web import make_server

    cfg = load()
    eng = Engine(cfg, db.connect(ROOT / "data/honeydo.db"), sources(cfg), ClaudeBrain(cfg))
    threading.Thread(target=make_server(eng).serve_forever, daemon=True).start()
    print(f"Honey-do bot running. Page: http://localhost:{cfg.port}", flush=True)
    while True:
        try:
            eng.tick()
        except Exception as e:  # keep the service alive; no message text in the log
            print(f"check failed: {type(e).__name__}", file=sys.stderr, flush=True)
        time.sleep(cfg.poll_seconds)


def check() -> None:
    """Reads only: sends nothing and makes no Claude call."""
    cfg, ok = load(), True
    for s in sources(cfg):
        try:
            s.latest()
            print(f"OK    can read {s.source}")
        except Exception as e:
            ok = False
            print(f"FIX   can't read {s.source}: {e}")
            if s.source == "text":
                print(f"      Give Full Disk Access to: {os.path.realpath(sys.executable)}")
    has_key = bool(keychain(KEYCHAIN_CLAUDE))
    print("OK    Claude key is in the Keychain" if has_key else
          "NOTE  no Claude key in the Keychain; a background service may not find another sign-in")
    if cfg.email and not keychain(KEYCHAIN_EMAIL):
        ok = False
        print("FIX   no email app password in the Keychain")
    print(f"INFO  automatic replies: {'on in config' if cfg.auto and cfg.partner_agreed else 'off'}")
    sys.exit(0 if ok else 1)


def install() -> None:
    load()
    (ROOT / "data").mkdir(mode=0o700, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [sys.executable, "-m", "honeydo", "run"], "WorkingDirectory": str(ROOT),
        "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30,
        "StandardOutPath": str(ROOT / "data/bot.log"), "StandardErrorPath": str(ROOT / "data/bot.log")}))
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], capture_output=True)
    subprocess.run(["launchctl", "bootstrap", domain, str(PLIST)], check=True)
    print("Installed. It starts whenever this user logs in. Remove it with: python -m honeydo uninstall")


def uninstall() -> None:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"], capture_output=True)
    PLIST.unlink(missing_ok=True)
    print("Removed the background service. Your data folder is untouched.")


if __name__ == "__main__":
    commands = {"demo": demo, "check": check, "run": run, "install": install, "uninstall": uninstall}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    try:
        commands[sys.argv[1]]()
    except KeyboardInterrupt:
        pass
