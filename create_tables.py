#!/usr/bin/env python3
"""
ساخت و به‌روزرسانی جدول‌های SQLite برای ربات رفرال و دریافت VPN.

استفاده:
    DATABASE_PATH=bot.sqlite3 python create_tables.py

افزودن لینک‌های سرور هنگام ساخت/به‌روزرسانی دیتابیس:
    SERVER_LINKS_200MB="https://link1,https://link2" python create_tables.py
    SERVER_LINKS_500MB="https://link3" python create_tables.py
    SERVER_LINKS_1GB="https://link4" python create_tables.py

متغیرها لینک‌ها را به‌صورت جداشده با کاما یا خط جدید قبول می‌کنند.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional for this setup script.
    load_dotenv = None

if load_dotenv:
    load_dotenv()

DEFAULT_DATABASE_PATH = "bot.sqlite3"

REWARD_PLAN_SEEDS = [
    {
        "code": "server_200mb",
        "title": "سرور ۲۰۰ مگابایت",
        "required_referrals": 5,
        "traffic_limit_mb": 200,
        "description": "با ۵ رفرال موفق قابل دریافت است.",
        "is_active": 1,
        "sort_order": 10,
    },
    {
        "code": "server_500mb",
        "title": "سرور ۵۰۰ مگابایت",
        "required_referrals": 10,
        "traffic_limit_mb": 500,
        "description": "با ۱۰ رفرال موفق قابل دریافت است.",
        "is_active": 1,
        "sort_order": 20,
    },
    {
        "code": "server_1gb",
        "title": "سرور ۱ گیگابایت",
        "required_referrals": 20,
        "traffic_limit_mb": 1024,
        "description": "با ۲۰ رفرال موفق قابل دریافت است.",
        "is_active": 1,
        "sort_order": 30,
    },
]

LEGACY_PLAN = {
    "code": "legacy_vpn",
    "title": "جایزه نسخه قبلی",
    "required_referrals": 0,
    "traffic_limit_mb": None,
    "description": "جایزه‌ای که قبل از چندمرحله‌ای شدن سیستم ثبت شده است.",
    "is_active": 0,
    "sort_order": 999,
}

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS users (
    telegram_id INTEGER PRIMARY KEY,
    username TEXT,
    first_name TEXT,
    last_name TEXT,
    referral_code TEXT NOT NULL UNIQUE,
    referred_by INTEGER,
    is_blocked INTEGER NOT NULL DEFAULT 0 CHECK (is_blocked IN (0, 1)),
    admin_note TEXT,
    joined_at TEXT NOT NULL DEFAULT (datetime('now')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (referred_by) REFERENCES users(telegram_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_users_referral_code ON users(referral_code);
CREATE INDEX IF NOT EXISTS idx_users_referred_by ON users(referred_by);

CREATE TABLE IF NOT EXISTS invite_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_telegram_id INTEGER NOT NULL,
    referral_code TEXT NOT NULL UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    revoked_at TEXT,
    FOREIGN KEY (owner_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_invite_links_owner ON invite_links(owner_telegram_id);
CREATE INDEX IF NOT EXISTS idx_invite_links_code_active ON invite_links(referral_code, is_active);

CREATE TABLE IF NOT EXISTS referrals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inviter_telegram_id INTEGER NOT NULL,
    invited_telegram_id INTEGER NOT NULL UNIQUE,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (inviter_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
    FOREIGN KEY (invited_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
    CHECK (inviter_telegram_id <> invited_telegram_id)
);

CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_telegram_id);
CREATE INDEX IF NOT EXISTS idx_referrals_invited ON referrals(invited_telegram_id);

CREATE TABLE IF NOT EXISTS reward_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    required_referrals INTEGER NOT NULL CHECK (required_referrals >= 0),
    traffic_limit_mb INTEGER CHECK (traffic_limit_mb IS NULL OR traffic_limit_mb >= 0),
    description TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_reward_plans_active ON reward_plans(is_active, sort_order, required_referrals);

CREATE TABLE IF NOT EXISTS server_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reward_plan_id INTEGER NOT NULL,
    subscription_url TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'available' CHECK (status IN ('available', 'assigned', 'disabled')),
    assigned_to_telegram_id INTEGER,
    assigned_reward_id INTEGER,
    assigned_at TEXT,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (reward_plan_id) REFERENCES reward_plans(id) ON DELETE RESTRICT,
    FOREIGN KEY (assigned_to_telegram_id) REFERENCES users(telegram_id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_server_links_available ON server_links(reward_plan_id, status, id);
CREATE INDEX IF NOT EXISTS idx_server_links_assigned_to ON server_links(assigned_to_telegram_id);

CREATE TABLE IF NOT EXISTS user_rewards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    telegram_id INTEGER NOT NULL,
    reward_plan_id INTEGER,
    server_link_id INTEGER UNIQUE,
    subscription_url TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'issued', 'cancelled', 'revoked')),
    referral_count_at_claim INTEGER NOT NULL DEFAULT 0,
    claimed_at TEXT NOT NULL DEFAULT (datetime('now')),
    fulfilled_at TEXT,
    delivered_at TEXT,
    delivery_message_id INTEGER,
    admin_note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE,
    FOREIGN KEY (reward_plan_id) REFERENCES reward_plans(id) ON DELETE SET NULL,
    FOREIGN KEY (server_link_id) REFERENCES server_links(id) ON DELETE SET NULL,
    UNIQUE (telegram_id, reward_plan_id)
);

CREATE INDEX IF NOT EXISTS idx_user_rewards_user ON user_rewards(telegram_id, status);
CREATE INDEX IF NOT EXISTS idx_user_rewards_pending ON user_rewards(status, reward_plan_id, id);

CREATE TABLE IF NOT EXISTS support_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_telegram_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'closed')),
    subject TEXT,
    last_message_at TEXT,
    closed_at TEXT,
    admin_note TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_user_status ON support_tickets(user_telegram_id, status);
CREATE INDEX IF NOT EXISTS idx_support_tickets_status_last ON support_tickets(status, last_message_at);

CREATE TABLE IF NOT EXISTS support_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    sender_type TEXT NOT NULL CHECK (sender_type IN ('user', 'admin', 'system')),
    user_telegram_id INTEGER NOT NULL,
    admin_id INTEGER,
    telegram_message_id INTEGER,
    delivered_telegram_message_id INTEGER,
    content_type TEXT NOT NULL DEFAULT 'text',
    message_text TEXT NOT NULL,
    caption TEXT,
    telegram_file_id TEXT,
    media_group_id TEXT,
    is_read_by_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_read_by_admin IN (0, 1)),
    is_delivered_to_user INTEGER NOT NULL DEFAULT 0 CHECK (is_delivered_to_user IN (0, 1)),
    delivery_attempts INTEGER NOT NULL DEFAULT 0,
    delivery_error TEXT,
    delivered_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (ticket_id) REFERENCES support_tickets(id) ON DELETE CASCADE,
    FOREIGN KEY (user_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_support_messages_ticket ON support_messages(ticket_id, created_at);
CREATE INDEX IF NOT EXISTS idx_support_messages_user ON support_messages(user_telegram_id, created_at);
CREATE INDEX IF NOT EXISTS idx_support_messages_admin_pending ON support_messages(sender_type, is_delivered_to_user, delivery_attempts, id);

CREATE TABLE IF NOT EXISTS outgoing_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_telegram_id INTEGER NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'system',
    source_id INTEGER,
    message_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed', 'cancelled')),
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    last_error TEXT,
    scheduled_at TEXT,
    sent_at TEXT,
    telegram_message_id INTEGER,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_telegram_id) REFERENCES users(telegram_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_outgoing_messages_pending ON outgoing_messages(status, scheduled_at, attempts, id);
CREATE INDEX IF NOT EXISTS idx_outgoing_messages_user ON outgoing_messages(user_telegram_id, created_at);

CREATE TABLE IF NOT EXISTS descriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_descriptions_active ON descriptions(is_active, sort_order, id);

CREATE TABLE IF NOT EXISTS bot_settings (
    key TEXT PRIMARY KEY,
    value TEXT,
    description TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

BACKFILL_INVITE_LINKS = """
INSERT OR IGNORE INTO invite_links (
    owner_telegram_id,
    referral_code,
    is_active,
    created_at
)
SELECT
    telegram_id,
    referral_code,
    1,
    COALESCE(joined_at, datetime('now'))
