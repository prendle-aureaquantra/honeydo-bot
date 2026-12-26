"""Load config.toml and read secrets from the macOS Keychain."""
from __future__ import annotations

import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYCHAIN_CLAUDE = "honeydo-anthropic"
KEYCHAIN_EMAIL = "honeydo-email"


@dataclass
class Config:
    my_name: str = "Alex"
    partner_name: str = "Sam"
    imessage: bool = False
    handles: list[str] = field(default_factory=list)
    email: bool = False
    addresses: list[str] = field(default_factory=list)
    username: str = ""
    imap_host: str = ""
    smtp_host: str = ""
    model: str = "claude-opus-5-6"
    style: str = ""
    auto: bool = False
    partner_agreed: bool = False
    min_reviewed: int = 10
    max_per_day: int = 5
    start_hour: int = 8
    end_hour: int = 21
    port: int = 8377
    allowed_hosts: list[str] = field(default_factory=list)
    poll_seconds: int = 60
    settle_seconds: int = 45
    demo: bool = False


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "config.toml"
    if not path.exists():
        raise SystemExit(f"Missing {path}. Copy config.example.toml to config.toml and fill it in.")
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    get = lambda section, key, default: raw.get(section, {}).get(key, default)
    d = Config()
    cfg = Config(
        my_name=get("people", "my_name", d.my_name),
        partner_name=get("people", "partner_name", d.partner_name),
        imessage=get("imessage", "enabled", False) is True,
        handles=get("imessage", "partner_handles", []),
        email=get("email", "enabled", False) is True,
        addresses=[a.strip().lower() for a in get("email", "partner_addresses", [])],
        username=get("email", "username", ""),
        imap_host=get("email", "imap_host", ""),
        smtp_host=get("email", "smtp_host", ""),
        model=get("claude", "model", d.model),
        style=get("style", "notes", ""),
        # "is True" so a quoted "false" can never switch sending on.
        auto=get("auto_reply", "enabled", False) is True,
        partner_agreed=get("auto_reply", "partner_agreed", False) is True,
        min_reviewed=int(get("auto_reply", "min_reviewed", d.min_reviewed)),
        max_per_day=int(get("auto_reply", "max_per_day", d.max_per_day)),
        start_hour=int(get("auto_reply", "start_hour", d.start_hour)),
        end_hour=int(get("auto_reply", "end_hour", d.end_hour)),
        port=int(get("web", "port", d.port)),
        allowed_hosts=get("web", "allowed_hosts", []),
        poll_seconds=max(10, int(get("bot", "poll_seconds", d.poll_seconds))),
        settle_seconds=int(get("bot", "settle_seconds", d.settle_seconds)),
    )
    if not (cfg.imessage or cfg.email):
        raise SystemExit("Turn on [imessage] or [email] in config.toml.")
    if cfg.imessage and not cfg.handles:
        raise SystemExit("[imessage] needs at least one partner_handles entry.")
    if cfg.email and not (cfg.addresses and cfg.username and cfg.imap_host and cfg.smtp_host):
        raise SystemExit("[email] needs partner_addresses, username, imap_host and smtp_host.")
    return cfg


def keychain(service: str) -> str | None:
    p = subprocess.run(["security", "find-generic-password", "-s", service, "-w"],
                       capture_output=True, text=True)
    return p.stdout.strip() or None if p.returncode == 0 else None
