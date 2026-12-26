"""SQLite storage. Everything the bot knows lives in this one local file."""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

SCHEMA = """
create table if not exists messages(
  id integer primary key, source text not null, ext_id text not null, text text not null,
  ts real not null, from_me integer not null, reply_ref text not null default '',
  subject text not null default '', item_id integer, attempts integer not null default 0,
  unique(source, ext_id));
create table if not exists items(
  id integer primary key, source text not null, incoming text not null, last_ts real not null,
  reply_ref text not null, subject text not null, kind text not null, reason text not null,
  draft text not null, final text not null default '', note text not null default '', status text not null,
  created real not null, closed real);
create table if not exists tasks(
  id integer primary key, item_id integer, title text not null, due text not null default '',
  done integer not null default 0, created real not null);
create table if not exists examples(
  id integer primary key, incoming text not null, draft text not null, final text not null,
  created real not null);
create table if not exists state(k text primary key, v text not null);
"""
# items.status: waiting -> sending -> sent | auto_sent | failed ; or dismissed | answered | noted


def connect(path: Path | str) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not Path(path).exists():
            os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    con = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def get(con, key: str, default: str = "") -> str:
    row = con.execute("select v from state where k=?", (key,)).fetchone()
    return row["v"] if row else default


def put(con, key: str, value) -> None:
    con.execute("insert into state values(?,?) on conflict(k) do update set v=excluded.v", (key, str(value)))