FROM users
WHERE referral_code IS NOT NULL AND referral_code <> '';
"""


def parse_links(raw_links: str | None) -> list[str]:
    """Parse comma-separated or newline-separated subscription links."""
    if not raw_links:
        return []

    normalized = raw_links.replace(",", "\n")
    return [link.strip() for link in normalized.splitlines() if link.strip()]


def table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table_name})")}


def ensure_columns(conn: sqlite3.Connection, table_name: str, columns: dict[str, str]) -> None:
    existing_columns = table_columns(conn, table_name)
    for column_name, column_definition in columns.items():
        if column_name not in existing_columns:
            conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_definition}")


def ensure_compatible_columns(conn: sqlite3.Connection) -> None:
    """Add columns that may be missing in older installations."""
    ensure_columns(
        conn,
        "users",
        {
            "is_blocked": "INTEGER NOT NULL DEFAULT 0 CHECK (is_blocked IN (0, 1))",
            "admin_note": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "support_messages",
        {
            "delivered_telegram_message_id": "INTEGER",
            "content_type": "TEXT NOT NULL DEFAULT 'text'",
            "caption": "TEXT",
            "telegram_file_id": "TEXT",
            "media_group_id": "TEXT",
            "delivery_attempts": "INTEGER NOT NULL DEFAULT 0",
            "delivery_error": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "server_links",
        {
            "assigned_reward_id": "INTEGER",
            "note": "TEXT",
        },
    )
    ensure_columns(
        conn,
        "user_rewards",
        {
            "delivered_at": "TEXT",
            "delivery_message_id": "INTEGER",
            "admin_note": "TEXT",
        },
    )


def seed_reward_plan(conn: sqlite3.Connection, plan: dict[str, object]) -> int:
    conn.execute(
        """
        INSERT OR IGNORE INTO reward_plans (
            code,
            title,
            required_referrals,
            traffic_limit_mb,
            description,
            is_active,
            sort_order
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            plan["code"],
            plan["title"],
            plan["required_referrals"],
            plan["traffic_limit_mb"],
            plan["description"],
            plan["is_active"],
            plan["sort_order"],
        ),
    )
    row = conn.execute(
        "SELECT id FROM reward_plans WHERE code = ?",
        (plan["code"],),
    ).fetchone()
    return int(row[0])


