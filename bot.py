#!/usr/bin/env python3
"""
ربات تلگرام رفرال و دریافت لینک VPN.

قابلیت‌ها:
- هر کاربر یک لینک دعوت اختصاصی ثابت دارد.
- هر رفرال موفق ۱ امتیاز محسوب می‌شود.
- پلن‌های پاداش از جدول reward_plans خوانده می‌شوند.
- لینک‌های VPN از جدول server_links به کاربران واجد شرایط اختصاص داده می‌شوند.
- پیام‌های پشتیبانی در دیتابیس ذخیره می‌شوند و برای پنل ادمین آینده آماده هستند.
- پاسخ‌های ادمین و پیام‌های خروجی از طریق صف دیتابیس توسط ربات برای کاربر ارسال می‌شوند.
"""

from __future__ import annotations

import logging
import os
import secrets
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

from telegram import ReplyKeyboardMarkup, Update, User
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional at runtime.
    load_dotenv = None

if load_dotenv:
    load_dotenv()

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
)
logger = logging.getLogger(__name__)

DATABASE_PATH = os.getenv("DATABASE_PATH", "bot.sqlite3")
ADMIN_CHAT_ID_RAW = os.getenv("ADMIN_CHAT_ID", "").strip()
ADMIN_CHAT_ID = int(ADMIN_CHAT_ID_RAW) if ADMIN_CHAT_ID_RAW else None
OUTBOX_POLL_SECONDS = max(5, int(os.getenv("OUTBOX_POLL_SECONDS", "10")))

BUTTON_INVITE_LINK = "🔗 لینک دعوت من"
BUTTON_POINTS = "📊 امتیازهای من"
BUTTON_GET_SERVER = "🎁 دریافت سرور"
BUTTON_MY_SERVERS = "🧾 سرورهای من"
BUTTON_SUPPORT = "💬 پشتیبانی"
BUTTON_DESCRIPTION = "ℹ️ توضیحات"
BUTTON_CANCEL = "❌ لغو"

MAIN_BUTTONS = {
    BUTTON_INVITE_LINK,
    BUTTON_POINTS,
    BUTTON_GET_SERVER,
    BUTTON_MY_SERVERS,
    BUTTON_SUPPORT,
    BUTTON_DESCRIPTION,
}

