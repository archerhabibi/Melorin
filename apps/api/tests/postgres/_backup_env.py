"""Shared fixtures for the backup/restore engine tests: a scratch PostgreSQL database, an age key pair, storage and backup folders."""

from __future__ import annotations

import os
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from melorin.backup import signing
from melorin.backup.config import BackupConfig
from melorin.backup.pg import parse_database_url

ADMIN_URL = os.environ.get("TEST_PG_ADMIN_URL")
needs_pg = pytest.mark.skipif(not ADMIN_URL, reason="TEST_PG_ADMIN_URL not set")

SEED_SQL = """
create table alembic_version (version_num varchar(32) primary key);
insert into alembic_version values ('0001_initial_baseline');
-- the tables of revision 0001 exactly as the baseline builds them (minus the foreign keys to tables this seed does not have): a restored 0001
-- backup is upgraded to head, and migration 0002 needs backup_runs, migration 0003 needs tickets, migration 0004 needs stores,
-- migration 0005 needs orders, migration 0006 needs servers and the two columns (with their keys and indexes) that point at it,
-- migration 0007 reads panels.kind and each slot's target, migration 0008 moves bundle_members and orders.selected_panel_id,
-- migration 0009 reads orders.kind, status and bundle_id, migration 0011 extends account_returns (keys to users.id and ledger_transactions.id)
-- and backfills orders from total and reseller_cost, migration 0012 adds a column to ticket_messages
create table backup_runs (
  status varchar(20) not null, location varchar(300), size bigint, details text,
  target varchar(12) not null default 'melorin', id uuid primary key, created_at timestamptz not null default now()
);
create table tickets (
  user_id uuid not null, store_id uuid not null, number varchar(6) not null, subject varchar(200) not null, status varchar(20) not null,
  priority varchar(10) not null default 'normal', department varchar(50), id uuid primary key,
  updated_at timestamptz not null default now(), created_at timestamptz not null default now()
);
create table ticket_messages (
  ticket_id uuid not null constraint fk_ticket_messages_ticket_id_tickets references tickets (id), author_id uuid not null,
  is_staff boolean not null, is_internal boolean not null default false, body text not null, edited_at timestamptz,
  attachment_id uuid, id uuid constraint pk_ticket_messages primary key, created_at timestamptz not null default now()
);
create index ix_ticket_messages_ticket_id on ticket_messages (ticket_id);
create table stores (id uuid primary key);
create table ledger_transactions (id uuid primary key);
create table panels (id uuid constraint pk_panels primary key, kind varchar(20) not null);
create table servers (
  id uuid constraint pk_servers primary key,
  panel_id uuid not null constraint fk_servers_panel_id_panels references panels (id),
  target json, created_at timestamptz not null default now()
);
create index ix_servers_panel_id on servers (panel_id);
create table bundles (id uuid constraint pk_bundles primary key);
create table bundle_members (
  bundle_id uuid not null constraint fk_bundle_members_bundle_id_bundles references bundles (id) on delete cascade,
  panel_id uuid not null constraint fk_bundle_members_panel_id_panels references panels (id),
  is_enabled boolean not null, sales_limit integer, sold_count integer not null, sort integer not null, label varchar(80),
  id uuid constraint pk_bundle_members primary key,
  updated_at timestamptz not null default now(), created_at timestamptz not null default now()
);
create table orders (
  id uuid primary key,
  kind varchar(20) not null,
  status varchar(30) not null,
  total bigint not null,
  reseller_cost bigint,
  bundle_id uuid constraint fk_orders_bundle_id_bundles references bundles (id),
  selected_panel_id uuid constraint fk_orders_selected_panel_id_panels references panels (id),
  allocated_server_id uuid constraint fk_orders_allocated_server_id_servers references servers (id)
);
create table vpn_accounts (
  id uuid primary key,
  server_id uuid constraint fk_vpn_accounts_server_id_servers references servers (id)
);
create index ix_vpn_accounts_server_id on vpn_accounts (server_id);
create table users (id uuid primary key default gen_random_uuid(), email text not null);
insert into users (email) select 'u' || g || '@example.test' from generate_series(1, 7) g;
create table account_returns (
  user_id uuid not null constraint fk_account_returns_user_id_users references users (id),
  store_id uuid not null constraint fk_account_returns_store_id_stores references stores (id),
  order_id uuid not null constraint fk_account_returns_order_id_orders references orders (id),
  vpn_account_id uuid not null constraint fk_account_returns_vpn_account_id_vpn_accounts references vpn_accounts (id),
  used_bytes bigint not null, limit_bytes bigint not null, amount bigint not null,
  id uuid constraint pk_account_returns primary key, created_at timestamptz not null default now(),
  constraint uq_account_returns_order_id unique (order_id)
);
create index ix_account_returns_store_id on account_returns (store_id);
create index ix_account_returns_user_id on account_returns (user_id);
create index ix_account_returns_vpn_account_id on account_returns (vpn_account_id);
create table receipts (id serial primary key, storage_key text not null, secret text);
insert into receipts (storage_key, secret) values ('aa/one', 'enc-1'), ('bb/two', 'enc-2'), ('cc/three', 'enc-3');
"""