def seed_reward_plans(conn: sqlite3.Connection) -> dict[str, int]:
    plan_ids: dict[str, int] = {}
    for plan in REWARD_PLAN_SEEDS:
        plan_ids[str(plan["code"])] = seed_reward_plan(conn, plan)
    plan_ids[str(LEGACY_PLAN["code"])] = seed_reward_plan(conn, LEGACY_PLAN)
    return plan_ids


def seed_description(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO descriptions (slug, title, body, is_active, sort_order)
        VALUES (?, ?, ?, 1, 10)
        """,
        (
            "main",
            "توضیحات",
            "متن توضیحات هنوز توسط ادمین تنظیم نشده است. بعداً می‌توانید این متن را از پنل ادمین تغییر دهید.",
        ),
    )


def insert_server_links_for_plan(
    conn: sqlite3.Connection,
    reward_plan_id: int,
    links: list[str],
) -> int:
    inserted_links = 0
    for link in links:
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO server_links (reward_plan_id, subscription_url, status)
            VALUES (?, ?, 'available')
            """,
            (reward_plan_id, link),
        )
        inserted_links += cursor.rowcount
    return inserted_links


def seed_server_links(conn: sqlite3.Connection, plan_ids: dict[str, int]) -> int:
    inserted_links = 0
    inserted_links += insert_server_links_for_plan(
        conn,
        plan_ids["server_200mb"],
        parse_links(os.getenv("SERVER_LINKS_200MB"))
        + parse_links(os.getenv("VPN_SUBSCRIPTION_LINKS")),  # backward compatibility
    )
    inserted_links += insert_server_links_for_plan(
        conn,
        plan_ids["server_500mb"],
        parse_links(os.getenv("SERVER_LINKS_500MB")),
    )
    inserted_links += insert_server_links_for_plan(
        conn,
        plan_ids["server_1gb"],
        parse_links(os.getenv("SERVER_LINKS_1GB")),
    )
    return inserted_links