MAIN_MENU_MARKUP = ReplyKeyboardMarkup(
    [
        [BUTTON_INVITE_LINK, BUTTON_POINTS],
        [BUTTON_GET_SERVER, BUTTON_MY_SERVERS],
        [BUTTON_SUPPORT, BUTTON_DESCRIPTION],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="یکی از گزینه‌ها را انتخاب کنید",
)

CANCEL_MARKUP = ReplyKeyboardMarkup(
    [[BUTTON_CANCEL]],
    resize_keyboard=True,
    one_time_keyboard=True,
    input_field_placeholder="پیام خود را بنویسید یا لغو کنید",
)

PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


@dataclass(frozen=True)
class StartResult:
    user_created: bool
    referral_recorded: bool
    invalid_referral_code: bool
    existing_user_with_referral_code: bool
    own_referral_code: str
    own_referral_count: int
    inviter_id: int | None
    inviter_referral_count: int | None


@dataclass(frozen=True)
class UserStatus:
    referral_code: str
    referral_count: int
    user_created: bool = False


@dataclass(frozen=True)
class RewardClaimItem:
    plan_id: int
    plan_title: str
    required_referrals: int
    status: str
    subscription_url: str | None = None
    is_new: bool = False


@dataclass(frozen=True)
class RewardClaimSummary:
    referral_count: int
    items: list[RewardClaimItem] = field(default_factory=list)

    @property
    def new_pending_items(self) -> list[RewardClaimItem]:
        return [item for item in self.items if item.status == "pending" and item.is_new]


@dataclass(frozen=True)
class SupportMessageResult:
    ticket_id: int
    support_message_id: int


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def fa_number(value: int | str) -> str:
    return str(value).translate(PERSIAN_DIGITS)


@contextmanager
def db_transaction() -> Any:
    conn = sqlite3.connect(DATABASE_PATH, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def assert_schema_exists() -> None:
    required_tables = {
        "users",
        "invite_links",
        "referrals",
        "reward_plans",
        "server_links",
        "user_rewards",
        "support_tickets",
        "support_messages",
        "outgoing_messages",
        "descriptions",
    }

    with sqlite3.connect(DATABASE_PATH) as conn:
        rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()

    existing_tables = {row[0] for row in rows}
    missing_tables = sorted(required_tables - existing_tables)
    if missing_tables:
        missing = ", ".join(missing_tables)
        raise RuntimeError(
            f"ساختار دیتابیس کامل نیست. جدول‌های جاافتاده: {missing}. "
            "لطفاً یک بار این دستور را اجرا کنید: python create_tables.py"
        )


def count_referrals(conn: sqlite3.Connection, telegram_id: int) -> int:
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM referrals WHERE inviter_telegram_id = ?",
        (telegram_id,),
    ).fetchone()
    return int(row["total"])


def create_unique_referral_code(conn: sqlite3.Connection) -> str:
    for _ in range(20):
        code = secrets.token_urlsafe(8).rstrip("=")
        user_exists = conn.execute(
            "SELECT 1 FROM users WHERE referral_code = ?",
            (code,),
        ).fetchone()
        invite_exists = conn.execute(
            "SELECT 1 FROM invite_links WHERE referral_code = ?",
            (code,),
        ).fetchone()
        if not user_exists and not invite_exists:
            return code
    raise RuntimeError("Could not generate a unique referral code")


def ensure_invite_link(
    conn: sqlite3.Connection,
    owner_telegram_id: int,
    referral_code: str,
) -> None:
    conn.execute(
        """
        INSERT OR IGNORE INTO invite_links (
            owner_telegram_id,
            referral_code,
            is_active,
            created_at
        ) VALUES (?, ?, 1, ?)
        """,
        (owner_telegram_id, referral_code, now_utc()),
    )


def find_inviter_by_referral_code(
    conn: sqlite3.Connection,
    referral_code: str,
    invited_telegram_id: int,
) -> tuple[int | None, bool]:
    """Return (inviter_id, invalid_code)."""
    invite_row = conn.execute(
        """
        SELECT owner_telegram_id
        FROM invite_links
        WHERE referral_code = ? AND is_active = 1
        """,
        (referral_code,),
    ).fetchone()

    inviter_id = int(invite_row["owner_telegram_id"]) if invite_row else None

    if inviter_id is None:
        user_row = conn.execute(
            "SELECT telegram_id FROM users WHERE referral_code = ?",
            (referral_code,),
        ).fetchone()
        inviter_id = int(user_row["telegram_id"]) if user_row else None

    if inviter_id is None:
        return None, True

    if inviter_id == invited_telegram_id:
        return None, True

    return inviter_id, False


def register_or_update_user(tg_user: User, start_referral_code: str | None) -> StartResult:
    telegram_id = tg_user.id
    username = tg_user.username
    first_name = tg_user.first_name
    last_name = tg_user.last_name
    current_time = now_utc()

    with db_transaction() as conn:
        existing_user = conn.execute(
            "SELECT * FROM users WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()

        user_created = False
        referral_recorded = False
        invalid_referral_code = False
        existing_user_with_referral_code = False
        inviter_id = None
        inviter_referral_count = None

        if existing_user:
            own_referral_code = existing_user["referral_code"]
            conn.execute(
                """
                UPDATE users
                SET username = ?, first_name = ?, last_name = ?, updated_at = ?
                WHERE telegram_id = ?
                """,
                (username, first_name, last_name, current_time, telegram_id),
            )
            ensure_invite_link(conn, telegram_id, own_referral_code)
            if start_referral_code:
                existing_user_with_referral_code = True
        else:
            user_created = True
            own_referral_code = create_unique_referral_code(conn)

            if start_referral_code:
                inviter_id, invalid_referral_code = find_inviter_by_referral_code(
                    conn,
                    start_referral_code,
                    telegram_id,
                )

            conn.execute(
                """
                INSERT INTO users (
                    telegram_id,
                    username,
                    first_name,
                    last_name,
                    referral_code,
                    referred_by,
                    joined_at,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    telegram_id,
                    username,
                    first_name,
                    last_name,
                    own_referral_code,
                    inviter_id,
                    current_time,
                    current_time,
                ),
            )
            ensure_invite_link(conn, telegram_id, own_referral_code)

            if inviter_id:
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO referrals (
                        inviter_telegram_id,
                        invited_telegram_id,
                        created_at
                    ) VALUES (?, ?, ?)
                    """,
                    (inviter_id, telegram_id, current_time),
                )
                referral_recorded = cursor.rowcount == 1
                inviter_referral_count = count_referrals(conn, inviter_id)

        own_referral_count = count_referrals(conn, telegram_id)

        return StartResult(
            user_created=user_created,
            referral_recorded=referral_recorded,
            invalid_referral_code=invalid_referral_code,
            existing_user_with_referral_code=existing_user_with_referral_code,
            own_referral_code=own_referral_code,
            own_referral_count=own_referral_count,
            inviter_id=inviter_id,
            inviter_referral_count=inviter_referral_count,
        )


def ensure_user_exists_in_conn(conn: sqlite3.Connection, tg_user: User) -> UserStatus:
    current_time = now_utc()
    user = conn.execute(
        "SELECT * FROM users WHERE telegram_id = ?",
        (tg_user.id,),
    ).fetchone()

    user_created = False
    if user:
        referral_code = user["referral_code"]
        conn.execute(
            """
            UPDATE users
            SET username = ?, first_name = ?, last_name = ?, updated_at = ?
            WHERE telegram_id = ?
            """,
            (tg_user.username, tg_user.first_name, tg_user.last_name, current_time, tg_user.id),
        )
    else:
        user_created = True
        referral_code = create_unique_referral_code(conn)
        conn.execute(
            """
            INSERT INTO users (
                telegram_id,
                username,
                first_name,
                last_name,
                referral_code,
                joined_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tg_user.id,
                tg_user.username,
                tg_user.first_name,
                tg_user.last_name,
                referral_code,
                current_time,
                current_time,
            ),
        )

    ensure_invite_link(conn, tg_user.id, referral_code)
    referral_count = count_referrals(conn, tg_user.id)

    return UserStatus(
        referral_code=referral_code,
        referral_count=referral_count,
        user_created=user_created,
    )


def ensure_user_exists(tg_user: User) -> UserStatus:
    with db_transaction() as conn:
        return ensure_user_exists_in_conn(conn, tg_user)


def make_invite_link(bot_username: str, referral_code: str) -> str:
    return f"https://t.me/{bot_username}?start={quote(referral_code)}"


async def get_bot_username(context: ContextTypes.DEFAULT_TYPE) -> str:
    username = context.application.bot_data.get("bot_username")
    if username:
        return str(username)

    me = await context.bot.get_me()
    if not me.username:
        raise RuntimeError("The bot account does not have a username.")
    context.application.bot_data["bot_username"] = me.username
    return me.username


def fetch_active_reward_plans(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        conn.execute(
            """
            SELECT *
            FROM reward_plans
            WHERE is_active = 1
            ORDER BY sort_order, required_referrals, id
            """
        ).fetchall()
    )


def fetch_user_reward_map(conn: sqlite3.Connection, telegram_id: int) -> dict[int, sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT *
        FROM user_rewards
        WHERE telegram_id = ? AND reward_plan_id IS NOT NULL
        """,
        (telegram_id,),
    ).fetchall()
    return {int(row["reward_plan_id"]): row for row in rows}


def reward_plan_lines(plans: list[sqlite3.Row]) -> list[str]:
    lines = []
    for plan in plans:
        lines.append(
            f"• {fa_number(plan['required_referrals'])} رفرال: {plan['title']}"
        )
    return lines


def build_reward_overview_lines(
    referral_count: int,
    plans: list[sqlite3.Row],
    rewards_by_plan: dict[int, sqlite3.Row],
) -> list[str]:
    lines = ["وضعیت پاداش‌ها:"]
    for plan in plans:
        plan_id = int(plan["id"])
        required = int(plan["required_referrals"])
        reward = rewards_by_plan.get(plan_id)
        if reward and reward["status"] == "issued":
            marker = "✅ دریافت شده"
        elif reward and reward["status"] == "pending":
            marker = "⏳ در انتظار آماده‌سازی"
        elif referral_count >= required:
            marker = "🎁 قابل دریافت"
        else:
            remaining = required - referral_count
            marker = f"🔒 نیاز به {fa_number(remaining)} رفرال دیگر"
        lines.append(f"• {plan['title']} - {marker}")
    return lines


def get_invite_status(telegram_id: int) -> tuple[str, int, list[str], list[str]]:
    with db_transaction() as conn:
        user = conn.execute(
            "SELECT referral_code FROM users WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()
        if not user:
            raise RuntimeError("user_not_found")
        referral_count = count_referrals(conn, telegram_id)
        plans = fetch_active_reward_plans(conn)
        rewards_by_plan = fetch_user_reward_map(conn, telegram_id)
        plan_lines = reward_plan_lines(plans)
        overview_lines = build_reward_overview_lines(referral_count, plans, rewards_by_plan)
        return user["referral_code"], referral_count, plan_lines, overview_lines


def claim_available_rewards(telegram_id: int) -> RewardClaimSummary:
    current_time = now_utc()
    items: list[RewardClaimItem] = []

    with db_transaction() as conn:
        user = conn.execute(
            "SELECT telegram_id FROM users WHERE telegram_id = ?",
            (telegram_id,),
        ).fetchone()
        if not user:
            raise RuntimeError("user_not_found")

        referral_count = count_referrals(conn, telegram_id)
        plans = fetch_active_reward_plans(conn)
        rewards_by_plan = fetch_user_reward_map(conn, telegram_id)

        for plan in plans:
            plan_id = int(plan["id"])
            required_referrals = int(plan["required_referrals"])
            existing_reward = rewards_by_plan.get(plan_id)

            if referral_count < required_referrals:
                items.append(
                    RewardClaimItem(
                        plan_id=plan_id,
                        plan_title=plan["title"],
                        required_referrals=required_referrals,
                        status="locked",
                    )
                )
                continue

            if existing_reward:
                items.append(
                    RewardClaimItem(
                        plan_id=plan_id,
                        plan_title=plan["title"],
                        required_referrals=required_referrals,
                        status=existing_reward["status"],
                        subscription_url=existing_reward["subscription_url"],
                        is_new=False,
                    )
                )
                continue

            link_row = conn.execute(
                """
                SELECT id, subscription_url
                FROM server_links
                WHERE reward_plan_id = ? AND status = 'available'
                ORDER BY id
                LIMIT 1
                """,
                (plan_id,),
            ).fetchone()

            if link_row:
                cursor = conn.execute(
                    """
                    INSERT INTO user_rewards (
                        telegram_id,
                        reward_plan_id,
                        server_link_id,
                        subscription_url,
                        status,
                        referral_count_at_claim,
                        claimed_at,
                        fulfilled_at,
                        created_at,
                        updated_at
                    ) VALUES (?, ?, ?, ?, 'issued', ?, ?, ?, ?, ?)
                    """,
                    (
                        telegram_id,
                        plan_id,
                        link_row["id"],
                        link_row["subscription_url"],
                        referral_count,
                        current_time,
                        current_time,
                        current_time,
                        current_time,
                    ),
                )
                reward_id = cursor.lastrowid
                conn.execute(
                    """
                    UPDATE server_links
                    SET status = 'assigned',
                        assigned_to_telegram_id = ?,
                        assigned_reward_id = ?,
                        assigned_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (telegram_id, reward_id, current_time, current_time, link_row["id"]),
                )
                items.append(
                    RewardClaimItem(
                        plan_id=plan_id,
                        plan_title=plan["title"],
                        required_referrals=required_referrals,
                        status="issued",
                        subscription_url=link_row["subscription_url"],
                        is_new=True,
                    )
                )
            else:
                conn.execute(
                    """
                    INSERT INTO user_rewards (
                        telegram_id,
                        reward_plan_id,
                        status,
                        referral_count_at_claim,
                        claimed_at,
                        created_at,
                        updated_at
                    ) VALUES (?, ?, 'pending', ?, ?, ?, ?)
                    """,
                    (telegram_id, plan_id, referral_count, current_time, current_time, current_time),
                )
                items.append(
                    RewardClaimItem(
                        plan_id=plan_id,
                        plan_title=plan["title"],
                        required_referrals=required_referrals,
                        status="pending",
                        is_new=True,
                    )
                )

    return RewardClaimSummary(referral_count=referral_count, items=items)


def fetch_user_servers(telegram_id: int) -> list[sqlite3.Row]:
    with db_transaction() as conn:
        rows = conn.execute(
            """
            SELECT
                ur.*,
                COALESCE(rp.title, 'سرور') AS plan_title,
                COALESCE(rp.required_referrals, 0) AS required_referrals,
                COALESCE(rp.sort_order, 9999) AS plan_sort_order
            FROM user_rewards ur
            LEFT JOIN reward_plans rp ON rp.id = ur.reward_plan_id
            WHERE ur.telegram_id = ?
            ORDER BY plan_sort_order, ur.claimed_at, ur.id
            """,
            (telegram_id,),
        ).fetchall()
    return list(rows)


def fetch_descriptions() -> list[sqlite3.Row]:
    with db_transaction() as conn:
        rows = conn.execute(
            """
            SELECT title, body
            FROM descriptions
            WHERE is_active = 1
            ORDER BY sort_order, id
            """
        ).fetchall()
    return list(rows)


def get_or_create_open_ticket(conn: sqlite3.Connection, telegram_id: int) -> int:
    row = conn.execute(
        """
        SELECT id
        FROM support_tickets
        WHERE user_telegram_id = ? AND status IN ('open', 'answered')
        ORDER BY id DESC
        LIMIT 1
        """,
        (telegram_id,),
    ).fetchone()
    if row:
        return int(row["id"])

    cursor = conn.execute(
        """
        INSERT INTO support_tickets (
            user_telegram_id,
            status,
            subject,
            last_message_at,
            created_at,
            updated_at
        ) VALUES (?, 'open', ?, ?, ?, ?)
        """,
        (telegram_id, "گفت‌وگوی پشتیبانی", now_utc(), now_utc(), now_utc()),
    )
    return int(cursor.lastrowid)


def extract_file_id(message: Any) -> tuple[str, str | None]:
    if getattr(message, "photo", None):
        return "photo", message.photo[-1].file_id
    for content_type in ("document", "video", "voice", "audio", "animation", "sticker"):
        obj = getattr(message, content_type, None)
        if obj:
            return content_type, getattr(obj, "file_id", None)
    return "text", None


def store_support_message(tg_user: User, message: Any) -> SupportMessageResult:
    current_time = now_utc()
    content_type, file_id = extract_file_id(message)
    text = (getattr(message, "text", None) or "").strip()
    caption = (getattr(message, "caption", None) or "").strip() or None
    message_text = text or caption or "پیام غیرمتنی ارسال شد."
    media_group_id = getattr(message, "media_group_id", None)
    telegram_message_id = getattr(message, "message_id", None)

    with db_transaction() as conn:
        ensure_user_exists_in_conn(conn, tg_user)
        ticket_id = get_or_create_open_ticket(conn, tg_user.id)
        cursor = conn.execute(
            """
            INSERT INTO support_messages (
                ticket_id,
                sender_type,
                user_telegram_id,
                telegram_message_id,
                content_type,
                message_text,
                caption,
                telegram_file_id,
                media_group_id,
                created_at,
                updated_at
            ) VALUES (?, 'user', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                tg_user.id,
                telegram_message_id,
                content_type,
                message_text,
                caption,
                file_id,
                media_group_id,
                current_time,
                current_time,
            ),
        )
        support_message_id = int(cursor.lastrowid)
        conn.execute(
            """
            UPDATE support_tickets
            SET status = 'open', last_message_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (current_time, current_time, ticket_id),
        )

    return SupportMessageResult(ticket_id=ticket_id, support_message_id=support_message_id)


def fulfill_pending_rewards_once() -> int:
    current_time = now_utc()
    fulfilled_count = 0

    with db_transaction() as conn:
        pending_rewards = conn.execute(
            """
            SELECT
                ur.id AS reward_id,
                ur.telegram_id,
                ur.reward_plan_id,
                rp.title AS plan_title
            FROM user_rewards ur
            JOIN reward_plans rp ON rp.id = ur.reward_plan_id
            WHERE ur.status = 'pending'
            ORDER BY rp.sort_order, ur.id
            LIMIT 50
            """
        ).fetchall()

        for reward in pending_rewards:
            link_row = conn.execute(
                """
                SELECT id, subscription_url
                FROM server_links
                WHERE reward_plan_id = ? AND status = 'available'
                ORDER BY id
                LIMIT 1
                """,
                (reward["reward_plan_id"],),
            ).fetchone()
            if not link_row:
                continue

            conn.execute(
                """
                UPDATE user_rewards
                SET server_link_id = ?,
                    subscription_url = ?,
                    status = 'issued',
                    fulfilled_at = ?,
                    updated_at = ?
                WHERE id = ? AND status = 'pending'
                """,
                (
                    link_row["id"],
                    link_row["subscription_url"],
                    current_time,
                    current_time,
                    reward["reward_id"],
                ),
            )
            conn.execute(
                """
                UPDATE server_links
                SET status = 'assigned',
                    assigned_to_telegram_id = ?,
                    assigned_reward_id = ?,
                    assigned_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    reward["telegram_id"],
                    reward["reward_id"],
                    current_time,
                    current_time,
                    link_row["id"],
                ),
            )
            conn.execute(
                """
                INSERT INTO outgoing_messages (
                    user_telegram_id,
                    source_type,
                    source_id,
                    message_text,
                    status,
                    created_at,
                    updated_at
                ) VALUES (?, 'reward', ?, ?, 'pending', ?, ?)
                """,
                (
                    reward["telegram_id"],
                    reward["reward_id"],
                    (
                        "✅ سرور درخواستی شما آماده شد.\n\n"
                        f"پلن: {reward['plan_title']}\n"
                        f"لینک اشتراک:\n{link_row['subscription_url']}"
                    ),
                    current_time,
                    current_time,
                ),
            )
            fulfilled_count += 1

    return fulfilled_count


async def deliver_outgoing_messages(context: ContextTypes.DEFAULT_TYPE) -> int:
    delivered_count = 0

    with db_transaction() as conn:
        messages = conn.execute(
            """
            SELECT *
            FROM outgoing_messages
            WHERE status = 'pending'
              AND attempts < max_attempts
              AND (scheduled_at IS NULL OR scheduled_at <= ?)
            ORDER BY id
            LIMIT 20
            """,
            (now_utc(),),
        ).fetchall()

    for queued_message in messages:
        try:
            sent_message = await context.bot.send_message(
                chat_id=queued_message["user_telegram_id"],
                text=queued_message["message_text"],
                reply_markup=MAIN_MENU_MARKUP,
            )
            with db_transaction() as conn:
                conn.execute(
                    """
                    UPDATE outgoing_messages
                    SET status = 'sent',
                        attempts = attempts + 1,
                        sent_at = ?,
                        telegram_message_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now_utc(), sent_message.message_id, now_utc(), queued_message["id"]),
                )
            delivered_count += 1
        except Exception as exc:  # pragma: no cover - depends on Telegram API
            logger.exception("Could not deliver outgoing message %s", queued_message["id"])
            with db_transaction() as conn:
                conn.execute(
                    """
                    UPDATE outgoing_messages
                    SET attempts = attempts + 1,
                        status = CASE WHEN attempts + 1 >= max_attempts THEN 'failed' ELSE 'pending' END,
                        last_error = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (str(exc)[:1000], now_utc(), queued_message["id"]),
                )

    return delivered_count


async def deliver_admin_support_replies(context: ContextTypes.DEFAULT_TYPE) -> int:
    delivered_count = 0

    with db_transaction() as conn:
        replies = conn.execute(
            """
            SELECT *
            FROM support_messages
            WHERE sender_type = 'admin'
              AND is_delivered_to_user = 0
              AND delivery_attempts < 5
            ORDER BY id
            LIMIT 20
            """
        ).fetchall()

    for reply in replies:
        try:
            sent_message = await context.bot.send_message(
                chat_id=reply["user_telegram_id"],
                text=f"💬 پاسخ پشتیبانی:\n\n{reply['message_text']}",
                reply_markup=MAIN_MENU_MARKUP,
            )
            with db_transaction() as conn:
                conn.execute(
                    """
                    UPDATE support_messages
                    SET is_delivered_to_user = 1,
                        delivery_attempts = delivery_attempts + 1,
                        delivered_at = ?,
                        delivered_telegram_message_id = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now_utc(), sent_message.message_id, now_utc(), reply["id"]),
                )
                conn.execute(
                    """
                    UPDATE support_tickets
                    SET status = 'answered', updated_at = ?
                    WHERE id = ? AND status <> 'closed'
                    """,
                    (now_utc(), reply["ticket_id"]),
                )
            delivered_count += 1
        except Exception as exc:  # pragma: no cover - depends on Telegram API
            logger.exception("Could not deliver admin support reply %s", reply["id"])
            with db_transaction() as conn:
                conn.execute(
                    """
                    UPDATE support_messages
                    SET delivery_attempts = delivery_attempts + 1,
                        delivery_error = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (str(exc)[:1000], now_utc(), reply["id"]),
                )

    return delivered_count


async def background_jobs(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        fulfilled = fulfill_pending_rewards_once()
        delivered_support = await deliver_admin_support_replies(context)
        delivered_outgoing = await deliver_outgoing_messages(context)
        if fulfilled or delivered_support or delivered_outgoing:
            logger.info(
                "Background jobs: fulfilled=%s, support_replies=%s, outgoing=%s",
                fulfilled,
                delivered_support,
                delivered_outgoing,
            )
    except Exception:
        logger.exception("Background job failed")


async def notify_admin(context: ContextTypes.DEFAULT_TYPE, text: str) -> None:
    if not ADMIN_CHAT_ID:
        return
    try:
        await context.bot.send_message(chat_id=ADMIN_CHAT_ID, text=text)
    except Exception:
        logger.exception("Could not notify admin")


async def send_menu(update: Update, text: str | None = None) -> None:
    if not update.effective_message:
        return
    await update.effective_message.reply_text(
        text or "از منوی زیر انتخاب کنید:",
        reply_markup=MAIN_MENU_MARKUP,
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    context.user_data.pop("awaiting_support_message", None)
    start_referral_code = context.args[0].strip() if context.args else None
    result = register_or_update_user(update.effective_user, start_referral_code)
    bot_username = await get_bot_username(context)
    invite_link = make_invite_link(bot_username, result.own_referral_code)

    first_name = update.effective_user.first_name or "دوست عزیز"
    lines = [
        f"سلام {first_name} 👋",
        "به ربات دریافت VPN خوش آمدید.",
        "هر رفرال موفق برای شما ۱ امتیاز دارد.",
        "",
    ]

    if result.referral_recorded:
        lines.append("✅ ورود شما با لینک دعوت دوستتان ثبت شد.")
    elif result.invalid_referral_code:
        lines.append("⚠️ کد دعوت معتبر نبود، اما حساب شما ساخته شد.")
    elif result.existing_user_with_referral_code:
        lines.append("ℹ️ شما قبلاً عضو شده‌اید؛ ورود دوباره با لینک دعوت امتیاز جدید حساب نمی‌شود.")

    lines.extend(
        [
            "",
            "🔗 لینک دعوت اختصاصی شما:",
            invite_link,
            "",
            f"⭐ امتیاز فعلی شما: {fa_number(result.own_referral_count)}",
            "برای دیدن پاداش‌ها و دریافت سرور از دکمه‌های منو استفاده کنید.",
        ]
    )

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_MENU_MARKUP)

    if result.inviter_id and result.referral_recorded:
        inviter_lines = [
            "🎉 یک کاربر جدید با لینک دعوت شما وارد ربات شد.",
            f"⭐ امتیاز فعلی شما: {fa_number(result.inviter_referral_count or 0)}",
            "برای دریافت سرورهای قابل‌دریافت، دکمه «🎁 دریافت سرور» را بزنید.",
        ]
        try:
            await context.bot.send_message(
                chat_id=result.inviter_id,
                text="\n".join(inviter_lines),
                reply_markup=MAIN_MENU_MARKUP,
            )
        except Exception:
            logger.exception("Could not notify inviter %s", result.inviter_id)


async def invite_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    status = ensure_user_exists(update.effective_user)
    bot_username = await get_bot_username(context)
    link = make_invite_link(bot_username, status.referral_code)

    text = (
        "🔗 لینک دعوت اختصاصی شما:\n"
        f"{link}\n\n"
        "هر کاربر جدیدی که از این لینک وارد ربات شود، برای شما ۱ امتیاز ثبت می‌شود."
    )
    await update.effective_message.reply_text(text, reply_markup=MAIN_MENU_MARKUP)


async def points(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    status = ensure_user_exists(update.effective_user)
    bot_username = await get_bot_username(context)
    link = make_invite_link(bot_username, status.referral_code)
    referral_code, referral_count, plan_lines, overview_lines = get_invite_status(update.effective_user.id)
    _ = referral_code  # referral_code is fetched for consistency with current DB state.

    text_lines = [
        "📊 وضعیت رفرال شما",
        "",
        f"⭐ امتیاز فعلی: {fa_number(referral_count)}",
        "هر رفرال موفق = ۱ امتیاز",
        "",
        "🔗 لینک دعوت شما:",
        link,
        "",
        "🎁 پاداش‌ها:",
        *plan_lines,
        "",
        *overview_lines,
    ]
    await update.effective_message.reply_text("\n".join(text_lines), reply_markup=MAIN_MENU_MARKUP)


async def get_server(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    ensure_user_exists(update.effective_user)
    summary = claim_available_rewards(update.effective_user.id)

    issued_items = [item for item in summary.items if item.status == "issued" and item.subscription_url]
    pending_items = [item for item in summary.items if item.status == "pending"]
    locked_items = [item for item in summary.items if item.status == "locked"]

    lines = [
        "🎁 دریافت سرور",
        "",
        f"⭐ امتیاز فعلی شما: {fa_number(summary.referral_count)}",
    ]

    if issued_items:
        lines.extend(["", "✅ سرورهای قابل استفاده شما:"])
        for item in issued_items:
            prefix = "جدید" if item.is_new else "قبلاً دریافت شده"
            lines.extend(
                [
                    f"\n{item.plan_title} ({prefix})",
                    "لینک اشتراک:",
                    item.subscription_url or "",
                ]
            )

    if pending_items:
        lines.extend(["", "⏳ این سرورها برای شما ثبت شدند اما لینک آماده در دیتابیس نبود:"])
        for item in pending_items:
            prefix = "درخواست جدید" if item.is_new else "در انتظار"
            lines.append(f"• {item.plan_title} - {prefix}")
        lines.append("به محض اینکه ادمین لینک این پلن را در دیتابیس اضافه کند، ربات آن را برای شما ارسال می‌کند.")

    if not issued_items and not pending_items:
        lines.extend(["", "هنوز هیچ سروری برای دریافت فعال نشده است."])

    if locked_items:
        lines.extend(["", "🔒 پلن‌های بعدی:"])
        for item in locked_items:
            remaining = item.required_referrals - summary.referral_count
            lines.append(f"• {item.plan_title}: نیاز به {fa_number(remaining)} رفرال دیگر")

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_MENU_MARKUP)

    for item in summary.new_pending_items:
        await notify_admin(
            context,
            (
                "⚠️ درخواست سرور بدون لینک آماده ثبت شد.\n"
                f"کاربر: {update.effective_user.id}\n"
                f"پلن: {item.plan_title}\n"
                f"امتیاز کاربر: {fa_number(summary.referral_count)}"
            ),
        )


async def my_servers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    ensure_user_exists(update.effective_user)
    servers = fetch_user_servers(update.effective_user.id)

    if not servers:
        await update.effective_message.reply_text(
            "🧾 هنوز هیچ سروری دریافت نکرده‌اید.\nبرای دریافت سرور، اول امتیاز لازم را با رفرال گرفتن جمع کنید.",
            reply_markup=MAIN_MENU_MARKUP,
        )
        return

    lines = ["🧾 لیست سرورهای شما"]
    for index, server in enumerate(servers, start=1):
        status = server["status"]
        if status == "issued":
            status_text = "✅ تحویل داده شده"
        elif status == "pending":
            status_text = "⏳ در انتظار آماده‌سازی"
        elif status == "revoked":
            status_text = "🚫 لغوشده"
        else:
            status_text = "غیرفعال"

        lines.extend(
            [
                "",
                f"{fa_number(index)}. {server['plan_title']}",
                f"وضعیت: {status_text}",
                f"امتیاز هنگام درخواست: {fa_number(server['referral_count_at_claim'])}",
            ]
        )
        if server["subscription_url"]:
            lines.extend(["لینک اشتراک:", server["subscription_url"]])

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_MENU_MARKUP)


async def support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    ensure_user_exists(update.effective_user)
    context.user_data["awaiting_support_message"] = True
    await update.effective_message.reply_text(
        "💬 پیام خود را برای پشتیبانی بنویسید و ارسال کنید.\nبرای برگشت به منوی اصلی، دکمه «❌ لغو» را بزنید.",
        reply_markup=CANCEL_MARKUP,
    )


async def receive_support_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    result = store_support_message(update.effective_user, update.effective_message)
    context.user_data.pop("awaiting_support_message", None)

    await update.effective_message.reply_text(
        (
            "✅ پیام شما برای پشتیبانی ثبت شد.\n"
            f"شماره تیکت: {fa_number(result.ticket_id)}\n"
            "بعد از پاسخ ادمین، همین‌جا پیام را دریافت می‌کنید."
        ),
        reply_markup=MAIN_MENU_MARKUP,
    )

    display_name = update.effective_user.full_name or update.effective_user.username or str(update.effective_user.id)
    await notify_admin(
        context,
        (
            "💬 پیام جدید پشتیبانی ثبت شد.\n"
            f"تیکت: {result.ticket_id}\n"
            f"کاربر: {display_name}\n"
            f"Telegram ID: {update.effective_user.id}\n"
            f"Support Message ID: {result.support_message_id}"
        ),
    )


async def descriptions(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    ensure_user_exists(update.effective_user)
    rows = fetch_descriptions()
    if not rows:
        await update.effective_message.reply_text(
            "ℹ️ فعلاً توضیحاتی ثبت نشده است.",
            reply_markup=MAIN_MENU_MARKUP,
        )
        return

    lines = ["ℹ️ توضیحات"]
    for row in rows:
        lines.extend(["", f"📌 {row['title']}", row["body"]])

    await update.effective_message.reply_text("\n".join(lines), reply_markup=MAIN_MENU_MARKUP)


async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.user_data is not None:
        context.user_data.pop("awaiting_support_message", None)
    await send_menu(update, "منوی اصلی:")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.user_data is not None:
        context.user_data.pop("awaiting_support_message", None)
    await send_menu(update, "عملیات لغو شد. از منوی زیر انتخاب کنید:")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return

    text = (
        "راهنما:\n\n"
        "🔗 لینک دعوت من: لینک اختصاصی شما را نشان می‌دهد.\n"
        "📊 امتیازهای من: تعداد رفرال‌ها و وضعیت پاداش‌ها را نشان می‌دهد.\n"
        "🎁 دریافت سرور: سرورهای قابل‌دریافت را به شما می‌دهد یا درخواست را ثبت می‌کند.\n"
        "🧾 سرورهای من: لینک‌هایی که دریافت کرده‌اید را دوباره نشان می‌دهد.\n"
        "💬 پشتیبانی: پیام شما را برای ادمین ذخیره می‌کند.\n"
        "ℹ️ توضیحات: متن‌های توضیحی ثبت‌شده توسط ادمین را نشان می‌دهد."
    )
    await update.effective_message.reply_text(text, reply_markup=MAIN_MENU_MARKUP)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not update.effective_message:
        return

    text = (update.effective_message.text or "").strip()

    if text == BUTTON_CANCEL:
        await cancel(update, context)
        return

    if text in MAIN_BUTTONS:
        context.user_data.pop("awaiting_support_message", None)
        if text == BUTTON_INVITE_LINK:
            await invite_link(update, context)
        elif text == BUTTON_POINTS:
            await points(update, context)
        elif text == BUTTON_GET_SERVER:
            await get_server(update, context)
        elif text == BUTTON_MY_SERVERS:
            await my_servers(update, context)
        elif text == BUTTON_SUPPORT:
            await support(update, context)
        elif text == BUTTON_DESCRIPTION:
            await descriptions(update, context)
        return

    if context.user_data.get("awaiting_support_message"):
        await receive_support_message(update, context)
        return

    await update.effective_message.reply_text(
        "لطفاً یکی از گزینه‌های منو را انتخاب کنید. برای ارسال پیام به پشتیبانی، اول دکمه «💬 پشتیبانی» را بزنید.",
        reply_markup=MAIN_MENU_MARKUP,
    )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Unhandled error while processing update", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        await update.effective_message.reply_text(
            "متأسفانه خطایی رخ داد. لطفاً کمی بعد دوباره تلاش کنید.",
            reply_markup=MAIN_MENU_MARKUP,
        )


async def post_init(application: Application) -> None:
    assert_schema_exists()
    me = await application.bot.get_me()
    if not me.username:
        raise RuntimeError("Your Telegram bot must have a username to create invite links.")
    application.bot_data["bot_username"] = me.username
    logger.info("Bot started as @%s", me.username)

    if application.job_queue:
        application.job_queue.run_repeating(
            background_jobs,
            interval=OUTBOX_POLL_SECONDS,
            first=5,
            name="database-outbox-and-support-worker",
        )
    else:
        logger.warning(
            "JobQueue is not available. Install requirements with python-telegram-bot[job-queue] "
            "so admin replies and pending rewards can be delivered automatically."
        )


def build_application() -> Application:
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("BOT_TOKEN is missing. Add it to .env or environment variables.")

    application = ApplicationBuilder().token(token).post_init(post_init).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("menu", menu_command))
    application.add_handler(CommandHandler("invite", invite_link))
    application.add_handler(CommandHandler("points", points))
    application.add_handler(CommandHandler("status", points))
    application.add_handler(CommandHandler("server", get_server))
    application.add_handler(CommandHandler("reward", get_server))
    application.add_handler(CommandHandler("myservers", my_servers))
    application.add_handler(CommandHandler("support", support))
    application.add_handler(CommandHandler("description", descriptions))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, handle_message))
    application.add_error_handler(error_handler)
    return application


def main() -> None:
    application = build_application()
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
