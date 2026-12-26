"""Read the partner's email over IMAP (read-only) and send approved replies over SMTP."""
from __future__ import annotations

import email
import email.policy
import imaplib
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import make_msgid, parseaddr, parsedate_to_datetime

from .config import KEYCHAIN_EMAIL, Config, keychain

MAX_CHARS = 6000
QUOTED = re.compile(r"\n(?:On .{5,200}wrote:|-{2,} ?Original Message|From: ).*", re.S)


def body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    text = part.get_content()
    if part.get_content_subtype() == "html":
        text = re.sub(r"(?is)<(script|style).*?</\1>", "", text)
        text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
    text = QUOTED.sub("", "\n" + text)
    return "\n".join(l for l in text.splitlines() if not l.startswith(">")).strip()


class Mail:
    source = "email"

    def __init__(self, cfg: Config):
        self.cfg = cfg

    def _password(self) -> str:
        pw = keychain(KEYCHAIN_EMAIL)
        if not pw:
            raise RuntimeError(f"No '{KEYCHAIN_EMAIL}' password in the Keychain. See the README.")
        return pw

    def _open(self):
        box = imaplib.IMAP4_SSL(self.cfg.imap_host, ssl_context=ssl.create_default_context(), timeout=30)
        box.login(self.cfg.username, self._password())
        box.select("INBOX", readonly=True)
        return box

    @staticmethod
    def _validity(box) -> str:
        return (box.response("UIDVALIDITY")[1] or [b""])[0].decode()

    def latest(self) -> str:
        box = self._open()
        try:
            uids = (box.uid("search", None, "ALL")[1][0] or b"").split()
            return f"{self._validity(box)}:{int(uids[-1]) if uids else 0}"
        finally:
            box.logout()

    def fetch(self, cursor: str) -> tuple[list[dict], str]:
        box = self._open()
        try:
            validity = self._validity(box)
            old_validity, _, last = cursor.partition(":")
            if old_validity != validity:  # mailbox was rebuilt: start from now
                uids = (box.uid("search", None, "ALL")[1][0] or b"").split()
                return [], f"{validity}:{int(uids[-1]) if uids else 0}"
            top, out = int(last), []
            for addr in self.cfg.addresses:
                found = (box.uid("search", None, "UID", f"{int(last) + 1}:*", "FROM", f'"{addr}"')[1][0] or b"").split()
                for uid in map(int, found):
                    if uid <= int(last):  # "n:*" always returns the newest message
                        continue
                    raw = box.uid("fetch", str(uid), "(BODY.PEEK[])")[1][0][1]
                    msg = email.message_from_bytes(raw, policy=email.policy.default)
                    top = max(top, uid)
                    if parseaddr(str(msg["From"]))[1].lower() not in self.cfg.addresses:
                        continue
                    try:
                        ts = parsedate_to_datetime(str(msg["Date"])).timestamp()
                    except (TypeError, ValueError):
                        ts = time.time()
                    subject = " ".join(str(msg["Subject"] or "").split())
                    text = body_text(msg)
                    if len(text) > MAX_CHARS:
                        text = text[:MAX_CHARS] + "\n[long email: the rest was left out, read it in your inbox]"
                    out.append(dict(ext_id=f"{validity}:{uid}", text=f"Subject: {subject}\n{text}", ts=ts,
                                    from_me=False, reply_ref=" ".join(str(msg["Message-ID"] or "").split()),
                                    subject=subject))
            return out, f"{validity}:{top}"
        finally:
            box.logout()

    def send(self, item, text: str) -> None:
        # Always to the configured address, never to whatever Reply-To the email named.
        msg = EmailMessage()
        msg["From"], msg["To"] = self.cfg.username, self.cfg.addresses[0]
        subject = item["subject"] or "Your message"
        msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
        msg["Message-ID"] = make_msgid(domain="honeydo.invalid")
        if item["reply_ref"]:
            msg["In-Reply-To"] = msg["References"] = item["reply_ref"]
        msg.set_content(text)
        with smtplib.SMTP_SSL(self.cfg.smtp_host, 465, context=ssl.create_default_context(), timeout=30) as s:
            s.login(self.cfg.username, self._password())
            s.send_message(msg)