def migrate_unused_old_vpn_links(conn: sqlite3.Connection, plan_ids: dict[str, int]) -> int:
    """Copy unused links from the old vpn_links table into server_links as 200MB links."""
    if not table_exists(conn, "vpn_links"):
        return 0

    columns = table_columns(conn, "vpn_links")
    if "subscription_url" not in columns:
        return 0

    where_clause = ""
    if "is_used" in columns:
        where_clause = "WHERE is_used = 0"

    migrated = 0
    for row in conn.execute(f"SELECT subscription_url FROM vpn_links {where_clause}"):
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO server_links (reward_plan_id, subscription_url, status, note)
            VALUES (?, ?, 'available', ?)
            """,
            (plan_ids["server_200mb"], row[0], "migrated from old vpn_links table"),
        )
        migrated += cursor.rowcount
    return migrated


def backfill_legacy_rewards(conn: sqlite3.Connection, plan_ids: dict[str, int]) -> int:
    """Preserve rewards created by previous versions in user_rewards."""
    if not table_exists(conn, "rewards"):
        return 0

    columns = table_columns(conn, "rewards")
    if "telegram_id" not in columns or "subscription_url" not in columns:
        return 0

    referral_count_expr = "0"
    if "referral_count_at_reward" in columns:
        referral_count_expr = "COALESCE(referral_count_at_reward, 0)"

    created_at_expr = "datetime('now')"
    if "created_at" in columns:
        created_at_expr = "COALESCE(created_at, datetime('now'))"

    cursor = conn.execute(
        f"""
        INSERT OR IGNORE INTO user_rewards (
            telegram_id,
            reward_plan_id,
            subscription_url,
            status,
            referral_count_at_claim,
            claimed_at,
            fulfilled_at,
            created_at,
            updated_at
        )
        SELECT
            telegram_id,
            ?,
            subscription_url,
            'issued',
            {referral_count_expr},
            {created_at_expr},
            {created_at_expr},
            {created_at_expr},
            {created_at_expr}
        FROM rewards
        WHERE subscription_url IS NOT NULL AND subscription_url <> ''
        """,
        (plan_ids["legacy_vpn"],),
    )
    return cursor.rowcount if cursor.rowcount != -1 else 0


def create_database(database_path: str) -> dict[str, int]:
    """Create/update the database schema and optionally seed server links."""
    db_path = Path(database_path)
    if db_path.parent and str(db_path.parent) != ".":
        db_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        ensure_compatible_columns(conn)

        plan_ids = seed_reward_plans(conn)
        seed_description(conn)

        cursor = conn.execute(BACKFILL_INVITE_LINKS)
        backfilled_invite_links = cursor.rowcount if cursor.rowcount != -1 else 0

        inserted_links = seed_server_links(conn, plan_ids)
        migrated_old_links = migrate_unused_old_vpn_links(conn, plan_ids)
        migrated_legacy_rewards = backfill_legacy_rewards(conn, plan_ids)

        conn.commit()

    return {
        "inserted_links": inserted_links,
        "backfilled_invite_links": backfilled_invite_links,
        "migrated_old_links": migrated_old_links,
        "migrated_legacy_rewards": migrated_legacy_rewards,
    }


def main() -> None:
    database_path = os.getenv("DATABASE_PATH", DEFAULT_DATABASE_PATH)
    result = create_database(database_path)

    print(f"دیتابیس آماده است: {database_path}")
    print(f"تعداد لینک دعوت‌های قدیمی منتقل‌شده: {result['backfilled_invite_links']}")
    print(f"تعداد لینک‌های سرور جدید اضافه‌شده: {result['inserted_links']}")
    print(f"تعداد لینک‌های قدیمی منتقل‌شده به پلن ۲۰۰ مگابایت: {result['migrated_old_links']}")
    print(f"تعداد جایزه‌های قدیمی منتقل‌شده: {result['migrated_legacy_rewards']}")


if __name__ == "__main__":
    main()