def head_revision() -> str:
    """The revision of the code's alembic head (the seed below is deliberately the first revision, i.e. 'upgradable')."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    root = Path(__file__).resolve().parents[2]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "alembic"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    assert head
    return head


def make_signing_key(path: Path) -> bytes:
    """Write a fresh Ed25519 signing key (PEM, like ``openssl genpkey -algorithm ed25519``) and return its PUBLIC half."""
    key = Ed25519PrivateKey.generate()
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    path.chmod(0o600)
    return signing.public_bytes(key)


def add_verify_key(identity: Path, public: bytes) -> None:
    """What ``melorin install`` does: the verify key becomes a comment line of the age identity file, which age ignores."""
    with identity.open("a", encoding="utf-8") as fh:
        fh.write(f"{signing.VERIFY_KEY_LINE} {signing.encode_verify_key(public)}\n")


@dataclass
class Env:
    cfg: BackupConfig
    db_name: str
    admin_url: str
    identity: Path
    storage_files: dict[str, bytes]
    public_key: bytes = b""


def _plain(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://")


def _url_for(admin_url: str, db: str) -> str:
    t = parse_database_url(admin_url)
    return f"postgresql://{t.user}:{t.password}@{t.host}:{t.port}/{db}"


async def _admin_exec(admin_url: str, sql: str) -> None:
    conn = await asyncpg.connect(**parse_database_url(_plain(admin_url)).connect_kwargs())  # type: ignore[arg-type]
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def env(tmp_path: Path):
    assert ADMIN_URL
    db = "melorin_bk_" + uuid.uuid4().hex[:10]
    await _admin_exec(ADMIN_URL, f'create database "{db}"')
    url = _url_for(ADMIN_URL, db)
    seed = await asyncpg.connect(**parse_database_url(url).connect_kwargs())  # type: ignore[arg-type]
    try:
        await seed.execute(SEED_SQL)
    finally:
        await seed.close()
    identity = tmp_path / "identity.txt"
    subprocess.run(["age-keygen", "-o", str(identity)], check=True, capture_output=True)
    recipients = tmp_path / "recipients.txt"
    recipients.write_text(subprocess.run(["age-keygen", "-y", str(identity)], check=True, capture_output=True, text=True).stdout)
    public_key = make_signing_key(tmp_path / "signing.key")
    add_verify_key(identity, public_key)
    storage = tmp_path / "var" / "storage"
    files = {"aa/one": b"receipt-one-bytes", "bb/two": b"\x89PNG\r\n" + os.urandom(2048), "cc/three": b"third"}
    for rel, data in files.items():
        (storage / rel).parent.mkdir(parents=True, exist_ok=True)
        (storage / rel).write_bytes(data)
    cfg = BackupConfig(
        database_url=url,
        storage_dir=storage,
        backup_dir=tmp_path / "var" / "backups",
        recipient_file=recipients,
        signing_key_file=tmp_path / "signing.key",
        encryption_key=Fernet.generate_key().decode(),
        encryption_key_previous=(Fernet.generate_key().decode(),),
    )
    yield Env(cfg=cfg, db_name=db, admin_url=ADMIN_URL, identity=identity, storage_files=files, public_key=public_key)
    conn = await asyncpg.connect(**parse_database_url(_plain(ADMIN_URL)).connect_kwargs())  # type: ignore[arg-type]
    try:  # restore tests leave renamed copies (<db>_pre_restore_*, ...): drop everything that starts with this test's name
        for row in await conn.fetch("select datname from pg_database where datname like $1", db + "%"):
            await conn.execute(f'drop database if exists "{row["datname"]}" with (force)')
    finally:
        await conn.close()
