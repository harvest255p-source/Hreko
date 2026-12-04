#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HREKO CASIC — Uzbek Telegram arcade bot connected directly to saver.db.
"""

import os
import re
import html
import time
import secrets
import logging
import sqlite3
import threading
from datetime import datetime, date
from contextlib import contextmanager
from types import SimpleNamespace

from io import BytesIO

from dotenv import load_dotenv
import telebot
from telebot import types, apihelper

try:  # profil rasmi uchun (pip install Pillow); bo'lmasa profil oddiy matn bo'lib chiqadi
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    PIL_OK = True
except ImportError:  # pragma: no cover
    PIL_OK = False

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(value) for value in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",")
    if value.isdigit()
}
# saver.db har doim main.py yonida turadi (qaysi papkadan ishga tushirilishidan qat'i nazar)
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saver.db")

if not TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. .env faylida BOT_TOKEN=... ni kiriting.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("hreko_casic")
apihelper.RETRY_ON_ERROR = True
bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=True, num_threads=32)
DB_LOCK = threading.RLock()

START_BONUS = 5000
MAX_BANDIT_BASE = 1_000_000_000_000
DAILY_TRANSFER_LIMIT = 10_000
GLOVE_ITEM_NAME = "Qo‘lqop (Perchatka)"
GLOVE_ITEM_PRICE = 12_000
CLAN_BASE_UPGRADE_COST = 1_000
CUSTOM_GAME_WIN_CHANCE = 50  # admin qo'shgan o'yinlarda yutish ehtimoli (foiz)

STAR_PACKAGES = {
    10: 1000,
    25: 3000,
    50: 7000,
    100: 16000,
}
BUTTON_STYLES = {"primary", "success", "danger"}

# Eski saver.db da yetishmayotgan ustunlar avtomatik qo'shiladi
REQUIRED_COLUMNS = {
    "users": {
        "username": "TEXT DEFAULT ''",
        "first_name": "TEXT DEFAULT ''",
        "balance": "INTEGER NOT NULL DEFAULT 0",
        "clan_id": "INTEGER",
        "joined_at": "TEXT",
        "last_daily": "TEXT",
        "games_played": "INTEGER NOT NULL DEFAULT 0",
        "wins": "INTEGER NOT NULL DEFAULT 0",
        "is_banned": "INTEGER NOT NULL DEFAULT 0",
    },
    "items": {
        "emoji": "TEXT NOT NULL DEFAULT '🎁'",
        "price": "INTEGER NOT NULL DEFAULT 0",
        "description": "TEXT DEFAULT ''",
        "active": "INTEGER NOT NULL DEFAULT 1",
    },
    "clans": {"level": "INTEGER NOT NULL DEFAULT 1"},
    "promos": {"active": "INTEGER NOT NULL DEFAULT 1"},
    "market_listings": {"status": "TEXT NOT NULL DEFAULT 'open'"},
}

DEFAULT_SETTINGS = {
    "welcome": (
        "🌌 <b>HREKO CASIC</b> ga xush kelibsiz, {name}!\n\n"
        "🎮 Mini-o‘yinlar, klanlar, o‘tkazmalar, inventar va bozor sizni kutmoqda.\n"
        "💠 Boshlang‘ich sovg‘a: <b>5 000 Balans</b>"
    ),
    "daily_reward": "500",
    "currency_name": "Balans",
    "channel_list": "",
    "bonus_channel": "",
    "maintenance": "0",
    "general_cooldown": "5",
    "bandit_cooldown": "5",
    "bandit_daily_limit": "0",
    "game_daily_limit": "0",
    "animation_seconds": "5",
    "button_colors": "0",
    "start_bonus": str(START_BONUS),
    "loot_enabled": "1",
}

DEFAULT_ITEMS = [
    ("🦴", "Suyak", 250, "Bandit kolleksiyasi uchun maxsus buyum."),
    ("🧤", GLOVE_ITEM_NAME, GLOVE_ITEM_PRICE, "Kunlik 10 000 Balans limitidan oshiq o‘tkazma uchun 1 martalik qo‘lqop."),
    ("🎩", "Kovboy shlyapasi", 500, "Profil uchun kolleksiya bezagi."),
    ("🧿", "Omad tumori", 300, "Noyob inventar buyumi."),
    ("💎", "Kristall", 1000, "Qimmatbaho kolleksiya buyumi."),
    ("🎟️", "Maxsus chipta", 750, "Kolleksiya uchun maxsus chipta."),
    ("👑", "Oltin toj", 2500, "Premium ko‘rinishdagi kolleksiya buyumi."),
    ("🪽", "Yorqin qanot", 1800, "Noyob bezak buyumi."),
]

GAME_ALIASES = {
    "bandit": "bandit", "🎰 bandit": "bandit",
    "futbol": "football", "football": "football", "⚽ futbol": "football",
    "basketbol": "basket", "basket": "basket", "🏀 basketbol": "basket",
    "dart": "dart", "darts": "dart", "🎯 dart": "dart",
    "bouling": "bowling", "bowling": "bowling", "🎳 bouling": "bowling",
    "ruletka": "wheel", "raqam": "wheel", "raqam sinovi": "wheel", "wheel": "wheel", "🎡 ruletka": "wheel",
}


# ---------------------------------------------------------------------------
# DATABASE
# ---------------------------------------------------------------------------
@contextmanager
def db():
    """One short-lived SQLite connection per operation connected to saver.db."""
    with DB_LOCK:
        con = sqlite3.connect(DB_PATH, timeout=30, isolation_level="DEFERRED")
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("PRAGMA busy_timeout=30000")
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def table_exists(con, name):
    return con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def columns(con, table):
    return {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}


def add_column_if_missing(con, table, name, declaration):
    if name not in columns(con, table):
        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def init_db():
    """Create current schema and migrate saver.db safely."""
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            first_name TEXT DEFAULT '',
            balance INTEGER NOT NULL DEFAULT 0,
            clan_id INTEGER,
            joined_at TEXT,
            last_daily TEXT,
            games_played INTEGER NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0,
            is_banned INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS clans (
            clan_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            leader_id INTEGER NOT NULL,
            level INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS transfer_limits (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            sent_amount INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, day)
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            item_id INTEGER PRIMARY KEY AUTOINCREMENT,
            emoji TEXT NOT NULL DEFAULT '🎁',
            name TEXT NOT NULL UNIQUE,
            price INTEGER NOT NULL DEFAULT 0,
            description TEXT DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS inventory (
            user_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, item_id)
        );
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS promos (
            code TEXT PRIMARY KEY,
            amount INTEGER NOT NULL,
            uses_left INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS promo_uses (
            code TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            PRIMARY KEY(code, user_id)
        );
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            stars INTEGER NOT NULL,
            points INTEGER NOT NULL,
            payload TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS game_limits (
            user_id INTEGER NOT NULL,
            game TEXT NOT NULL,
            day TEXT NOT NULL,
            plays INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, game, day)
        );
        CREATE TABLE IF NOT EXISTS game_cooldowns (
            user_id INTEGER NOT NULL,
            game TEXT NOT NULL,
            last_play INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, game)
        );
        CREATE TABLE IF NOT EXISTS market_listings (
            listing_id INTEGER PRIMARY KEY AUTOINCREMENT,
            seller_id INTEGER NOT NULL,
            item_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            price INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS custom_games (
            slug TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            emoji TEXT NOT NULL DEFAULT '🎮',
            reward INTEGER NOT NULL DEFAULT 50,
            cooldown INTEGER NOT NULL DEFAULT 60,
            daily_limit INTEGER NOT NULL DEFAULT 5,
            style TEXT NOT NULL DEFAULT 'primary',
            description TEXT DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS bandit_symbols (
            symbol_id INTEGER PRIMARY KEY AUTOINCREMENT,
            emoji TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS loot_opens (
            user_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            opened_at TEXT NOT NULL,
            PRIMARY KEY(user_id, day)
        );
        CREATE TABLE IF NOT EXISTS game_challenges (
            challenge_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            game TEXT NOT NULL,
            day TEXT NOT NULL,
            base INTEGER NOT NULL DEFAULT 0,
            answer TEXT NOT NULL,
            reward INTEGER NOT NULL DEFAULT 0,
            item_name TEXT DEFAULT '',
            prompt TEXT NOT NULL DEFAULT '',
            expires_at INTEGER NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS admin_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            admin_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)

        user_cols = columns(c, "users")
        had_balance = "balance" in user_cols
        legacy_balance_col = next((n for n in ("points", "vault", "ball") if n in user_cols), None)
        for table, cols in REQUIRED_COLUMNS.items():
            for col_name, declaration in cols.items():
                add_column_if_missing(c, table, col_name, declaration)
        if not had_balance and legacy_balance_col:
            c.execute(f"UPDATE users SET balance=COALESCE({legacy_balance_col},0)")

        for key, value in DEFAULT_SETTINGS.items():
            c.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",
                (key, value),
            )

        currency = c.execute("SELECT value FROM settings WHERE key='currency_name'").fetchone()
        if currency and str(currency["value"]).strip().casefold() in ("vault", "ball", "points", "point"):
            c.execute("UPDATE settings SET value='Balans' WHERE key='currency_name'")

        migrated = c.execute(
            "SELECT value FROM settings WHERE key='legacy_shop_migrated_v2'"
        ).fetchone()
        if table_exists(c, "shop_items") and not migrated:
            old_cols = columns(c, "shop_items")
            needed = {"item_id", "emoji", "name", "price", "description"}
            if needed.issubset(old_cols):
                old_items = c.execute(
                    "SELECT item_id,emoji,name,price,description FROM shop_items ORDER BY item_id"
                ).fetchall()
                id_map = {}
                for old in old_items:
                    found = c.execute(
                        "SELECT item_id FROM items WHERE name=?", (old["name"],)
                    ).fetchone()
                    if found:
                        target_id = found["item_id"]
                    else:
                        occupied = c.execute(
                            "SELECT 1 FROM items WHERE item_id=?", (old["item_id"],)
                        ).fetchone()
                        if occupied:
                            cur = c.execute(
                                "INSERT INTO items(emoji,name,price,description) VALUES(?,?,?,?)",
                                (old["emoji"], old["name"], old["price"], old["description"] or ""),
                            )
                            target_id = cur.lastrowid
                        else:
                            c.execute(
                                "INSERT INTO items(item_id,emoji,name,price,description) VALUES(?,?,?,?,?)",
                                (old["item_id"], old["emoji"], old["name"], old["price"], old["description"] or ""),
                            )
                            target_id = old["item_id"]
                    id_map[old["item_id"]] = target_id
                for old_id, new_id in id_map.items():
                    if old_id != new_id:
                        old_rows = c.execute(
                            "SELECT user_id,quantity FROM inventory WHERE item_id=?", (old_id,)
                        ).fetchall()
                        for row in old_rows:
                            c.execute(
                                "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                                "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                                (row["user_id"], new_id, row["quantity"]),
                            )
                        c.execute("DELETE FROM inventory WHERE item_id=?", (old_id,))
            c.execute(
                "INSERT INTO settings(key,value) VALUES('legacy_shop_migrated_v2','1')"
            )

        for emoji, name, price, description in DEFAULT_ITEMS:
            c.execute(
                "INSERT INTO items(emoji,name,price,description) "
                "SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM items WHERE name=?)",
                (emoji, name, price, description, name),
            )

        for statement in (
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_unique_payload "
            "ON payments(payload) WHERE payload IS NOT NULL AND payload!=''",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_items_name ON items(name)",
            "CREATE INDEX IF NOT EXISTS idx_market_open ON market_listings(status, listing_id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC)",
            "CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)",
        ):
            try:
                c.execute(statement)
            except sqlite3.DatabaseError:
                log.warning("Indeks yaratilmadi (eski ma'lumotlarda takrorlar bo'lishi mumkin): %s", statement)
        c.execute(
            "UPDATE game_challenges SET used=0 WHERE used=1 AND expires_at > CAST(strftime('%s','now') AS INTEGER)"
        )


_SETTINGS_TTL = 3.0
_settings_cache = {"ts": float("-inf"), "data": {}}
_settings_lock = threading.Lock()


def _load_settings():
    """Sozlamalar qisqa muddat keshlanadi: har tugma/xabar uchun bazaga qayta ulanilmaydi."""
    with _settings_lock:
        if time.monotonic() - _settings_cache["ts"] < _SETTINGS_TTL:
            return _settings_cache["data"]
    with db() as c:
        data = {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")}
    with _settings_lock:
        _settings_cache["data"] = data
        _settings_cache["ts"] = time.monotonic()
    return data


def get_setting(key, fallback=""):
    data = _load_settings()
    return data[key] if key in data else fallback


def set_setting(key, value):
    with db() as c:
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )
    with _settings_lock:
        _settings_cache["ts"] = float("-inf")


def bal_name():
    return get_setting("currency_name", "Balans") or "Balans"


def fmt(value):
    return f"{int(value):,}".replace(",", " ")


def safe(value):
    return html.escape(str(value or ""), quote=False)


def is_admin(user_id):
    return int(user_id) in ADMIN_IDS


def admin_log(admin_id, action):
    with db() as c:
        c.execute(
            "INSERT INTO admin_logs(admin_id,action,created_at) VALUES(?,?,?)",
            (admin_id, action[:500], datetime.now().isoformat(timespec="seconds")),
        )


def ensure_user(user):
    """Create new users with the welcome gift once; keep username/name updated."""
    now = datetime.now().isoformat(timespec="seconds")
    username = (user.username or "").lower()
    first_name = user.first_name or "Foydalanuvchi"
    with db() as c:
        row = c.execute(
            "SELECT username,first_name FROM users WHERE user_id=?", (user.id,)
        ).fetchone()
        changed = False
        if not row:
            try:
                start_bonus = max(0, int(get_setting("start_bonus", str(START_BONUS))))
            except (TypeError, ValueError):
                start_bonus = START_BONUS
            c.execute(
                "INSERT INTO users(user_id,username,first_name,balance,joined_at) VALUES(?,?,?,?,?)",
                (user.id, username, first_name, start_bonus, now),
            )
            if start_bonus:
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (user.id, start_bonus, "Boshlang‘ich sovg‘a", now),
                )
            changed = True
        elif row["username"] != username or row["first_name"] != first_name:
            c.execute(
                "UPDATE users SET username=?,first_name=? WHERE user_id=?",
                (username, first_name, user.id),
            )
            changed = True
        if changed and username:
            # Telegram username noyob: eski egasida qolib ketgan bo'lsa tozalanadi
            c.execute(
                "UPDATE users SET username='' WHERE lower(username)=? AND user_id!=?",
                (username, user.id),
            )


def get_user(user_id):
    with db() as c:
        return c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def get_user_by_username(username):
    clean = (username or "").strip().lstrip("@").lower()
    if not clean:
        return None
    with db() as c:
        return c.execute("SELECT * FROM users WHERE lower(username)=?", (clean,)).fetchone()


def get_balance(user_id):
    row = get_user(user_id)
    return max(0, int(row["balance"])) if row else 0


def change_balance(user_id, amount, reason, allow_partial_deduct_to_zero=False):
    """Change user balance safely; never drops below 0."""
    amount = int(amount)
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT balance FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Foydalanuvchi topilmadi. U avval botga /start yuborsin.")
        current_bal = max(0, int(row["balance"]))
        if amount < 0:
            need = -amount
            if current_bal < need and not allow_partial_deduct_to_zero:
                raise ValueError("Hisobda yetarli balans yo‘q.")
            actual_deduct = min(current_bal, need)
            new_bal = max(0, current_bal - actual_deduct)
            actual_delta = -actual_deduct
        else:
            new_bal = current_bal + amount
            actual_delta = amount

        c.execute("UPDATE users SET balance=? WHERE user_id=?", (new_bal, user_id))
        if actual_delta != 0:
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (user_id, actual_delta, reason, now),
            )
        return actual_delta, new_bal


def check_user_access(user_id):
    row = get_user(user_id)
    if row and int(row["is_banned"]):
        return False, "⛔ Hisobingiz vaqtincha cheklangan. Admin bilan bog‘laning."
    if get_setting("maintenance", "0") == "1" and not is_admin(user_id):
        return False, "🛠 Botda texnik ishlar ketmoqda. Keyinroq urinib ko‘ring."
    return True, ""


# ---------------------------------------------------------------------------
# TELEGRAM KEYBOARDS / UI
# ---------------------------------------------------------------------------
def inline_button(text, callback_data, style="primary"):
    kwargs = {"text": text, "callback_data": callback_data}
    if get_setting("button_colors", "0") == "1" and style in BUTTON_STYLES:
        try:
            return types.InlineKeyboardButton(style=style, **kwargs)
        except TypeError:
            pass
    return types.InlineKeyboardButton(**kwargs)


def reply_button(text, style="primary"):
    if get_setting("button_colors", "0") == "1" and style in BUTTON_STYLES:
        try:
            return types.KeyboardButton(text=text, style=style)
        except TypeError:
            pass
    return types.KeyboardButton(text=text)


def main_keyboard():
    k = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    k.row(reply_button("👤 Profil"), reply_button("💠 Balans"))
    k.row(reply_button("🎮 O‘yinlar"), reply_button("🛡 Klan"))
    k.row(reply_button("🎁 Kunlik bonus"), reply_button("🎁 Kunlik sovg‘a"))
    k.row(reply_button("🎒 Inventar"), reply_button("🏪 Do‘kon"))
    k.row(reply_button("🛒 Bozor"), reply_button("🏆 Reyting"))
    k.row(reply_button("🎟 Promo-kod"), reply_button("⭐ Stars"))
    k.row(reply_button("ℹ️ Yordam"))
    return k


def games_menu_text():
    lines = [
        "🎮 <b>HREKO CASIC · O‘YINLAR</b>",
        "━━━━━━━━━━━━━━━━━━",
        "<code>bandit 1000</code> — belgilar aylanishi (yutqazsangiz tikilgan miqdor qaytarilmaydi)",
        "<code>ruletka 1000</code> — sharik doirada aylanadi (0x, 1.5x, 2x, 2.5x, 3x, -1x, -2x)",
        "<code>futbol 1000</code> — futbol",
        "<code>basketbol 1000</code> — basketbol",
        "<code>dart 1000</code> — dart",
        "<code>bouling 1000</code> — bouling",
        "━━━━━━━━━━━━━━━━━━",
        "O‘yinni boshlash uchun nomi va Balans miqdorini shu chatga yozing.",
        "⚠️ Har qanday o‘yinda yutqazsangiz tikilgan miqdor qaytarilmaydi.",
    ]
    with db() as c:
        custom = c.execute(
            "SELECT slug,title,emoji FROM custom_games WHERE active=1 ORDER BY title LIMIT 30"
        ).fetchall()
    if custom:
        lines.extend(["━━━━━━━━━━━━━━━━━━", "<b>ADMIN QO‘SHGAN O‘YINLAR</b>"])
        for row in custom:
            lines.append(f"{row['emoji']} <code>{safe(row['title'])}</code> — nomi va miqdorni yozing (masalan: <code>{safe(row['title'])} 100</code>)")
    return "\n".join(lines)


def games_keyboard():
    return None


def admin_keyboard():
    """Grouped 2-column admin panel."""
    k = types.InlineKeyboardMarkup(row_width=2)

    # Guruh 1: Balans va foydalanuvchilar
    k.row(
        inline_button("➕ Balans qo‘shish", "adm:add", "success"),
        inline_button("➖ Balans ayirish", "adm:take", "danger"),
    )
    k.row(
        inline_button("🚫 Bloklash", "adm:ban", "danger"),
        inline_button("✅ Blokdan chiqarish", "adm:unban", "success"),
    )
    k.row(
        inline_button("🔎 Foydalanuvchi ko‘rish", "adm:lookup", "primary"),
        inline_button("👥 Foydalanuvchilar", "adm:users", "primary"),
    )

    # Guruh 2: Bonus, kanallar va promo
    k.row(
        inline_button("🎁 Kunlik bonus", "adm:bonus", "success"),
        inline_button("📢 Bonus kanali", "adm:bonuschannel", "primary"),
    )
    k.row(
        inline_button("📣 Majburiy kanallar", "adm:channels", "primary"),
        inline_button("🎟 Promo yaratish", "adm:promo", "success"),
    )
    k.row(
        inline_button("🎟 Promo ro‘yxati", "adm:promos", "primary"),
        inline_button("🎁 Bepul quti yoq/o‘chir", "adm:loot", "success"),
    )

    # Guruh 3: Do‘kon, inventar va bozor
    k.row(
        inline_button("🛍 Buyum qo‘shish", "adm:item", "success"),
        inline_button("📦 Buyumlar ro‘yxati", "adm:items", "primary"),
    )
    k.row(
        inline_button("🎒 Buyum berish", "adm:grantitem", "success"),
        inline_button("🛒 Bozor nazorati", "adm:market", "primary"),
    )
    k.row(
        inline_button("↩️ Bozor qaytarish", "adm:cancelmarket", "danger"),
        inline_button("💳 Stars to‘lovlari", "adm:payments", "primary"),
    )

    # Guruh 4: Sozlamalar, loglar va texnik bo‘lim
    k.row(
        inline_button("📝 Salomlashuv matni", "adm:welcome", "primary"),
        inline_button("💠 Boshlang‘ich sovg‘a", "adm:startbonus", "primary"),
    )
    k.row(
        inline_button("🪙 Valyuta nomi", "adm:currency", "primary"),
        inline_button("📨 Xabar tarqatish", "adm:broadcast", "primary"),
    )
    k.row(
        inline_button("📊 Statistika", "adm:stats", "primary"),
        inline_button("📜 Tranzaksiyalar", "adm:logs", "primary"),
    )
    k.row(
        inline_button("🧰 Texnik bo‘lim", "adm:tech", "success"),
        inline_button("🛠 Texnik rejim", "adm:maintenance", "danger"),
    )
    k.row(
        inline_button("🧩 O‘yinlar ro‘yxati", "adm:games", "primary"),
        inline_button("🔄 Panelni yangilash", "adm:home", "success"),
    )
    return k


def technical_keyboard():
    k = types.InlineKeyboardMarkup(row_width=2)
    k.row(
        inline_button("🎮 Yangi o‘yin", "admtech:game", "success"),
        inline_button("🗑 O‘yinni o‘chirish", "admtech:disablegame", "danger"),
    )
    k.row(
        inline_button("⏱ Cooldown sozlash", "admtech:cooldown", "primary"),
        inline_button("🎞 Animatsiya vaqti", "admtech:animation", "primary"),
    )
    k.row(
        inline_button("🔁 Kunlik limit", "admtech:limit", "primary"),
        inline_button("🎨 Tugma ranglari", "admtech:colors", "primary"),
    )
    k.row(
        inline_button("➕ Bandit belgisi", "admtech:banditadd", "success"),
        inline_button("➖ Bandit belgisini o‘chir", "admtech:banditremove", "danger"),
    )
    k.row(
        inline_button("📋 Bandit belgilari", "admtech:banditlist", "primary"),
        inline_button("📋 O‘yinlar ro‘yxati", "admtech:gamelist", "primary"),
    )
    k.row(
        inline_button("↩️ Admin panel", "admtech:home", "success"),
    )
    return k


def send_technical_panel(chat_id):
    general = get_setting("general_cooldown", "5")
    bandit = get_setting("bandit_cooldown", "5")
    duration = animation_seconds()
    limit = get_setting("game_daily_limit", "0")
    limit_label = "Cheksiz" if str(limit) == "0" else f"Kuniga {limit} marta"
    colors_label = "YOQILGAN" if get_setting("button_colors", "0") == "1" else "O‘CHIRILGAN"
    with db() as c:
        bandit_symbol_count = c.execute(
            "SELECT COUNT(*) n FROM bandit_symbols WHERE active=1"
        ).fetchone()["n"]
    bot.send_message(
        chat_id,
        "🧰 <b>TEXNIK BO‘LIM</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"⏱ Umumiy cooldown: <b>{general}s</b>\n"
        f"🎰 Bandit cooldown: <b>{bandit}s</b>\n"
        f"🎞 Natija animatsiyasi: <b>{duration}s</b>\n"
        f"🔁 Kunlik limit: <b>{limit_label}</b>\n"
        f"🎨 Tugma ranglari: <b>{colors_label}</b>\n"
        f"🎰 Qo‘shimcha Bandit belgilari: <b>{bandit_symbol_count} ta</b>",
        reply_markup=technical_keyboard(),
    )


def send_home(chat_id, first_name="do‘stim"):
    welcome = get_setting("welcome", DEFAULT_SETTINGS["welcome"])
    welcome = welcome.replace("{name}", safe(first_name))
    try:
        bot.send_message(chat_id, welcome, reply_markup=main_keyboard())
    except apihelper.ApiTelegramException as exc:
        if "parse entities" not in str(exc).lower():
            raise
        # Admin yozgan salomlashuv matnida noto'g'ri HTML bo'lsa ham bot jim qolmasin
        bot.send_message(chat_id, welcome, parse_mode="", reply_markup=main_keyboard())


# ---------------------------------------------------------------------------
# SUBSCRIPTION / BONUS CHANNEL / CLANS / TRANSFERS
# ---------------------------------------------------------------------------
def _normalize_channel_list(raw):
    values = [x.strip() for x in re.split(r"[,\n\s]+", raw or "") if x.strip()]
    normalized = []
    for value in values:
        stripped = re.sub(r"^https?://", "", value, flags=re.IGNORECASE)
        if stripped.lower().startswith(("t.me/", "telegram.me/")):
            path = stripped.split("/", 1)[1].split("?", 1)[0].strip("/")
            if path.startswith(("+", "joinchat")):
                value = "https://t.me/" + path
            elif path:
                value = "@" + path.split("/", 1)[0].lstrip("@")
        elif not value.startswith(("@", "-")) and not value.lstrip("-").isdigit():
            value = "@" + value.lstrip("@")
        normalized.append(value)
    return normalized


def channels_list():
    return _normalize_channel_list(get_setting("channel_list", ""))


def bonus_channels_list():
    return _normalize_channel_list(get_setting("bonus_channel", ""))


SUB_CACHE_TTL = 60
_sub_cache = {}
_sub_lock = threading.Lock()


def forget_subscription(user_id):
    with _sub_lock:
        for key in [k for k in _sub_cache if k[0] == int(user_id)]:
            _sub_cache.pop(key, None)


def check_channels_subscribed(user_id, ch_list):
    """Obuna tekshiruvi. Muvaffaqiyatli natija 60 soniya keshlanadi (Telegram API ni haddan tashqari yuklamaslik uchun)."""
    if is_admin(user_id):
        return True
    for channel in ch_list:
        key = (int(user_id), channel)
        with _sub_lock:
            if _sub_cache.get(key, 0) > time.monotonic():
                continue
        try:
            member = bot.get_chat_member(channel, user_id)
        except Exception:
            log.exception("Obuna tekshiruvi muvaffaqiyatsiz: %s", channel)
            return False
        status = getattr(member, "status", "")
        if status in ("left", "kicked") or (
            status == "restricted" and getattr(member, "is_member", True) is False
        ):
            forget_subscription(user_id)
            return False
        with _sub_lock:
            if len(_sub_cache) > 20000:
                _sub_cache.clear()
            _sub_cache[key] = time.monotonic() + SUB_CACHE_TTL
    return True


def is_subscribed(user_id):
    return check_channels_subscribed(user_id, channels_list())


def is_bonus_subscribed(user_id):
    b_list = bonus_channels_list()
    if not b_list:
        return True
    return check_channels_subscribed(user_id, b_list)


def _channel_url(channel):
    """Kanal havolasi; topib bo'lmasa None (yaroqsiz URL tugma xabar yuborishni buzmasligi uchun)."""
    if channel.startswith("https://t.me/"):
        return channel
    if channel.startswith("@"):
        return "https://t.me/" + channel.lstrip("@")
    try:
        chat = bot.get_chat(channel)
        if getattr(chat, "username", None):
            return "https://t.me/" + chat.username
        return getattr(chat, "invite_link", None) or None
    except Exception:
        return None


def subscription_prompt(chat_id, ch_list=None, title_text=None):
    target_list = ch_list if ch_list is not None else channels_list()
    k = types.InlineKeyboardMarkup(row_width=1)
    for channel in target_list:
        url = _channel_url(channel)
        if url:
            k.add(types.InlineKeyboardButton("📢 Kanalga o‘tish", url=url))
    k.add(inline_button("🔄 Obunani tekshirish", "checksub", "success"))
    msg = title_text or "🔒 Botdan foydalanish uchun admin belgilagan kanallarga obuna bo‘ling."
    bot.send_message(chat_id, msg, reply_markup=k)


def clan_upgrade_cost(current_level):
    """Each level costs 2x more Balans than the previous level."""
    lvl = max(1, int(current_level))
    return CLAN_BASE_UPGRADE_COST * (2 ** (lvl - 1))


def show_clan_info(chat_id, uid):
    u = get_user(uid)
    if not u:
        return
    with db() as c:
        clans = c.execute("SELECT * FROM clans ORDER BY level DESC, clan_id ASC LIMIT 10").fetchall()
        user_clan = None
        member_count = 0
        if u["clan_id"]:
            user_clan = c.execute("SELECT * FROM clans WHERE clan_id=?", (u["clan_id"],)).fetchone()
            if user_clan:
                member_count = c.execute(
                    "SELECT COUNT(*) n FROM users WHERE clan_id=?", (user_clan["clan_id"],)
                ).fetchone()["n"]

    lines = ["🛡 <b>DO‘STLAR / KLAN TIZIMI</b>", "━━━━━━━━━━━━━━━━━━"]
    if user_clan:
        next_cost = clan_upgrade_cost(user_clan["level"])
        lines.extend([
            f"🏷 Klan: <b>{safe(user_clan['name'])}</b> (ID: <code>{user_clan['clan_id']}</code>)",
            f"⭐ Daraja: <b>{user_clan['level']}-daraja</b>",
            f"👥 A’zolar soni: <b>{member_count} ta</b>",
            f"⬆️ Keyingi daraja narxi: <b>{fmt(next_cost)} {safe(bal_name())}</b> (har darajada 2x)",
        ])
    else:
        lines.append("Siz hali hech qanday klanda emassiz.")

    lines.extend([
        "━━━━━━━━━━━━━━━━━━",
        "<b>BUYRUQLAR:</b>",
        "• <code>/klan_yarat NOMI</code> — yangi klan ochish",
        "• <code>/klan_kir ID_YOKI_NOMI</code> — klan/do‘st jamoasiga qo‘shilish",
        "• <code>/klan_daraja</code> — balans orqali klan darajasini ko‘tarish (2x)",
        "• <code>/klan_chiq</code> — klandan chiqish",
    ])

    if clans:
        lines.extend(["━━━━━━━━━━━━━━━━━━", "<b>MAVJUD KLANLAR:</b>"])
        for cl in clans:
            lines.append(f"<code>{cl['clan_id']}</code> · <b>{safe(cl['name'])}</b> — {cl['level']}-daraja")

    k = types.InlineKeyboardMarkup(row_width=2)
    if user_clan:
        k.row(
            inline_button(f"⬆️ Daraja oshirish ({fmt(clan_upgrade_cost(user_clan['level']))})", "clan:upgrade", "success"),
            inline_button("🚪 Klandan chiqish", "clan:leave", "danger"),
        )
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k if user_clan else None)


def create_clan(message, name):
    uid = message.from_user.id
    clean_name = " ".join((name or "").strip().split())
    if len(clean_name) < 2 or len(clean_name) > 28 or any(ch in clean_name for ch in "<>\n\r"):
        return bot.reply_to(message, "❌ Klan nomi 2–28 belgidan iborat bo‘lsin. Masalan: <code>/klan_yarat Harvest</code>")
    now = datetime.now().isoformat(timespec="seconds")
    error = None
    clan_id = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT clan_id FROM users WHERE user_id=?", (uid,)).fetchone()
        if u and u["clan_id"]:
            error = "ℹ️ Siz allaqachon klandasiz. Avval <code>/klan_chiq</code> yuboring."
        elif c.execute("SELECT clan_id FROM clans WHERE lower(name)=lower(?)", (clean_name,)).fetchone():
            error = "❌ Bu nomdagi klan allaqachon mavjud."
        else:
            cur = c.execute(
                "INSERT INTO clans(name,leader_id,level,created_at) VALUES(?,?,1,?)",
                (clean_name, uid, now),
            )
            clan_id = cur.lastrowid
            c.execute("UPDATE users SET clan_id=? WHERE user_id=?", (clan_id, uid))
    if error:
        return bot.reply_to(message, error)
    bot.reply_to(message, f"✅ <b>{safe(clean_name)}</b> klani yaratildi! ID: <code>{clan_id}</code> · 1-daraja.")


def join_clan(message, target):
    uid = message.from_user.id
    query = (target or "").strip()
    if not query:
        return bot.reply_to(message, "❌ Format: <code>/klan_kir ID_YOKI_NOMI</code>")
    error = None
    clan = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT clan_id FROM users WHERE user_id=?", (uid,)).fetchone()
        if u and u["clan_id"]:
            error = "ℹ️ Siz allaqachon klandasiz. Avval <code>/klan_chiq</code> yuboring."
        else:
            if query.isdigit():
                clan = c.execute("SELECT * FROM clans WHERE clan_id=?", (int(query),)).fetchone()
            else:
                clan = c.execute("SELECT * FROM clans WHERE lower(name)=lower(?)", (query,)).fetchone()
            if not clan:
                error = "❌ Bunday klan topilmadi."
            else:
                c.execute("UPDATE users SET clan_id=? WHERE user_id=?", (clan["clan_id"], uid))
    if error:
        return bot.reply_to(message, error)
    bot.reply_to(message, f"✅ Siz <b>{safe(clan['name'])}</b> klaniga qo‘shildingiz ({clan['level']}-daraja).")


def leave_clan(message):
    uid = message.from_user.id
    error = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT clan_id FROM users WHERE user_id=?", (uid,)).fetchone()
        if not u or not u["clan_id"]:
            error = "ℹ️ Siz hech qanday klanda emassiz."
        else:
            clan_id = u["clan_id"]
            c.execute("UPDATE users SET clan_id=NULL WHERE user_id=?", (uid,))
            members_left = c.execute(
                "SELECT COUNT(*) n FROM users WHERE clan_id=?", (clan_id,)
            ).fetchone()["n"]
            if members_left == 0:
                # a'zosiz qolgan klan nomi abadiy band bo'lib qolmasin
                c.execute("DELETE FROM clans WHERE clan_id=?", (clan_id,))
    if error:
        return bot.reply_to(message, error)
    bot.reply_to(message, "✅ Klandan chiqdingiz.")


def upgrade_clan(chat_id, uid):
    error = None
    clan = None
    cost = new_bal = new_level = next_cost = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        u = c.execute("SELECT clan_id,balance FROM users WHERE user_id=?", (uid,)).fetchone()
        if not u or not u["clan_id"]:
            error = "❌ Siz klanda emassiz. Avval klan yarating yoki qo‘shiling."
        else:
            clan = c.execute("SELECT * FROM clans WHERE clan_id=?", (u["clan_id"],)).fetchone()
            if not clan:
                error = "❌ Klan topilmadi."
            else:
                cost = clan_upgrade_cost(clan["level"])
                bal = max(0, int(u["balance"]))
                if bal < cost:
                    error = (
                        f"❌ Klan darajasini ko‘tarish uchun <b>{fmt(cost)} {safe(bal_name())}</b> kerak. "
                        f"Joriy balans: <b>{fmt(bal)} {safe(bal_name())}</b>"
                    )
                else:
                    new_bal = max(0, bal - cost)
                    new_level = int(clan["level"]) + 1
                    next_cost = clan_upgrade_cost(new_level)
                    now = datetime.now().isoformat(timespec="seconds")
                    c.execute("UPDATE users SET balance=? WHERE user_id=?", (new_bal, uid))
                    c.execute("UPDATE clans SET level=? WHERE clan_id=?", (new_level, clan["clan_id"]))
                    c.execute(
                        "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                        (uid, -cost, f"Klan darajasi #{clan['clan_id']} -> {new_level}", now),
                    )
    if error:
        return bot.send_message(chat_id, error)
    bot.send_message(
        chat_id,
        f"🎉 <b>{safe(clan['name'])}</b> klani <b>{new_level}-daraja</b>ga ko‘tarildi!\n"
        f"📉 Sarflandi: <b>-{fmt(cost)} {safe(bal_name())}</b>\n"
        f"💠 Balans: <b>{fmt(new_bal)} {safe(bal_name())}</b>\n"
        f"⬆️ Keyingi daraja narxi: <b>{fmt(next_cost)} {safe(bal_name())}</b>",
    )


def consume_glove_if_needed(con, user_id, amount, today):
    """Allow up to DAILY_TRANSFER_LIMIT per day; if exceeded, consume 1 glove from inventory."""
    row = con.execute(
        "SELECT sent_amount FROM transfer_limits WHERE user_id=? AND day=?",
        (user_id, today),
    ).fetchone()
    sent_today = int(row["sent_amount"]) if row else 0
    new_total = sent_today + amount

    used_glove = False
    if new_total > DAILY_TRANSFER_LIMIT:
        glove = con.execute("SELECT item_id FROM items WHERE name=?", (GLOVE_ITEM_NAME,)).fetchone()
        if not glove:
            raise ValueError(
                f"❌ Kunlik o‘tkazma limiti <b>{fmt(DAILY_TRANSFER_LIMIT)} {safe(bal_name())}</b>. "
                f"Undan ko‘p o‘tkazish uchun do‘kondan <b>{safe(GLOVE_ITEM_NAME)}</b> ({fmt(GLOVE_ITEM_PRICE)}) sotib oling."
            )
        inv = con.execute(
            "SELECT quantity FROM inventory WHERE user_id=? AND item_id=?",
            (user_id, glove["item_id"]),
        ).fetchone()
        if not inv or int(inv["quantity"]) < 1:
            raise ValueError(
                f"❌ Kunlik limit (<b>{fmt(DAILY_TRANSFER_LIMIT)} {safe(bal_name())}</b>) tugadi!\n"
                f"Undan ko‘p o‘tkazish uchun <b>🏪 Do‘kon</b>dan <b>{safe(GLOVE_ITEM_NAME)}</b> "
                f"(<code>{fmt(GLOVE_ITEM_PRICE)}</code>) sotib oling."
            )
        con.execute(
            "UPDATE inventory SET quantity=quantity-1 WHERE user_id=? AND item_id=? AND quantity>0",
            (user_id, glove["item_id"]),
        )
        used_glove = True

    con.execute(
        "INSERT INTO transfer_limits(user_id,day,sent_amount) VALUES(?,?,?) "
        "ON CONFLICT(user_id,day) DO UPDATE SET sent_amount=excluded.sent_amount",
        (user_id, today, new_total),
    )
    return used_glove, new_total


def transfer_balance(message, receiver_user, amount):
    sender = message.from_user
    sender_id = sender.id
    amount = int(amount)
    if amount < 1:
        return bot.reply_to(message, "❌ Miqdor 1 dan katta bo‘lsin.")
    if not receiver_user:
        return bot.reply_to(message, "❌ Qabul qiluvchi botda ro‘yxatdan o‘tmagan yoki bot hisobi.")
    receiver_id = int(receiver_user["user_id"])
    if receiver_id == sender_id:
        return bot.reply_to(message, "❌ O‘zingizga balans o‘tkaza olmaysiz.")

    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    try:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            s_row = c.execute("SELECT balance FROM users WHERE user_id=?", (sender_id,)).fetchone()
            r_row = c.execute("SELECT user_id FROM users WHERE user_id=?", (receiver_id,)).fetchone()
            if not s_row or not r_row:
                raise ValueError("Foydalanuvchi bazada topilmadi.")
            s_bal = max(0, int(s_row["balance"]))
            if s_bal < amount:
                raise ValueError(f"Balansingizda yetarli mablag‘ yo‘q ({fmt(s_bal)} {safe(bal_name())}).")

            used_glove, sent_today = consume_glove_if_needed(c, sender_id, amount, today)
            new_s_bal = max(0, s_bal - amount)
            c.execute("UPDATE users SET balance=? WHERE user_id=?", (new_s_bal, sender_id))
            c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, receiver_id))
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (sender_id, -amount, f"O‘tkazma -> {receiver_id}", now),
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (receiver_id, amount, f"O‘tkazma <- {sender_id}", now),
            )

        glove_note = f"\n🧤 <b>{safe(GLOVE_ITEM_NAME)}</b> ishlatildi va inventardan olindi." if used_glove else ""
        bot.reply_to(
            message,
            f"✅ <b>{safe(receiver_user['first_name'])}</b>ga <b>{fmt(amount)} {safe(bal_name())}</b> o‘tkazildi!\n"
            f"💠 Sizning balansingiz: <b>{fmt(new_s_bal)} {safe(bal_name())}</b>\n"
            f"📊 Bugungi o‘tkazma: <b>{fmt(sent_today)}</b>{glove_note}",
        )
        sender_label = f"{sender.first_name or 'Foydalanuvchi'}" + (f" (@{sender.username})" if sender.username else "")
        try:
            bot.send_message(
                receiver_id,
                f"💠 Sizga <b>{safe(sender_label)}</b> <b>{fmt(amount)} {safe(bal_name())}</b> o‘tkazdi!",
            )
        except Exception:
            pass
    except ValueError as exc:
        bot.reply_to(message, str(exc))


def forwarded_user(message):
    """Forward qilingan xabar egasi (eski forward_from va yangi forward_origin uchun)."""
    user = getattr(message, "forward_from", None)
    if user:
        return user
    origin = getattr(message, "forward_origin", None)
    if origin is not None and getattr(origin, "type", "") == "user":
        return getattr(origin, "sender_user", None)
    return None


def looks_like_transfer(message):
    text = (message.text or "").strip()
    if not text.startswith("+"):
        return False
    if re.fullmatch(r"\+\s*(\d+)", text) and forwarded_user(message):
        return True
    return bool(re.fullmatch(r"\+\s*(\d+)\s+@([A-Za-z0-9_]{3,32})", text))


def try_handle_transfer_message(message):
    """Handle '+ amount' on forwarded message OR '+ amount @username'."""
    text = (message.text or "").strip()
    if not text.startswith("+"):
        return False

    # Case 1: Forwarded message with "+ 500" or "+500"
    m_fwd = re.fullmatch(r"\+\s*(\d+)", text)
    if m_fwd and forwarded_user(message):
        fwd_user = forwarded_user(message)
        if fwd_user.is_bot:
            bot.reply_to(message, "❌ Botga balans o‘tkazib bo‘lmaydi.")
            return True
        ensure_user(fwd_user)
        target_row = get_user(fwd_user.id)
        transfer_balance(message, target_row, int(m_fwd.group(1)))
        return True

    # Case 2: "+ 500 @username" or "+500 @username"
    m_user = re.fullmatch(r"\+\s*(\d+)\s+@([A-Za-z0-9_]{3,32})", text)
    if m_user:
        amount = int(m_user.group(1))
        target_row = get_user_by_username(m_user.group(2))
        if not target_row:
            bot.reply_to(message, f"❌ @{safe(m_user.group(2))} foydalanuvchisi bot bazasida topilmadi.")
            return True
        transfer_balance(message, target_row, amount)
        return True

    return False


def daily_bonus(message):
    uid = message.from_user.id
    if not is_bonus_subscribed(uid):
        return subscription_prompt(
            message.chat.id,
            bonus_channels_list(),
            "🎁 Kunlik bonusni olish uchun bonus kanaliga obuna bo‘ling:",
        )
    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    try:
        reward = max(0, min(int(get_setting("daily_reward", "500")), 1_000_000))
    except (TypeError, ValueError):
        reward = 500
    already = False
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT last_daily FROM users WHERE user_id=?", (uid,)).fetchone()
        if row and row["last_daily"] == today:
            already = True
        else:
            c.execute(
                "UPDATE users SET balance=balance+?,last_daily=? WHERE user_id=?",
                (reward, today, uid),
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (uid, reward, "Kunlik bonus", now),
            )
    if already:
        return bot.reply_to(message, "⏳ Kunlik bonusni bugun olib bo‘lgansiz. Ertaga yana oling!")
    bot.reply_to(message, f"🎁 Kunlik sovg‘a: <b>+{fmt(reward)} {safe(bal_name())}</b>\n💠 Balans: {fmt(get_balance(uid))}")


def _font(size, bold=False):
    names = ("DejaVuSans-Bold.ttf", "arialbd.ttf") if bold else ("DejaVuSans.ttf", "arial.ttf")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def _plain(text, limit=22):
    clean = "".join(ch for ch in str(text or "") if ord(ch) < 0x2000 and ch.isprintable()).strip()
    return (clean or "Foydalanuvchi")[:limit]


def balance_history(uid, current, limit=30):
    """Oxirgi tranzaksiyalardan balans tarixi (eskidan yangiga)."""
    with db() as c:
        rows = c.execute(
            "SELECT amount FROM transactions WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit)
        ).fetchall()
    bal = max(0, int(current))
    points = [bal]
    for row in rows:
        bal = max(0, bal - int(row["amount"]))
        points.append(bal)
    points.reverse()
    return points


def fetch_avatar(uid):
    try:
        photos = bot.get_user_profile_photos(uid, limit=1)
        if photos.total_count:
            sizes = photos.photos[0]
            info = bot.get_file(sizes[min(1, len(sizes) - 1)].file_id)
            return bot.download_file(info.file_path)
    except Exception:
        log.info("Profil rasmi olinmadi: %s", uid)
    return None


def render_profile_card(u, rank, item_count, clan_label, avatar_bytes, points, currency):
    """Profil kartochkasi: avatar, statistika va balans grafigi (Pillow)."""
    W, H = 960, 560
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        d.line([(0, y), (W, y)], fill=(int(16 + 30 * t), int(18 + 8 * t), int(40 + 36 * t)))

    # avatar
    size, ax, ay = 160, 40, 36
    if avatar_bytes:
        try:
            av = ImageOps.fit(Image.open(BytesIO(avatar_bytes)).convert("RGB"), (size, size))
        except Exception:
            av = None
    else:
        av = None
    if av is None:
        av = Image.new("RGB", (size, size), (86, 70, 190))
        ImageDraw.Draw(av).text((size // 2, size // 2), _plain(u["first_name"], 1).upper(),
                                font=_font(80, True), fill=(255, 255, 255), anchor="mm")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    d.ellipse((ax - 5, ay - 5, ax + size + 4, ay + size + 4), outline=(120, 200, 255), width=4)
    img.paste(av, (ax, ay), mask)

    # matn
    tx = ax + size + 36
    d.text((tx, 40), _plain(u["first_name"]), font=_font(40, True), fill=(255, 255, 255))
    d.text((tx, 92), f"ID: {u['user_id']}", font=_font(22), fill=(160, 170, 210))
    d.text((tx, 126), f"{fmt(u['balance'])} {_plain(currency, 20)}", font=_font(44, True), fill=(255, 208, 90))

    stats = [("Reyting", f"#{rank}"), ("O'yinlar", str(u["games_played"])), ("Yutuqlar", str(u["wins"])),
             ("Buyumlar", str(item_count)), ("Klan", _plain(clan_label, 14))]
    sx = 40
    for label, value in stats:
        d.rounded_rectangle((sx, 222, sx + 168, 292), radius=14, fill=(34, 38, 74))
        d.text((sx + 14, 230), label, font=_font(16), fill=(150, 160, 205))
        d.text((sx + 14, 254), value, font=_font(24, True), fill=(255, 255, 255))
        sx += 180

    # grafik
    gx0, gy0, gx1, gy1 = 70, 350, 920, 510
    d.text((40, 312), "Balans grafigi (oxirgi amallar)", font=_font(20, True), fill=(210, 215, 245))
    lo, hi = min(points), max(points)
    if hi == lo:
        hi, lo = hi + 1, max(0, lo - 1)
    for i in range(5):
        y = gy0 + (gy1 - gy0) * i / 4
        d.line([(gx0, y), (gx1, y)], fill=(52, 58, 100), width=1)
        d.text((gx0 - 8, y), fmt(hi - (hi - lo) * i / 4), font=_font(13), fill=(130, 140, 190), anchor="rm")
    n = len(points)
    coords = [(gx0 + (gx1 - gx0) * (i / max(1, n - 1)), gy1 - (gy1 - gy0) * ((p - lo) / (hi - lo)))
              for i, p in enumerate(points)]
    if n == 1:
        coords = [(gx0, coords[0][1]), (gx1, coords[0][1])]
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(overlay).polygon(coords + [(coords[-1][0], gy1), (coords[0][0], gy1)], fill=(80, 190, 255, 55))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    d = ImageDraw.Draw(img)
    d.line(coords, fill=(100, 210, 255), width=4, joint="curve")
    lx, ly = coords[-1]
    d.ellipse((lx - 8, ly - 8, lx + 8, ly + 8), fill=(255, 208, 90), outline=(255, 255, 255), width=2)
    if n == 1:
        d.text(((gx0 + gx1) / 2, (gy0 + gy1) / 2 - 24), "Hali amallar yo'q", font=_font(20), fill=(150, 160, 205), anchor="mm")

    out = BytesIO()
    img.save(out, format="PNG")
    out.seek(0)
    out.name = "profile.png"
    return out


def show_profile(chat_id, uid):
    u = get_user(uid)
    if not u:
        return
    with db() as c:
        rank = c.execute(
            "SELECT COUNT(*) n FROM users WHERE balance>? AND is_banned=0", (u["balance"],)
        ).fetchone()["n"] + 1
        item_count = c.execute(
            "SELECT COALESCE(SUM(quantity),0) n FROM inventory WHERE user_id=?", (uid,)
        ).fetchone()["n"]
        listing_count = c.execute(
            "SELECT COUNT(*) n FROM market_listings WHERE seller_id=? AND status='open'", (uid,)
        ).fetchone()["n"]
        clan_label = "Yo‘q"
        if u["clan_id"]:
            cl = c.execute("SELECT name,level FROM clans WHERE clan_id=?", (u["clan_id"],)).fetchone()
            if cl:
                clan_label = f"{safe(cl['name'])} ({cl['level']}-daraja)"
    text = (
        "👤 <b>FOYDALANUVCHI PROFILI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧑 Ism: <b>{safe(u['first_name'])}</b>\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"💠 Balans: <b>{fmt(u['balance'])} {safe(bal_name())}</b>\n"
        f"🛡 Klan: <b>{clan_label}</b>\n"
        f"🏆 Reyting: <b>#{rank}</b>\n"
        f"🎮 O‘yinlar: <b>{u['games_played']}</b>\n"
        f"🏅 Yutuqlar: <b>{u['wins']}</b>\n"
        f"🎒 Inventardagi buyumlar: <b>{item_count}</b>\n"
        f"🛒 Faol e’lonlar: <b>{listing_count}</b>\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    if PIL_OK:
        try:
            card = render_profile_card(
                u, rank, item_count, re.sub(r"\s*\(.*\)$", "", html.unescape(clan_label)),
                fetch_avatar(uid), balance_history(uid, u["balance"]), bal_name(),
            )
            return bot.send_photo(chat_id, card, caption=text)
        except Exception:
            log.exception("Profil rasmi yaratilmadi, matn yuborilmoqda")
    bot.send_message(chat_id, text)


def show_inventory(chat_id, uid):
    with db() as c:
        rows = c.execute(
            "SELECT i.item_id,i.quantity,it.emoji,it.name FROM inventory i "
            "JOIN items it ON it.item_id=i.item_id "
            "WHERE i.user_id=? AND i.quantity>0 ORDER BY it.name",
            (uid,),
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🎒 Inventaringiz hozircha bo‘sh. Do‘kon yoki bepul qutidan buyum oling!")
    lines = ["🎒 <b>INVENTAR</b>", "ID — Buyum — Soni"]
    for row in rows:
        lines.append(f"<code>{row['item_id']}</code>  {row['emoji']} {safe(row['name'])} × <b>{row['quantity']}</b>")
    lines.append("\n🛒 Buyumni bozorga qo‘yish: <code>/sell ID MIQDOR NARX</code>")
    bot.send_message(chat_id, "\n".join(lines))


def show_shop(chat_id):
    with db() as c:
        rows = c.execute("SELECT * FROM items WHERE active=1 ORDER BY price LIMIT 50").fetchall()
    if not rows:
        return bot.send_message(chat_id, "🏪 Do‘kon hozircha bo‘sh.")
    k = types.InlineKeyboardMarkup(row_width=2)
    for row in rows:
        k.add(inline_button(
            f"{row['emoji']} {row['name']} · {fmt(row['price'])}",
            f"shopbuy:{row['item_id']}",
            "success",
        ))
    bot.send_message(chat_id, f"🏪 <b>HREKO DO‘KONI</b>\nValyuta: {safe(bal_name())}\nKerakli buyumni tanlang:", reply_markup=k)


def show_leaderboard(chat_id):
    with db() as c:
        rows = c.execute(
            "SELECT first_name,balance FROM users WHERE is_banned=0 ORDER BY balance DESC LIMIT 10"
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🏆 Reyting hali bo‘sh.")
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>TOP-10 BALANS REYTINGI</b>"]
    for i, row in enumerate(rows):
        medal = medals[i] if i < 3 else f"{i + 1}."
        lines.append(f"{medal} {safe(row['first_name'])} — <b>{fmt(row['balance'])}</b>")
    bot.send_message(chat_id, "\n".join(lines))


def redeem_promo(message):
    uid = message.from_user.id
    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.reply_to(message, reason)
    if not is_subscribed(uid):
        return subscription_prompt(message.chat.id)
    code = (message.text or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
        return bot.reply_to(message, "❌ Promo-kod formati noto‘g‘ri.")
    now = datetime.now().isoformat(timespec="seconds")
    error = None
    amount = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        promo = c.execute(
            "SELECT * FROM promos WHERE code=? AND active=1 AND uses_left>0", (code,)
        ).fetchone()
        if not promo:
            error = "❌ Promo-kod yaroqsiz yoki ishlatish soni tugagan."
        elif c.execute(
            "SELECT 1 FROM promo_uses WHERE code=? AND user_id=?", (code, uid)
        ).fetchone():
            error = "ℹ️ Bu promo-koddan avval foydalangansiz."
        else:
            amount = int(promo["amount"])
            c.execute("INSERT INTO promo_uses(code,user_id) VALUES(?,?)", (code, uid))
            c.execute("UPDATE promos SET uses_left=uses_left-1 WHERE code=? AND uses_left>0", (code,))
            c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, uid))
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (uid, amount, "Promo: " + code, now),
            )
    if error:
        return bot.reply_to(message, error)
    bot.reply_to(message, f"🎉 Promo qabul qilindi! +{fmt(amount)} {safe(bal_name())}.")


# ---------------------------------------------------------------------------
# GAME ENGINE — Bandit & Wheel with sphere ring animation
# ---------------------------------------------------------------------------
def animation_seconds():
    try:
        return max(1, min(15, int(get_setting("animation_seconds", "5"))))
    except (TypeError, ValueError):
        return 5


def animate_result_message(chat_id, message_id, title, final_text=""):
    seconds = animation_seconds()
    frames = ["🎰", "🎲", "✨", "🎯", "🌟"]
    for tick in range(1, seconds + 1):
        time.sleep(1)
        filled = "🟦" * tick + "▫️" * (seconds - tick)
        frame = frames[(tick - 1) % len(frames)]
        body = (
            f"{title}\n\n"
            f"{frame} <b>Natija tayyorlanmoqda...</b>\n"
            f"{filled}  <b>{tick}/{seconds}</b>"
        )
        try:
            bot.edit_message_text(body, chat_id, message_id, parse_mode="HTML")
        except Exception:
            pass
    return seconds


def edit_or_send_result(chat_id, message_id, text):
    try:
        return bot.edit_message_text(text, chat_id, message_id, parse_mode="HTML")
    except Exception:
        return bot.send_message(chat_id, text, parse_mode="HTML")


def take_game_turn(user_id, game_name, cooldown, daily_limit):
    now = int(time.time())
    today = date.today().isoformat()
    cooldown = max(0, int(cooldown))
    daily_limit = max(0, int(daily_limit))
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        last = c.execute(
            "SELECT last_play FROM game_cooldowns WHERE user_id=? AND game=?",
            (user_id, game_name),
        ).fetchone()
        if last and now - int(last["last_play"]) < cooldown:
            return False, cooldown - (now - int(last["last_play"])), "cooldown"
        count = c.execute(
            "SELECT plays FROM game_limits WHERE user_id=? AND game=? AND day=?",
            (user_id, game_name, today),
        ).fetchone()
        plays = int(count["plays"]) if count else 0
        if daily_limit > 0 and plays >= daily_limit:
            return False, 0, "daily"
        c.execute(
            "INSERT INTO game_cooldowns(user_id,game,last_play) VALUES(?,?,?) "
            "ON CONFLICT(user_id,game) DO UPDATE SET last_play=excluded.last_play",
            (user_id, game_name, now),
        )
        c.execute(
            "INSERT INTO game_limits(user_id,game,day,plays) VALUES(?,?,?,1) "
            "ON CONFLICT(user_id,game,day) DO UPDATE SET plays=plays+1",
            (user_id, game_name, today),
        )
    return True, 0, "ok"


def apply_game_delta(user_id, game_name, delta):
    """Apply positive or negative delta atomically; balance never goes below 0."""
    delta = int(delta)
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT balance FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Foydalanuvchi topilmadi. U avval botga /start yuborsin.")
        current_bal = max(0, int(row["balance"]))
        actual_delta = -min(current_bal, -delta) if delta < 0 else delta
        new_bal = current_bal + actual_delta
        c.execute(
            "UPDATE users SET balance=?, games_played=games_played+1, wins=wins+? WHERE user_id=?",
            (new_bal, 1 if actual_delta > 0 else 0, user_id),
        )
        if actual_delta != 0:
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (user_id, actual_delta, "O‘yin: " + game_name, now),
            )
    return actual_delta, new_bal


def ensure_enough_balance(message, uid, base):
    """Tikilgan miqdor balansdan oshmasin (aks holda balansi yo'q o'yinchi katta mukofot yutib olardi)."""
    bal = get_balance(uid)
    if bal < base:
        bot.reply_to(
            message,
            f"❌ Balansingizda yetarli mablag‘ yo‘q. Joriy balans: <b>{fmt(bal)} {safe(bal_name())}</b>",
        )
        return False
    return True


def add_item_to_inventory(user_id, item_name, quantity=1):
    with db() as c:
        item = c.execute("SELECT item_id FROM items WHERE name=?", (item_name,)).fetchone()
        if not item:
            return False
        c.execute(
            "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
            "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
            (user_id, item["item_id"], quantity),
        )
    return True


def play_bandit(message, base=100):
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Format: <code>bandit 1000</code>")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Miqdor 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")

    if not ensure_enough_balance(message, uid, base):
        return

    cooldown = max(0, int(get_setting("bandit_cooldown", "5")))
    daily_cap = max(0, int(get_setting("bandit_daily_limit", "0")))
    ok, remaining, reason = take_game_turn(uid, "bandit", cooldown, daily_cap)
    if not ok:
        if reason == "cooldown":
            return bot.reply_to(message, f"⏳ Yana {remaining} soniyadan keyin o‘ynashingiz mumkin.")
        return bot.reply_to(message, "⌛ Bugungi Bandit urinishlari tugadi.")

    symbols_pool = ["☀️", "🪕", "🦴", "🍒", "🌙", "💎"]
    animation_pool = list(symbols_pool)
    with db() as c:
        custom_symbols = c.execute(
            "SELECT emoji FROM bandit_symbols WHERE active=1 ORDER BY symbol_id"
        ).fetchall()
    animation_pool.extend(row["emoji"] for row in custom_symbols if row["emoji"])
    final_symbols = [secrets.choice(symbols_pool) for _ in range(3)]
    seconds = animation_seconds()
    status = bot.send_message(
        message.chat.id,
        "🎰 <b>HREKO CASIC · BANDIT</b>\n\n┃  🎰  │  🎰  │  🎰  ┃",
    )

    for tick in range(seconds):
        current = final_symbols if tick == seconds - 1 else [
            secrets.choice(animation_pool) for _ in range(3)
        ]
        bar = "🟩" * (tick + 1) + "⬜" * (seconds - tick - 1)
        frame = (
            "🎰 <b>HREKO CASIC · BANDIT</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"┃  {current[0]}   │   {current[1]}   │   {current[2]}  ┃\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"{bar}  <b>{tick + 1}/{seconds}s</b>"
        )
        try:
            bot.edit_message_text(frame, message.chat.id, status.message_id, parse_mode="HTML")
        except Exception:
            log.exception("Bandit animation edit failed")
        time.sleep(1)

    bones = final_symbols.count("🦴")
    if bones == 3:
        got_bone = add_item_to_inventory(uid, "Suyak", 1)
        actual_delta, new_bal = apply_game_delta(uid, "Bandit: 3 ta suyak", -base)
        bone_note = " Inventaringizga 1 ta suyak qo‘shildi." if got_bone else ""
        outcome = (
            f"🦴 <b>3 ta suyak!</b>{bone_note}\n"
            f"📉 Balansdan <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> ayirildi (0 dan pastga tushmaydi)."
        )
    elif bones:
        actual_delta, new_bal = apply_game_delta(uid, "Bandit: suyak", -base)
        outcome = (
            f"🦴 Suyak chiqdi — <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> balansdan ayirildi "
            "va qaytarib berilmaydi."
        )
    else:
        sun_count = final_symbols.count("☀️")
        lute_count = final_symbols.count("🪕")
        multiplier = 0.0
        if len(set(final_symbols)) == 1:
            multiplier = 3.0
        elif sun_count:
            multiplier = 2.0 + (0.5 * lute_count)
        elif lute_count:
            multiplier = 1.0 + (0.5 * lute_count)
        elif final_symbols.count("💎") >= 2:
            multiplier = 2.0
        elif final_symbols.count("🍒") >= 2:
            multiplier = 1.5

        if multiplier > 0:
            reward = int(base * multiplier)
            actual_delta, new_bal = apply_game_delta(uid, "Bandit", reward)
            outcome = f"🎉 <b>{multiplier:g}x</b> · +<b>{fmt(actual_delta)} {safe(bal_name())}</b>"
        else:
            actual_delta, new_bal = apply_game_delta(uid, "Bandit: yutqazish", -base)
            outcome = (
                f"💥 Yutqazdingiz — <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> balansdan ayirildi "
                "va qaytarib berilmaydi."
            )

    final_text = (
        "🎰 <b>HREKO CASIC · BANDIT</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"┃  {final_symbols[0]}   │   {final_symbols[1]}   │   {final_symbols[2]}  ┃\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{outcome}\n"
        f"💠 Balans: <b>{fmt(new_bal)} {safe(bal_name())}</b>"
    )
    edit_or_send_result(message.chat.id, status.message_id, final_text)


def _render_wheel_ring(sectors, ball_idx, tick, total_ticks):
    """Render a circular ring of sectors with a moving sphere (⚪) inside."""
    n = len(sectors)
    # 8 positions around a circle: indices 0..7
    ring_cells = []
    for i in range(n):
        sec_label = sectors[i][0]
        if i == ball_idx:
            ring_cells.append(f"⚪<b>{sec_label}</b>")
        else:
            ring_cells.append(f"🔵{sec_label}")

    circle_diagram = (
        f"        {ring_cells[0]}\n"
        f"    {ring_cells[7]}       {ring_cells[1]}\n"
        f"  {ring_cells[6]}     ⭕     {ring_cells[2]}\n"
        f"    {ring_cells[5]}       {ring_cells[3]}\n"
        f"        {ring_cells[4]}"
    )
    progress = "🟣" * (tick + 1) + "▫️" * (total_ticks - tick - 1)
    return (
        "🎡 <b>HREKO RULETKA (SHARCHA AYLANMASI)</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{circle_diagram}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{progress}  <b>{tick + 1}/{total_ticks}s</b>"
    )


def play_number_quiz(message, base=100):
    """Wheel with sphere spinning around sectors: 0x, 1.5x, 2x, 2.5x, 3x, -1x, -2x."""
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Format: <code>ruletka 1000</code>")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Miqdor 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")
    if not ensure_enough_balance(message, uid, base):
        return

    cooldown = max(0, int(get_setting("general_cooldown", "5")))
    ok, remaining, reason = take_game_turn(
        uid, "wheel", cooldown, int(get_setting("game_daily_limit", "0"))
    )
    if not ok:
        return bot.reply_to(
            message,
            f"⏳ Yana {remaining} soniyadan keyin o‘ynashingiz mumkin." if reason == "cooldown"
            else "⌛ Bugungi urinishlar tugadi.",
        )

    sectors = [
        ("1.5x", 1.5),
        ("2x", 2.0),
        ("0x", 0.0),
        ("2.5x", 2.5),
        ("-1x", -1.0),
        ("3x", 3.0),
        ("0x", 0.0),
        ("-2x", -2.0),
    ]
    target_idx = secrets.randbelow(len(sectors))
    label, mult = sectors[target_idx]
    seconds = animation_seconds()

    status = bot.send_message(
        message.chat.id,
        "🎡 <b>HREKO RULETKA</b>\n\n⚪ Sharcha doira ichida aylanishni boshladi...",
    )

    for tick in range(seconds):
        ball_idx = target_idx if tick == seconds - 1 else ((tick * 3 + secrets.randbelow(3)) % len(sectors))
        frame = _render_wheel_ring(sectors, ball_idx, tick, seconds)
        try:
            bot.edit_message_text(frame, message.chat.id, status.message_id, parse_mode="HTML")
        except Exception:
            log.exception("Wheel animation edit failed")
        time.sleep(1)

    delta = -base if mult == 0 else int(round(base * mult))
    actual_delta, new_bal = apply_game_delta(uid, f"Ruletka ({label})", delta)

    if mult > 0:
        outcome = f"🎉 Sharcha <b>{label}</b> da to‘xtadi! <b>+{fmt(actual_delta)} {safe(bal_name())}</b> qo‘shildi."
    elif mult == 0:
        outcome = (
            f"⚫ Sharcha <b>0x</b> da to‘xtadi! Tikilgan <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> "
            "qaytarilmaydi."
        )
    else:
        outcome = (
            f"💥 Sharcha <b>{label}</b> da to‘xtadi! Balansdan <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> "
            "ayirildi (minimal balans 0)."
        )

    final_text = (
        "🎡 <b>HREKO RULETKA NATIJASI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"⚪ To‘xtagan sektor: <b>{label}</b>\n"
        f"💰 Tikilgan summa: <b>{fmt(base)} {safe(bal_name())}</b>\n"
        f"{outcome}\n"
        f"💠 Balans: <b>{fmt(new_bal)} {safe(bal_name())}</b>"
    )
    edit_or_send_result(message.chat.id, status.message_id, final_text)


def play_dice_game(message, game_name, base=100):
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Balans qiymati butun son bo‘lsin.")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Qiymat 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")

    config = {
        "football": {"title": "⚽ FUTBOL", "emoji": "⚽", "threshold": 3},
        "basket": {"title": "🏀 BASKETBOL", "emoji": "🏀", "threshold": 4},
        "dart": {"title": "🎯 DART", "emoji": "🎯", "threshold": 4},
        "bowling": {"title": "🎳 BOULING", "emoji": "🎳", "threshold": 4},
    }
    if game_name == "wheel":
        return play_number_quiz(message, base)

    cfg = config[game_name]
    if not ensure_enough_balance(message, uid, base):
        return
    cooldown = max(0, int(get_setting("general_cooldown", "5")))
    daily_limit = max(0, int(get_setting("game_daily_limit", "0")))
    ok, remaining, reason = take_game_turn(uid, game_name, cooldown, daily_limit)
    if not ok:
        return bot.reply_to(message, f"⏳ {remaining} soniya kuting." if reason == "cooldown" else "Bugungi urinishlar tugadi.")
    try:
        sent = bot.send_dice(message.chat.id, emoji=cfg["emoji"])
        value = int(sent.dice.value)
        won = value >= cfg["threshold"]
        multiplier = {"football": 1.5, "basket": 1.5, "dart": 1.25, "bowling": 1.25}[game_name]
        delta = int(base * multiplier) if won else -base
        status = bot.send_message(
            message.chat.id,
            f"{cfg['title']} · <b>{fmt(base)} {safe(bal_name())} TIKILDI</b>\n"
            "Telegram animatsiyasi bajarildi. Natija ochilmoqda...",
        )
        animate_result_message(message.chat.id, status.message_id, cfg["title"])
        actual_delta, new_bal = apply_game_delta(uid, cfg["title"], delta)
        outcome = (
            f"🎉 <b>+{fmt(actual_delta)} {safe(bal_name())}</b>" if won
            else f"💥 Yutqazdingiz — <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> balansdan ayirildi va qaytarib berilmaydi."
        )
        result_text = (
            f"{cfg['title']}\nNatija: <b>{value}</b>\n"
            f"Tikilgan miqdor: {fmt(base)} {safe(bal_name())}\n{outcome}\n"
            f"💠 Balans: <b>{fmt(new_bal)} {safe(bal_name())}</b>"
        )
        edit_or_send_result(message.chat.id, status.message_id, result_text)
    except Exception:
        log.exception("Telegram dice game failed: %s", game_name)
        bot.send_message(message.chat.id, "O‘yin animatsiyasini yuborib bo‘lmadi. Birozdan keyin urinib ko‘ring.")


def play_custom_game(message, slug, base=100):
    uid = message.from_user.id
    with db() as c:
        game = c.execute(
            "SELECT * FROM custom_games WHERE slug=? AND active=1", (slug,)
        ).fetchone()
    if not game:
        return bot.reply_to(message, "Bu o‘yin topilmadi yoki admin uni o‘chirgan.")
    base = int(base)
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Miqdor 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")
    if not ensure_enough_balance(message, uid, base):
        return
    ok, remaining, reason = take_game_turn(
        uid, "custom:" + slug, game["cooldown"], game["daily_limit"]
    )
    if not ok:
        return bot.reply_to(
            message,
            f"⏳ {remaining} soniya kuting." if reason == "cooldown" else "Bugungi urinishlar tugadi.",
        )
    status = bot.send_message(
        message.chat.id,
        f"{game['emoji']} <b>{safe(game['title'])}</b>\n{safe(game['description'])}\nNatija tayyorlanmoqda...",
    )
    animate_result_message(message.chat.id, status.message_id, f"{game['emoji']} <b>{safe(game['title'])}</b>")
    won = secrets.randbelow(100) < CUSTOM_GAME_WIN_CHANCE
    delta = int(game["reward"]) if won else -base
    actual_delta, new_bal = apply_game_delta(uid, game["title"], delta)
    if won:
        verdict = f"✅ Mukofot: <b>+{fmt(actual_delta)} {safe(bal_name())}</b>"
    else:
        verdict = (
            f"💥 Yutqazdingiz — <b>-{fmt(abs(actual_delta))} {safe(bal_name())}</b> balansdan ayirildi "
            "va qaytarib berilmaydi."
        )
    result_text = (
        f"{game['emoji']} <b>{safe(game['title'])}</b>\n{safe(game['description'])}\n"
        f"{verdict}\n"
        f"💠 Balans: <b>{fmt(new_bal)} {safe(bal_name())}</b>"
    )
    edit_or_send_result(message.chat.id, status.message_id, result_text)


# ---------------------------------------------------------------------------
# FREE LOOT BOX
# ---------------------------------------------------------------------------
def open_free_loot(message):
    uid = message.from_user.id
    if not is_bonus_subscribed(uid):
        return subscription_prompt(
            message.chat.id,
            bonus_channels_list(),
            "🎁 Kunlik sovg‘a qutisini ochish uchun bonus kanaliga obuna bo‘ling:",
        )
    if get_setting("loot_enabled", "1") != "1":
        return bot.reply_to(message, "🎁 Kunlik sovg‘a admin tomonidan vaqtincha yopilgan.")
    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    outcomes = [
        ("points", 150), ("points", 250), ("points", 500),
        ("item", "Suyak"), ("item", "Kristall"),
        ("item", "Omad tumori"), ("points", 1000),
    ]
    pick = secrets.choice(outcomes)
    already = False
    result = ""

    def credit(c, amount, reason):
        c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, uid))
        c.execute(
            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
            (uid, amount, reason, now),
        )

    # Qutini ochish belgisi va sovg'a bitta tranzaksiyada: xatolik bo'lsa o'yinchining kunlik imkoniyati yo'qolmaydi
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM loot_opens WHERE user_id=? AND day=?", (uid, today)).fetchone():
            already = True
        else:
            c.execute("INSERT INTO loot_opens(user_id,day,opened_at) VALUES(?,?,?)", (uid, today, now))
            item = None
            if pick[0] == "item":
                item = c.execute("SELECT item_id,emoji FROM items WHERE name=?", (str(pick[1]),)).fetchone()
            if pick[0] == "points":
                amount = int(pick[1])
                credit(c, amount, "Kunlik bepul sovg‘a qutisi")
                result = f"💠 Sizga <b>+{fmt(amount)} {safe(bal_name())}</b> tushdi!"
            elif item:
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1",
                    (uid, item["item_id"]),
                )
                result = f"🎒 Inventaringizga {item['emoji'] or '🎁'} <b>{safe(pick[1])}</b> qo‘shildi!"
            else:
                amount = 200
                credit(c, amount, "Bepul sovg‘a qutisi — buyum topilmadi")
                result = f"💠 Buyum mavjud emas ekan. O‘rniga +{amount} {safe(bal_name())} berildi."
    if already:
        return bot.reply_to(message, "🎁 Bugungi bepul qutingizni ochib bo‘lgansiz. Ertaga yana ochasiz!")
    bot.send_message(message.chat.id, f"🎁 <b>BEPUL KUNLIK SOVG‘A QUTISI</b>\n{result}\n💠 Balans: {fmt(get_balance(uid))}")


# ---------------------------------------------------------------------------
# MARKETPLACE
# ---------------------------------------------------------------------------
def show_market(chat_id):
    with db() as c:
        rows = c.execute(
            "SELECT l.listing_id,l.seller_id,l.quantity,l.price,it.emoji,it.name,u.first_name "
            "FROM market_listings l JOIN items it ON it.item_id=l.item_id "
            "JOIN users u ON u.user_id=l.seller_id WHERE l.status='open' "
            "ORDER BY l.listing_id DESC LIMIT 20"
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🛒 <b>O‘YINCHILAR BOZORI</b>\nHozircha sotuvda buyum yo‘q. Inventardan /sell orqali e’lon qo‘ying.")
    k = types.InlineKeyboardMarkup(row_width=1)
    lines = ["🛒 <b>HREKO BOZORI</b>"]
    for row in rows:
        lines.append(
            f"\n<code>#{row['listing_id']}</code> {row['emoji']} <b>{safe(row['name'])}</b> ×{row['quantity']}\n"
            f"Sotuvchi: {safe(row['first_name'])} · Narx: <b>{fmt(row['price'])} {safe(bal_name())}</b>"
        )
        k.add(inline_button(f"🛍 #{row['listing_id']} · {fmt(row['price'])}", f"marketbuy:{row['listing_id']}", "success"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k)


def create_listing(message, item_id, quantity, price):
    uid = message.from_user.id
    item_id, quantity, price = int(item_id), int(quantity), int(price)
    if quantity < 1 or price < 1 or quantity > 10000 or price > 10_000_000:
        return bot.reply_to(message, "❌ Miqdor 1–10 000, narx 1–10 000 000 oralig‘ida bo‘lsin.")
    error = None
    item = None
    listing_id = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        inv = c.execute(
            "SELECT quantity FROM inventory WHERE user_id=? AND item_id=?", (uid, item_id)
        ).fetchone()
        item = c.execute("SELECT name FROM items WHERE item_id=? AND active=1", (item_id,)).fetchone()
        if not item or not inv or inv["quantity"] < quantity:
            error = "❌ Inventarda bu buyumdan yetarli miqdor yo‘q. /inventory"
        else:
            c.execute(
                "UPDATE inventory SET quantity=quantity-? WHERE user_id=? AND item_id=?",
                (quantity, uid, item_id),
            )
            c.execute(
                "INSERT INTO market_listings(seller_id,item_id,quantity,price,status,created_at) VALUES(?,?,?,?, 'open',?)",
                (uid, item_id, quantity, price, datetime.now().isoformat(timespec="seconds")),
            )
            listing_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    if error:
        return bot.reply_to(message, error)
    bot.reply_to(message, f"✅ <b>{safe(item['name'])}</b> bozorga qo‘yildi. E’lon ID: <code>#{listing_id}</code>")


def buy_listing(message_or_call, listing_id, from_callback=False):
    uid = message_or_call.from_user.id
    chat_id = message_or_call.message.chat.id if from_callback else message_or_call.chat.id
    now = datetime.now().isoformat(timespec="seconds")
    try:
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute(
                "SELECT l.*,it.name,it.emoji FROM market_listings l JOIN items it ON it.item_id=l.item_id "
                "WHERE l.listing_id=? AND l.status='open'", (listing_id,)
            ).fetchone()
            if not row:
                raise ValueError("E’lon topilmadi yoki sotib bo‘lingan.")
            if int(row["seller_id"]) == uid:
                raise ValueError("O‘zingizning e’loningizni sotib ololmaysiz.")
            cur = c.execute(
                "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                (row["price"], uid, row["price"]),
            )
            if not cur.rowcount:
                raise ValueError(f"{bal_name()} yetarli emas.")
            c.execute(
                "UPDATE users SET balance=balance+? WHERE user_id=?",
                (row["price"], row["seller_id"]),
            )
            c.execute(
                "UPDATE market_listings SET status='sold' WHERE listing_id=? AND status='open'",
                (listing_id,),
            )
            c.execute(
                "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                (uid, row["item_id"], row["quantity"]),
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (uid, -row["price"], f"Bozor xaridi #{listing_id}", now),
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (row["seller_id"], row["price"], f"Bozor savdosi #{listing_id}", now),
            )
        text = f"✅ {row['emoji']} <b>{safe(row['name'])}</b> ×{row['quantity']} xarid qilindi."
        if from_callback:
            bot.answer_callback_query(message_or_call.id, "Xarid muvaffaqiyatli!")
        bot.send_message(chat_id, text)
        try:
            bot.send_message(row["seller_id"], f"🛒 E’loningiz sotildi! +{fmt(row['price'])} {safe(bal_name())} hisobingizga qo‘shildi.")
        except Exception:
            pass
    except ValueError as exc:
        if from_callback:
            bot.answer_callback_query(message_or_call.id, str(exc), show_alert=True)
        else:
            bot.reply_to(message_or_call, "❌ " + safe(exc))


# ---------------------------------------------------------------------------
# TELEGRAM STARS
# ---------------------------------------------------------------------------
def show_star_packages(chat_id):
    k = types.InlineKeyboardMarkup(row_width=2)
    for stars, points in STAR_PACKAGES.items():
        k.add(inline_button(f"⭐ {stars} Stars · +{fmt(points)} {safe(bal_name())}", f"pay:{stars}:{points}", "success"))
    bot.send_message(
        chat_id,
        "⭐ <b>LOYIHANI QO‘LLAB-QUVVATLASH</b>\n"
        f"Har bir paketning bonusi oldindan aniq ko‘rsatilgan. To‘lov tasdiqlangach aynan shu {safe(bal_name())} miqdori beriladi.",
        reply_markup=k,
    )


@bot.callback_query_handler(func=lambda call: call.data.startswith("pay:"))
def stars_payment_callback(call):
    allowed, reason = check_user_access(call.from_user.id)
    if not allowed:
        return bot.answer_callback_query(call.id, reason, show_alert=True)
    if not is_subscribed(call.from_user.id):
        return bot.answer_callback_query(call.id, "Avval majburiy kanalga obuna bo‘ling.", show_alert=True)
    try:
        _, stars_text, points_text = call.data.split(":")
        stars, points = int(stars_text), int(points_text)
        if STAR_PACKAGES.get(stars) != points:
            raise ValueError("Paket mos emas")
        if call.message.chat.type != "private":
            return bot.answer_callback_query(call.id, "Stars to‘lovi botning shaxsiy chatida amalga oshiriladi.", show_alert=True)
        payload = f"hreko:{call.from_user.id}:{stars}:{points}:{int(time.time())}:{(100000 + secrets.randbelow(900000))}"
        bot.answer_callback_query(call.id)
        bot.send_invoice(
            call.message.chat.id,
            title="Hreko Casic qo‘llab-quvvatlash",
            description=f"Aniq bonus: {fmt(points)} {bal_name()}",
            invoice_payload=payload,
            provider_token="",
            currency="XTR",
            prices=[types.LabeledPrice(label=f"{stars} Telegram Stars", amount=stars)],
        )
    except Exception:
        log.exception("Stars invoice error")
        bot.answer_callback_query(call.id, "To‘lov oynasini ochib bo‘lmadi.", show_alert=True)


@bot.pre_checkout_query_handler(func=lambda query: True)
def stars_pre_checkout(query):
    try:
        parts = query.invoice_payload.split(":")
        access_ok, _ = check_user_access(query.from_user.id)
        valid = (
            access_ok
            and len(parts) == 6
            and parts[0] == "hreko"
            and int(parts[1]) == query.from_user.id
            and query.currency == "XTR"
            and int(query.total_amount) == int(parts[2])
            and STAR_PACKAGES.get(int(parts[2])) == int(parts[3])
        )
    except Exception:
        valid = False
    bot.answer_pre_checkout_query(
        query.id,
        ok=valid,
        error_message="To‘lov ma’lumotlari mos kelmadi. Qayta urinib ko‘ring.",
    )


@bot.message_handler(content_types=["successful_payment"])
def stars_successful_payment(message):
    payment = message.successful_payment
    try:
        parts = payment.invoice_payload.split(":")
        if len(parts) != 6 or parts[0] != "hreko":
            raise ValueError("Noto‘g‘ri invoice payload")
        uid, stars, points = int(parts[1]), int(parts[2]), int(parts[3])
        if (
            uid != message.from_user.id
            or payment.currency != "XTR"
            or int(payment.total_amount) != stars
            or STAR_PACKAGES.get(stars) != points
        ):
            raise ValueError("To‘lov qiymatlari mos emas")
        ensure_user(message.from_user)  # to'lov qilgan foydalanuvchi qatori albatta mavjud bo'lsin
        now = datetime.now().isoformat(timespec="seconds")
        duplicate = False
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            exists = c.execute(
                "SELECT 1 FROM payments WHERE payload=?", (payment.telegram_payment_charge_id,)
            ).fetchone()
            if exists:
                duplicate = True
            else:
                c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (points, uid))
                c.execute(
                    "INSERT INTO payments(user_id,stars,points,payload,created_at) VALUES(?,?,?,?,?)",
                    (uid, stars, points, payment.telegram_payment_charge_id, now),
                )
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (uid, points, "Telegram Stars — aniq bonus", now),
                )
        if duplicate:
            return bot.send_message(message.chat.id, "✅ Bu to‘lov avval hisobga olingan.")
        bot.send_message(
            message.chat.id,
            f"✅ To‘lov tasdiqlandi! +<b>{fmt(points)} {safe(bal_name())}</b> balansingizga qo‘shildi.",
            reply_markup=main_keyboard(),
        )
        for admin_id in ADMIN_IDS:
            try:
                bot.send_message(admin_id, f"⭐ Yangi Stars to‘lovi\nID: <code>{uid}</code>\nStars: {stars}\nBonus: {fmt(points)} {safe(bal_name())}")
            except Exception:
                pass
    except Exception:
        log.exception("Stars payment processing failed")
        bot.send_message(message.chat.id, "To‘lov tekshiruvida muammo bo‘ldi. To‘lov ID sini admin bilan ulashing.")


# ---------------------------------------------------------------------------
# ADMIN PANEL
# ---------------------------------------------------------------------------
def send_admin_panel(chat_id):
    maintenance_label = "🛠 Texnik rejim: YOQILGAN" if get_setting("maintenance", "0") == "1" else "🟢 Texnik rejim: O‘CHIQ"
    bonus_ch = get_setting("bonus_channel", "") or "Belgilanmagan"
    bot.send_message(
        chat_id,
        "⚙️ <b>HREKO CASIC · BOSHQARUV MARKAZI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{maintenance_label}\n"
        f"🎁 Bonus kanali: <code>{safe(bonus_ch)}</code>",
        reply_markup=admin_keyboard(),
    )


def admin_prompt(message, action):
    prompts = {
        "add": "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>",
        "take": "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>",
        "promo": "Format: <code>KOD BALANS FOYDALANISH_SONI</code>",
        "channels": "Asosiy majburiy obuna kanallarini vergul bilan yuboring. O‘chirish uchun <code>off</code>.",
        "bonuschannel": "Faqat kunlik bonus / sovg‘a uchun majburiy kanal username yoki havolasini yuboring. O‘chirish uchun <code>off</code>.",
        "bonus": "Yangi kunlik bonus miqdorini yuboring. Masalan: <code>500</code>",
        "cooldown": "Format: <code>UMUMIY_COOLDOWN BANDIT_COOLDOWN</code>. Masalan: <code>5 5</code>.",
        "animation": "Natija animatsiyasi necha soniya bo‘lsin? 1–15 oralig‘ida yuboring.",
        "limit": "Kunlik o‘yin limitini yuboring. <code>0</code> — cheksiz.",
        "disablegame": "O‘chiriladigan o‘yinning slug nomini yuboring.",
        "banditsymboladd": "Format: <code>EMOJI|NOMI|IZOH</code>",
        "banditsymbolremove": "O‘chiriladigan qo‘shimcha Bandit belgisi ID raqamini yuboring.",
        "item": "Format: <code>EMOJI|NOMI|NARX|TAVSIF</code>",
        "game": "Format: <code>slug|Nomi|Emoji|Bonus|Cooldown|KunlikLimit|Rang|Tavsif</code>",
        "broadcast": "Barcha bot foydalanuvchilariga yuboriladigan xabarni yozing:",
        "ban": "Bloklanadigan foydalanuvchining Telegram ID raqamini yuboring:",
        "unban": "Blokdan chiqariladigan foydalanuvchining Telegram ID raqamini yuboring:",
        "welcome": "Yangi salomlashuv matnini yuboring. <code>{name}</code> foydalanuvchi ismi bilan almashtiriladi.",
        "startbonus": "Yangi foydalanuvchining boshlang‘ich sovg‘asini Balans miqdorida yuboring:",
        "currency": "Valyuta nomini yuboring. Masalan: <code>Balans</code>",
        "grantitem": "Format: <code>USER_ID ITEM_ID MIQDOR</code>",
        "lookup": "Tekshiriladigan foydalanuvchining Telegram ID sini yuboring:",
        "cancelmarket": "Qaytariladigan bozor e’lon ID sini yuboring:",
    }
    sent = bot.send_message(message.chat.id, prompts.get(action, "Qiymatni yuboring:"), reply_markup=types.ForceReply(selective=True))
    bot.register_next_step_handler(sent, admin_input, action)


def _send_broadcast_message(user_id, text):
    """HTML xato bo'lsa oddiy matn sifatida, 429 bo'lsa kutib qayta yuboradi."""
    for attempt in range(2):
        try:
            try:
                bot.send_message(user_id, text)
            except apihelper.ApiTelegramException as exc:
                if "parse entities" not in str(exc).lower():
                    raise
                bot.send_message(user_id, text, parse_mode="")
            return True
        except apihelper.ApiTelegramException as exc:
            if getattr(exc, "error_code", None) == 429 and attempt == 0:
                try:
                    wait = int((exc.result_json or {}).get("parameters", {}).get("retry_after", 1))
                except Exception:
                    wait = 1
                time.sleep(min(max(wait, 1), 30))
                continue
            return False
        except Exception:
            return False
    return False


def admin_input(message, action):
    if not is_admin(message.from_user.id) or message.chat.type != "private":
        return
    raw = (message.text or "").strip()
    if raw.lower() in ("/cancel", "bekor", "cancel"):
        return bot.send_message(message.chat.id, "❎ Amal bekor qilindi.", reply_markup=types.ReplyKeyboardRemove())
    try:
        if action in ("add", "take"):
            user_id, amount = map(int, raw.split())
            if amount <= 0:
                raise ValueError("Miqdor 0 dan katta bo‘lsin.")
            change_balance(
                user_id,
                amount if action == "add" else -amount,
                "Admin qo‘shdi" if action == "add" else "Admin ayirdi",
                allow_partial_deduct_to_zero=(action == "take"),
            )
            result = "✅ Balans yangilandi (minimal 0)."

        elif action == "promo":
            code, amount_text, uses_text = raw.split()
            code = code.upper()
            amount, uses = int(amount_text), int(uses_text)
            if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code) or amount < 1 or uses < 1:
                raise ValueError("Promo-kod yoki miqdor noto‘g‘ri.")
            with db() as c:
                c.execute(
                    "INSERT INTO promos(code,amount,uses_left,active) VALUES(?,?,?,1) "
                    "ON CONFLICT(code) DO UPDATE SET amount=excluded.amount,uses_left=excluded.uses_left,active=1",
                    (code, amount, uses),
                )
            result = f"✅ Promo yaratildi: <code>{safe(code)}</code> · {fmt(amount)} {safe(bal_name())} · {uses} marta."

        elif action == "channels":
            if raw.lower() == "off":
                set_setting("channel_list", "")
                result = "✅ Asosiy majburiy obuna o‘chirildi."
            else:
                channel_values = [x.strip() for x in raw.split(",") if x.strip()]
                set_setting("channel_list", ",".join(channel_values))
                result = "✅ Asosiy majburiy obuna kanallari saqlandi."

        elif action == "bonuschannel":
            if raw.lower() == "off":
                set_setting("bonus_channel", "")
                result = "✅ Bonus uchun alohida majburiy kanal o‘chirildi."
            else:
                ch_vals = [x.strip() for x in raw.split(",") if x.strip()]
                set_setting("bonus_channel", ",".join(ch_vals))
                result = f"✅ Bonus majburiy kanali saqlandi: <code>{safe(','.join(ch_vals))}</code>"

        elif action == "bonus":
            value = int(raw)
            if not 0 <= value <= 1_000_000:
                raise ValueError("Bonus 0–1 000 000 oralig‘ida bo‘lsin.")
            set_setting("daily_reward", value)
            result = f"✅ Kunlik bonus: {fmt(value)} {safe(bal_name())}."

        elif action == "cooldown":
            general, bandit_cd = map(int, raw.split())
            if not (0 <= general <= 86400 and 0 <= bandit_cd <= 86400):
                raise ValueError("Cooldown 0–86400 soniya oralig‘ida bo‘lsin.")
            set_setting("general_cooldown", general)
            set_setting("bandit_cooldown", bandit_cd)
            result = "✅ Umumiy va Bandit cooldownlari saqlandi."

        elif action == "animation":
            value = int(raw)
            if not 1 <= value <= 15:
                raise ValueError("Animatsiya 1–15 soniya oralig‘ida bo‘lsin.")
            set_setting("animation_seconds", value)
            result = f"✅ O‘yin natijasi {value} soniyalik animatsiya bilan ko‘rsatiladi."

        elif action == "limit":
            value = int(raw)
            if not 0 <= value <= 100000:
                raise ValueError("Limit 0–100 000 oralig‘ida bo‘lsin; 0 — cheksiz.")
            set_setting("game_daily_limit", value)
            set_setting("bandit_daily_limit", value)
            result = "✅ Kunlik limit o‘chirildi (cheksiz)." if value == 0 else f"✅ Kunlik limit har bir o‘yinga {value} marta qilindi."

        elif action == "disablegame":
            slug = raw.casefold()
            with db() as c:
                cur = c.execute("UPDATE custom_games SET active=0 WHERE slug=? AND active=1", (slug,))
            if not cur.rowcount:
                raise ValueError("Faol o‘yin slug topilmadi.")
            result = f"✅ <code>{safe(slug)}</code> o‘yini o‘chirildi."

        elif action == "banditsymboladd":
            parts = [part.strip() for part in raw.split("|", 2)]
            if len(parts) != 3:
                raise ValueError("Format: EMOJI|NOMI|IZOH")
            emoji, title, description = parts
            if not emoji or len(emoji) > 16 or not title or len(title) > 40 or len(description) > 120:
                raise ValueError("Matn uzunligi noto‘g‘ri.")
            if any(ch in emoji + title + description for ch in "\n\r"):
                raise ValueError("Yangi qator ishlatmang.")
            with db() as c:
                cur = c.execute(
                    "INSERT INTO bandit_symbols(emoji,title,description,active,created_by,created_at) "
                    "VALUES(?,?,?,1,?,?)",
                    (emoji, title, description, message.from_user.id, datetime.now().isoformat(timespec="seconds")),
                )
                symbol_id = cur.lastrowid
            result = f"✅ Bandit belgisi qo‘shildi: <b>{safe(emoji)} {safe(title)}</b> (ID: <code>{symbol_id}</code>)."

        elif action == "banditsymbolremove":
            symbol_id = int(raw)
            with db() as c:
                cur = c.execute("DELETE FROM bandit_symbols WHERE symbol_id=? AND active=1", (symbol_id,))
            if not cur.rowcount:
                raise ValueError("Faol qo‘shimcha belgi ID si topilmadi.")
            result = f"✅ Banditning qo‘shimcha belgisi #{symbol_id} o‘chirildi."

        elif action == "item":
            parts = raw.split("|", 3)
            if len(parts) != 4:
                raise ValueError("4 ta maydon kerak: emoji|nom|narx|tavsif")
            emoji, name, price_text, description = [x.strip() for x in parts]
            price = int(price_text)
            if not name or not 0 <= price <= 10_000_000:
                raise ValueError("Buyum nomi yoki narxi xato.")
            with db() as c:
                c.execute(
                    "INSERT INTO items(emoji,name,price,description,active) VALUES(?,?,?,?,1) "
                    "ON CONFLICT(name) DO UPDATE SET emoji=excluded.emoji,price=excluded.price,description=excluded.description,active=1",
                    (emoji or "🎁", name, price, description),
                )
            result = f"✅ Do‘konga <b>{safe(name)}</b> qo‘shildi yoki yangilandi."

        elif action == "game":
            parts = raw.split("|", 7)
            if len(parts) != 8:
                raise ValueError("Format: slug|Nomi|Emoji|Bonus|Cooldown|KunlikLimit|Rang|Tavsif")
            slug, title, emoji, reward_s, cooldown_s, limit_s, style, description = [x.strip() for x in parts]
            reward, cooldown, limit = int(reward_s), int(cooldown_s), int(limit_s)
            reserved = set(GAME_ALIASES) | {"profil", "admin", "help", "start", "menu"}
            if not re.fullmatch(r"[a-z0-9_]{2,24}", slug) or slug in reserved:
                raise ValueError("Slug 2–24 ta kichik lotin harfi/raqam/_ bo‘lsin.")
            if not title or not 0 <= reward <= 100_000 or not 0 <= cooldown <= 86400 or not 0 <= limit <= 100000:
                raise ValueError("Parametrlar noto‘g‘ri.")
            if style not in BUTTON_STYLES:
                raise ValueError("Rang primary, success yoki danger bo‘lsin.")
            with db() as c:
                c.execute(
                    "INSERT INTO custom_games(slug,title,emoji,reward,cooldown,daily_limit,style,description,active) "
                    "VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(slug) DO UPDATE SET title=excluded.title,emoji=excluded.emoji,reward=excluded.reward,"
                    "cooldown=excluded.cooldown,daily_limit=excluded.daily_limit,style=excluded.style,description=excluded.description,active=1",
                    (slug, title, emoji or "🎮", reward, cooldown, limit, style, description),
                )
            result = f"✅ <b>{safe(title)}</b> yangi o‘yini qo‘shildi."

        elif action == "broadcast":
            if not raw:
                raise ValueError("Xabar bo‘sh bo‘lmasin.")
            with db() as c:
                ids = [r["user_id"] for r in c.execute("SELECT user_id FROM users WHERE is_banned=0").fetchall()]
            sent_count, failed_count = 0, 0
            for user_id in ids:
                if _send_broadcast_message(user_id, raw):
                    sent_count += 1
                else:
                    failed_count += 1
                time.sleep(0.035)
            result = f"📨 Tarqatish tugadi. Yuborildi: {sent_count} · Yetib bormadi: {failed_count}."

        elif action in ("ban", "unban"):
            user_id = int(raw)
            with db() as c:
                cur = c.execute("UPDATE users SET is_banned=? WHERE user_id=?", (1 if action == "ban" else 0, user_id))
            if not cur.rowcount:
                raise ValueError("Foydalanuvchi topilmadi.")
            result = "🚫 Foydalanuvchi bloklandi." if action == "ban" else "✅ Foydalanuvchi blokdan chiqarildi."

        elif action == "welcome":
            if len(raw) > 3500:
                raise ValueError("Matn 3 500 belgidan oshmasin.")
            set_setting("welcome", raw)
            result = "✅ Bosh sahifa matni yangilandi."

        elif action == "startbonus":
            value = int(raw)
            if not 0 <= value <= 10_000_000:
                raise ValueError("Boshlang‘ich sovg‘a 0–10 000 000 oralig‘ida bo‘lsin.")
            set_setting("start_bonus", value)
            result = f"✅ Yangi foydalanuvchilar uchun sovg‘a: {fmt(value)} {safe(bal_name())}."

        elif action == "currency":
            if not raw or len(raw) > 20 or any(ch in raw for ch in "<>\n\r"):
                raise ValueError("Valyuta nomi 1–20 belgi bo‘lsin.")
            set_setting("currency_name", raw)
            result = f"✅ Virtual valyuta nomi <b>{safe(raw)}</b> bo‘ldi."

        elif action == "grantitem":
            user_id, item_id, quantity = map(int, raw.split())
            if quantity < 1 or quantity > 10000:
                raise ValueError("Miqdor 1–10 000 oralig‘ida bo‘lsin.")
            with db() as c:
                user_exists = c.execute("SELECT 1 FROM users WHERE user_id=?", (user_id,)).fetchone()
                item = c.execute("SELECT name FROM items WHERE item_id=?", (item_id,)).fetchone()
                if not user_exists or not item:
                    raise ValueError("Foydalanuvchi yoki buyum ID topilmadi.")
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                    (user_id, item_id, quantity),
                )
            result = f"✅ {user_id} foydalanuvchiga {safe(item['name'])} ×{quantity} berildi."

        elif action == "lookup":
            user_id = int(raw)
            target = get_user(user_id)
            if not target:
                raise ValueError("Foydalanuvchi topilmadi.")
            result = (
                f"👤 <b>FOYDALANUVCHI</b>\nID: <code>{user_id}</code>\n"
                f"Ism: {safe(target['first_name'])}\nUsername: @{safe(target['username'])}\n"
                f"Balans: <b>{fmt(target['balance'])} {safe(bal_name())}</b>\n"
                f"O‘yinlar: {target['games_played']} · Blok: {'ha' if target['is_banned'] else 'yo‘q'}"
            )

        elif action == "cancelmarket":
            listing_id = int(raw)
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                listing = c.execute(
                    "SELECT * FROM market_listings WHERE listing_id=? AND status='open'", (listing_id,)
                ).fetchone()
                if not listing:
                    raise ValueError("Faol e’lon topilmadi.")
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                    (listing['seller_id'], listing['item_id'], listing['quantity']),
                )
                c.execute("UPDATE market_listings SET status='cancelled' WHERE listing_id=?", (listing_id,))
            result = f"✅ #{listing_id} e’lon bekor qilindi, buyum sotuvchining inventariga qaytarildi."

        else:
            raise ValueError("Noma’lum admin amali.")

        admin_log(message.from_user.id, f"{action}: {raw[:300]}")
        bot.send_message(message.chat.id, result, reply_markup=admin_keyboard())
    except Exception as exc:
        log.exception("Admin input error: %s", action)
        bot.send_message(message.chat.id, "❌ Xatolik: " + safe(exc), reply_markup=admin_keyboard())


def send_bandit_symbols(chat_id):
    with db() as c:
        rows = c.execute(
            "SELECT symbol_id,emoji,title,description FROM bandit_symbols "
            "WHERE active=1 ORDER BY symbol_id"
        ).fetchall()
    if not rows:
        text = "📋 <b>QO‘SHIMCHA BANDIT BELGILARI</b>\n\nHozircha qo‘shimcha belgi yo‘q."
    else:
        lines = ["📋 <b>QO‘SHIMCHA BANDIT BELGILARI</b>"]
        for row in rows:
            desc = f" — {safe(row['description'])}" if row["description"] else ""
            lines.append(f"<code>{row['symbol_id']}</code> · {safe(row['emoji'])} <b>{safe(row['title'])}</b>{desc}")
        lines.append("\nO‘chirish uchun yuqoridagi ID raqamini yuboring.")
        text = "\n".join(lines)
    return bot.send_message(chat_id, text, reply_markup=technical_keyboard())


def admin_info(chat_id, action):
    with db() as c:
        if action == "stats":
            users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            banned = c.execute("SELECT COUNT(*) n FROM users WHERE is_banned=1").fetchone()["n"]
            total = c.execute("SELECT COALESCE(SUM(balance),0) n FROM users").fetchone()["n"]
            stars = c.execute("SELECT COALESCE(SUM(stars),0) n FROM payments").fetchone()["n"]
            return bot.send_message(chat_id, f"📊 <b>BOT STATISTIKASI</b>\n👥 Foydalanuvchilar: {users}\n🚫 Bloklangan: {banned}\n💠 Muomaladagi {safe(bal_name())}: {fmt(total)}\n⭐ Qabul qilingan Stars: {stars}")
        if action == "payments":
            rows = c.execute("SELECT user_id,stars,points,created_at FROM payments ORDER BY id DESC LIMIT 15").fetchall()
            lines = [f"{r['user_id']} — ⭐{r['stars']} → {fmt(r['points'])} {safe(bal_name())} · {r['created_at'][:16]}" for r in rows]
            return bot.send_message(chat_id, "💳 <b>OXIRGI STAR TO‘LOVLARI</b>\n" + ("\n".join(lines) if lines else "Hozircha to‘lov yo‘q."))
        if action == "logs":
            rows = c.execute("SELECT user_id,amount,reason,created_at FROM transactions ORDER BY id DESC LIMIT 20").fetchall()
            lines = [f"<code>{r['user_id']}</code> · {r['amount']:+} · {safe(r['reason'])} · {r['created_at'][:16]}" for r in rows]
            return bot.send_message(chat_id, "📜 <b>OXIRGI TRANZAKSIYALAR</b>\n" + ("\n".join(lines) if lines else "Tranzaksiya yo‘q."))
        if action == "users":
            rows = c.execute("SELECT user_id,first_name,balance,joined_at FROM users ORDER BY joined_at DESC LIMIT 20").fetchall()
            lines = [f"<code>{r['user_id']}</code> · {safe(r['first_name'])} · {fmt(r['balance'])} {safe(bal_name())}" for r in rows]
            return bot.send_message(chat_id, "👥 <b>SO‘NGGI FOYDALANUVCHILAR</b>\n" + ("\n".join(lines) if lines else "Foydalanuvchi yo‘q."))
        if action == "market":
            open_count = c.execute("SELECT COUNT(*) n FROM market_listings WHERE status='open'").fetchone()["n"]
            sold_count = c.execute("SELECT COUNT(*) n FROM market_listings WHERE status='sold'").fetchone()["n"]
            return bot.send_message(chat_id, f"🛒 <b>BOZOR NAZORATI</b>\nFaol e’lonlar: {open_count}\nSotilgan e’lonlar: {sold_count}")
        if action == "items":
            rows = c.execute("SELECT item_id,emoji,name,price,active FROM items ORDER BY item_id").fetchall()
            lines = [f"<code>{r['item_id']}</code> {r['emoji']} {safe(r['name'])} — {fmt(r['price'])} {safe(bal_name())} {'✅' if r['active'] else '⛔'}" for r in rows]
            return bot.send_message(chat_id, "📦 <b>BUYUMLAR KATALOGI</b>\n" + ("\n".join(lines) if lines else "Bo‘sh."))
        if action == "games":
            rows = c.execute("SELECT slug,title,reward,cooldown,daily_limit,style,active FROM custom_games ORDER BY title").fetchall()
            lines = [f"<code>{r['slug']}</code> {safe(r['title'])} · +{r['reward']} · {r['cooldown']}s · kuniga {r['daily_limit']} · {r['style']} · {'✅' if r['active'] else '⛔'}" for r in rows]
            return bot.send_message(chat_id, "🧩 <b>QO‘SHILGAN O‘YINLAR</b>\n" + ("\n".join(lines) if lines else "Hali maxsus o‘yin qo‘shilmagan."))
        if action == "promos":
            rows = c.execute("SELECT code,amount,uses_left,active FROM promos ORDER BY code").fetchall()
            lines = [f"<code>{safe(r['code'])}</code> · {fmt(r['amount'])} · qoldi {r['uses_left']} · {'✅' if r['active'] else '⛔'}" for r in rows]
            return bot.send_message(chat_id, "🎟 <b>PROMO-KODLAR</b>\n" + ("\n".join(lines) if lines else "Promo yo‘q."))


# ---------------------------------------------------------------------------
# HELP / COMMANDS / ROUTERS
# ---------------------------------------------------------------------------
def help_text():
    return (
        "ℹ️ <b>HREKO CASIC — YORDAM</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>ASOSIY BUYRUQLAR</b>\n"
        "/start — botni boshlash va menyu\n"
        "/profile — profilingiz\n"
        "/balance — Balans ko‘rsatkichingiz\n"
        "/games — o‘yinlar ro‘yxati\n"
        "/daily — kunlik sovg‘a (bonus kanali talab qilinishi mumkin)\n"
        "/loot — bepul kunlik quti\n"
        "/inventory — inventar\n"
        "/shop — do‘kon\n"
        "/market — o‘yinchilar bozori\n"
        "/sell ID MIQDOR NARX — buyumni sotuvga qo‘yish\n"
        "/buy E’LON_ID — bozor e’lonini sotib olish\n"
        "/promo — promo-kod kiritish\n"
        "/top — TOP-10 reyting\n"
        "/id — Telegram ID raqamingiz\n"
        "/terms — bot qoidalari\n"
        "/paysupport — to‘lov yoki bonus bo‘yicha yordam\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>KLAN / DO‘ST TIZIMI</b>\n"
        "/klan — klan holati va menyu\n"
        "/klan_yarat NOMI — klan yaratish\n"
        "/klan_kir ID_YOKI_NOMI — klan/do‘st jamoasiga kirish\n"
        "/klan_daraja — balans bilan daraja oshirish (har darajada 2x)\n"
        "/klan_chiq — klandan chiqish\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>BALANS O‘TKAZISH</b>\n"
        "• Kimningdir xabarini forward qilib <code>+ 500</code> yozing\n"
        "• Yoki <code>+ 500 @username</code> yuboring\n"
        f"• Kunlik limit: <b>{fmt(DAILY_TRANSFER_LIMIT)}</b>. Undan ko‘p o‘tkazish uchun do‘kondan "
        f"<b>{safe(GLOVE_ITEM_NAME)}</b> ({fmt(GLOVE_ITEM_PRICE)}) sotib oling (ishlatilgach inventardan olinadi).\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>O‘YINLAR</b>\n"
        "<code>bandit 1000</code> · <code>ruletka 1000</code> · <code>futbol 100</code> · "
        "<code>basketbol 100</code> · <code>dart 100</code> · <code>bouling 100</code>\n"
        "Ruletkada sharcha doira ichida aylanib 0x, 1.5x, 2x, 2.5x, 3x, -1x yoki -2x da to‘xtaydi.\n"
        "Balans hech qachon 0 dan pastga tushmaydi."
    )


def resolve_text_command(message):
    """Xabar matnini bot amaliga moslaydi va bajariladigan funksiyani qaytaradi (hech narsa bajarmaydi).
    Mos kelmasa None. Shunday qilib guruhdagi oddiy suhbatga bot aralashmaydi."""
    raw = (message.text or "").strip()
    if not raw:
        return None
    text = raw
    if text.startswith("/"):
        first, *rest = text.split(maxsplit=1)
        command = first.split("@", 1)[0].lower()
        arg_text = rest[0].strip() if rest else ""

        if command == "/bandit":
            base = 100
            if arg_text:
                try:
                    base = int(arg_text.split()[0])
                except ValueError:
                    return lambda: bot.reply_to(message, "Format: /bandit 100")
            return lambda: play_bandit(message, base)

        game_commands = {
            "/futbol": "football", "/football": "football",
            "/basketbol": "basket", "/basket": "basket",
            "/dart": "dart", "/bouling": "bowling", "/bowling": "bowling",
            "/ruletka": "wheel",
        }
        if command in game_commands:
            game_id = game_commands[command]
            try:
                amount = int(arg_text.split()[0]) if arg_text else 100
            except ValueError:
                return lambda: bot.reply_to(message, "Balans qiymatini butun son bilan yozing. Masalan: /futbol 100")
            return lambda: play_dice_game(message, game_id, amount)

        if command == "/klan":
            return lambda: show_clan_info(message.chat.id, message.from_user.id)
        if command == "/klan_yarat":
            return lambda: create_clan(message, arg_text)
        if command == "/klan_kir":
            return lambda: join_clan(message, arg_text)
        if command == "/klan_daraja":
            return lambda: upgrade_clan(message.chat.id, message.from_user.id)
        if command == "/klan_chiq":
            return lambda: leave_clan(message)

        command_map = {
            "/profile": "profile", "/balance": "balance", "/games": "games",
            "/daily": "daily", "/loot": "loot", "/inventory": "inventory",
            "/shop": "shop", "/market": "market", "/top": "top",
            "/help": "help", "/id": "id", "/promo": "promo",
        }
        if command == "/sell":
            parts = arg_text.split()
            if len(parts) != 3:
                return lambda: bot.reply_to(message, "Format: <code>/sell ITEM_ID MIQDOR NARX</code>")

            def run_sell():
                try:
                    numbers = [int(p) for p in parts]
                except ValueError:
                    return bot.reply_to(message, "❌ Format: <code>/sell ITEM_ID MIQDOR NARX</code> — hammasi butun son bo‘lsin.")
                create_listing(message, *numbers)
            return run_sell
        if command == "/buy":
            def run_buy():
                try:
                    listing_id = int(arg_text)
                except ValueError:
                    return bot.reply_to(message, "Format: <code>/buy E’LON_ID</code>")
                buy_listing(message, listing_id, False)
            return run_buy
        if command in ("/start", "/menu"):
            return lambda: send_home(message.chat.id, message.from_user.first_name or "do‘stim")
        if command in command_map:
            action = command_map[command]
            return lambda: route_simple_command(message, action)
        return None

    lower = text.casefold().strip()
    bandit_match = re.fullmatch(r"(?:🎰\s*)?bandit(?:\s+([+-]?\d+))?", lower, flags=re.IGNORECASE)
    if bandit_match:
        base = int(bandit_match.group(1) or 100)
        return lambda: play_bandit(message, base)
    for alias, game_id in sorted(GAME_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        match = re.fullmatch(re.escape(alias.casefold()) + r"(?:\s+([+-]?\d+))?", lower)
        if match:
            amount = int(match.group(1) or 100)
            if game_id == "bandit":
                return lambda: play_bandit(message, amount)
            if game_id in ("football", "basket", "dart", "bowling", "wheel"):
                return lambda: play_dice_game(message, game_id, amount)
            return lambda: None

    with db() as c:
        custom = c.execute(
            "SELECT slug,title FROM custom_games WHERE active=1"
        ).fetchall()
    for row in custom:
        for name in (row["slug"].casefold(), row["title"].casefold()):
            match = re.fullmatch(re.escape(name) + r"(?:\s+(\d+))?", lower)
            if match:
                slug = row["slug"]
                amount = int(match.group(1) or 100)
                return lambda: play_custom_game(message, slug, amount)
    return None


def route_simple_command(message, action):
    uid = message.from_user.id
    if action == "profile":
        return show_profile(message.chat.id, uid)
    if action == "balance":
        return bot.reply_to(message, f"💠 Balansingiz: <b>{fmt(get_balance(uid))} {safe(bal_name())}</b>")
    if action == "games":
        return bot.send_message(message.chat.id, games_menu_text())
    if action == "clan":
        return show_clan_info(message.chat.id, uid)
    if action == "daily":
        return daily_bonus(message)
    if action == "loot":
        return open_free_loot(message)
    if action == "inventory":
        return show_inventory(message.chat.id, uid)
    if action == "shop":
        return show_shop(message.chat.id)
    if action == "market":
        return show_market(message.chat.id)
    if action == "top":
        return show_leaderboard(message.chat.id)
    if action == "help":
        return bot.send_message(message.chat.id, help_text(), reply_markup=main_keyboard())
    if action == "id":
        return bot.reply_to(message, f"🆔 Telegram ID: <code>{uid}</code>")
    if action == "promo":
        sent = bot.send_message(message.chat.id, "🎟 Promo-kodni yuboring:", reply_markup=types.ForceReply(selective=True))
        bot.register_next_step_handler(sent, redeem_promo)


@bot.message_handler(commands=["start", "menu"])
def start_handler(message):
    if not message.from_user or message.from_user.is_bot:
        return
    ensure_user(message.from_user)
    allowed, reason = check_user_access(message.from_user.id)
    if not allowed:
        return bot.send_message(message.chat.id, reason)
    if not is_subscribed(message.from_user.id):
        return subscription_prompt(message.chat.id)
    send_home(message.chat.id, message.from_user.first_name or "do‘stim")


@bot.message_handler(commands=["terms"])
def terms_handler(message):
    text = (
        "📜 <b>HREKO CASIC QOIDALARI</b>\n"
        "1. Balans — faqat bot ichidagi virtual ball. Minimal balans 0, manfiyga tushmaydi.\n"
        "2. Har qanday o‘yinda (admin qo‘shgan o‘yinlarda ham) yutqazsangiz tikilgan miqdor balansdan ayiriladi va qaytarilmaydi.\n"
        "3. Ruletkada sharcha 0x da to‘xtasa tikilgan miqdor ayiriladi; -1x va -2x da mos ravishda 1x va 2x ayiriladi (0 dan pastga tushmaydi).\n"
        f"4. Kunlik o‘tkazma limiti {fmt(DAILY_TRANSFER_LIMIT)}; undan ko‘p o‘tkazish uchun {safe(GLOVE_ITEM_NAME)} ({fmt(GLOVE_ITEM_PRICE)}) kerak.\n"
        "5. Klan darajasi oshgan sari har safar 2x ko‘proq balans talab qilinadi."
    )
    bot.send_message(message.chat.id, text)


@bot.message_handler(commands=["paysupport", "support"])
def payment_support_handler(message):
    if message.chat.type != "private":
        return bot.reply_to(message, "🔐 To‘lov bo‘yicha yordamni bot bilan shaxsiy chatda yuboring: /paysupport")
    sent = bot.send_message(
        message.chat.id,
        "🧾 To‘lov yoki bonus bo‘yicha muammoni bitta xabarda yozing. Adminlarga yuboraman.",
        reply_markup=types.ForceReply(selective=True),
    )
    bot.register_next_step_handler(sent, forward_support_request)


def forward_support_request(message):
    text = (message.text or "").strip()
    if not text:
        return bot.reply_to(message, "Iltimos, muammoni matn ko‘rinishida yozing.")
    sent_to = 0
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(
                admin_id,
                "🧾 <b>TO‘LOV / YORDAM MUROJAATI</b>\n"
                f"Foydalanuvchi: <code>{message.from_user.id}</code>\n"
                f"Username: @{safe(message.from_user.username or 'yo‘q')}\n"
                f"Xabar: {safe(text)}",
            )
            sent_to += 1
        except Exception:
            log.exception("Support notice failed for admin %s", admin_id)
    if sent_to:
        bot.reply_to(message, "✅ Murojaatingiz adminlarga yuborildi.")
    else:
        bot.reply_to(message, "⚠️ Hozir adminlarga xabar yetkazilmadi. Keyinroq urinib ko‘ring.")


@bot.message_handler(commands=["admin"])
def admin_handler(message):
    if not message.from_user or not is_admin(message.from_user.id):
        return bot.reply_to(message, "⛔ Ruxsat yo‘q.")
    if message.chat.type != "private":
        return bot.reply_to(message, "🔐 Admin panel faqat bot bilan shaxsiy chatda ishlaydi.")
    send_admin_panel(message.chat.id)


MENU_MAP = {
    "👤 profil": "profile", "profil": "profile",
    "💠 balans": "balance", "balans": "balance",
    "🎮 o‘yinlar": "games", "🎮 o'yinlar": "games", "o‘yinlar": "games",
    "🛡 klan": "clan", "klan": "clan", "do‘st": "clan",
    "🎁 kunlik bonus": "daily", "kunlik bonus": "daily",
    "🎒 inventar": "inventory", "inventar": "inventory",
    "🏪 do‘kon": "shop", "do‘kon": "shop", "do'kon": "shop",
    "🛒 bozor": "market", "bozor": "market",
    "🎁 kunlik sovg‘a": "loot", "kunlik sovg‘a": "loot",
    "🎁 bepul quti": "loot", "bepul quti": "loot",
    "🏆 reyting": "top", "reyting": "top",
    "⭐ stars": "stars",
    "⭐ stars orqali qo‘llab-quvvatlash": "stars",
    "🎟 promo-kod": "promo", "promo-kod": "promo",
    "ℹ️ yordam": "help", "yordam": "help",
}


@bot.message_handler(content_types=["text"], func=lambda m: True)
def text_router(message):
    if not message.from_user or message.from_user.is_bot:
        return
    uid = message.from_user.id
    private = message.chat.type == "private"
    text = (message.text or "").strip()
    lower = text.casefold()

    if is_admin(uid) and private and text == "⚙️ Admin panel":
        ensure_user(message.from_user)
        return send_admin_panel(message.chat.id)

    # Avval xabar botga tegishlimi-yo'qmi aniqlanadi (hech narsa bajarilmaydi)
    handler = None
    if looks_like_transfer(message):
        handler = lambda: try_handle_transfer_message(message)
    elif lower in MENU_MAP:
        menu_action = MENU_MAP[lower]
        if menu_action == "stars":
            handler = lambda: show_star_packages(message.chat.id)
        else:
            handler = lambda: route_simple_command(message, menu_action)
    else:
        handler = resolve_text_command(message)

    # Guruhdagi oddiy suhbatga aralashmaymiz: obuna talabi ham, javob ham faqat bot buyruqlariga
    if handler is None and not private:
        return

    ensure_user(message.from_user)
    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.send_message(message.chat.id, reason)
    if not is_subscribed(uid):
        return subscription_prompt(message.chat.id)

    if handler is None:
        return bot.send_message(message.chat.id, "Menyudan foydalaning yoki o‘yin nomini yuboring. /help", reply_markup=main_keyboard())
    handler()


def callback_actor_message(call):
    source = call.message
    return SimpleNamespace(
        from_user=call.from_user,
        chat=source.chat,
        message_id=getattr(source, "message_id", 0),
        date=getattr(source, "date", None),
        content_type="text",
    )


@bot.callback_query_handler(func=lambda call: True)
def callback_router(call):
    data = call.data or ""
    uid = call.from_user.id
    try:
        if data != "checksub" and not is_admin(uid):
            allowed, reason = check_user_access(uid)
            if not allowed:
                return bot.answer_callback_query(call.id, reason, show_alert=True)
            if not is_subscribed(uid):
                return bot.answer_callback_query(call.id, "Avval majburiy kanalga obuna bo‘ling.", show_alert=True)
        if data == "checksub":
            forget_subscription(uid)
            if is_subscribed(uid):
                bot.answer_callback_query(call.id, "Obuna tasdiqlandi!")
                return bot.send_message(call.message.chat.id, "✅ Xush kelibsiz!", reply_markup=main_keyboard())
            return bot.answer_callback_query(call.id, "Hali barcha kanallarga obuna bo‘lmagansiz.", show_alert=True)

        if data.startswith("clan:"):
            sub = data.split(":", 1)[1]
            bot.answer_callback_query(call.id)
            if sub == "upgrade":
                return upgrade_clan(call.message.chat.id, uid)
            if sub == "leave":
                return leave_clan(callback_actor_message(call))

        if data.startswith("adm:"):
            if not is_admin(uid) or call.message.chat.type != "private":
                return bot.answer_callback_query(call.id, "Ruxsat yo‘q.", show_alert=True)
            action = data.split(":", 1)[1]
            bot.answer_callback_query(call.id)
            if action == "home":
                return send_admin_panel(call.message.chat.id)
            if action == "tech":
                return send_technical_panel(call.message.chat.id)
            if action in ("maintenance", "loot"):
                key = "maintenance" if action == "maintenance" else "loot_enabled"
                new_value = "0" if get_setting(key, "0" if action == "maintenance" else "1") == "1" else "1"
                set_setting(key, new_value)
                admin_log(uid, f"{key}={new_value}")
                label = "Texnik rejim" if action == "maintenance" else "Bepul sovg‘a qutisi"
                bot.send_message(call.message.chat.id, f"✅ {label} " + ("yoqildi." if new_value == "1" else "o‘chirildi."))
                return send_admin_panel(call.message.chat.id)
            if action in ("stats", "payments", "logs", "users", "market", "items", "games", "promos"):
                return admin_info(call.message.chat.id, action)
            return admin_prompt(call.message, action)

        if data.startswith("admtech:"):
            if not is_admin(uid) or call.message.chat.type != "private":
                return bot.answer_callback_query(call.id, "Ruxsat yo‘q.", show_alert=True)
            action = data.split(":", 1)[1]
            bot.answer_callback_query(call.id)
            if action == "home":
                return send_admin_panel(call.message.chat.id)
            if action == "gamelist":
                return admin_info(call.message.chat.id, "games")
            if action == "banditlist":
                return send_bandit_symbols(call.message.chat.id)
            if action == "colors":
                new_value = "0" if get_setting("button_colors", "0") == "1" else "1"
                set_setting("button_colors", new_value)
                admin_log(uid, f"button_colors={new_value}")
                bot.send_message(call.message.chat.id, "🎨 Tugma ranglari " + ("yoqildi." if new_value == "1" else "o‘chirildi."))
                return send_technical_panel(call.message.chat.id)
            action = {"banditadd": "banditsymboladd", "banditremove": "banditsymbolremove"}.get(action, action)
            return admin_prompt(call.message, action)

        if data.startswith("game:"):
            game_id = data.split(":", 1)[1]
            if game_id == "bandit":
                bot.answer_callback_query(call.id)
                return play_bandit(callback_actor_message(call), 100)
            if game_id in ("football", "basket", "dart", "bowling", "wheel"):
                bot.answer_callback_query(call.id)
                return play_dice_game(callback_actor_message(call), game_id)

        if data.startswith("custom:"):
            slug = data.split(":", 1)[1]
            bot.answer_callback_query(call.id)
            return play_custom_game(callback_actor_message(call), slug)

        if data.startswith("shopbuy:"):
            item_id = int(data.split(":", 1)[1])
            error = None
            item = None
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                item = c.execute("SELECT * FROM items WHERE item_id=? AND active=1", (item_id,)).fetchone()
                if not item:
                    error = "Buyum topilmadi."
                else:
                    cur = c.execute(
                        "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                        (item["price"], uid, item["price"]),
                    )
                    if not cur.rowcount:
                        error = f"{bal_name()} yetarli emas."
                    else:
                        c.execute(
                            "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) "
                            "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1",
                            (uid, item_id),
                        )
                        c.execute(
                            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                            (uid, -item["price"], "Do‘kon: " + item["name"], datetime.now().isoformat(timespec="seconds")),
                        )
            if error:
                return bot.answer_callback_query(call.id, error, show_alert=True)
            bot.answer_callback_query(call.id, "Xarid muvaffaqiyatli!")
            return bot.send_message(call.message.chat.id, f"✅ {item['emoji']} <b>{safe(item['name'])}</b> inventaringizga qo‘shildi.")

        if data.startswith("marketbuy:"):
            listing_id = int(data.split(":", 1)[1])
            return buy_listing(call, listing_id, True)

        if data.startswith("pay:"):
            return stars_payment_callback(call)

        bot.answer_callback_query(call.id, "Tugma eskirgan. Menyuni qayta oching.")
    except Exception:
        log.exception("Callback failed: %s", data)
        try:
            bot.answer_callback_query(call.id, "Xatolik. Qayta urinib ko‘ring.", show_alert=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# STARTUP / GRACEFUL ERRORS
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    init_db()
    try:
        bot.set_my_commands([
            types.BotCommand("start", "Botni boshlash"),
            types.BotCommand("help", "Yordam va buyruqlar"),
            types.BotCommand("games", "O‘yinlar"),
            types.BotCommand("klan", "Klan / do‘st tizimi"),
            types.BotCommand("klan_yarat", "Klan yaratish"),
            types.BotCommand("klan_daraja", "Klan darajasini oshirish (2x)"),
            types.BotCommand("bandit", "Bandit 100"),
            types.BotCommand("ruletka", "Ruletka 100"),
            types.BotCommand("futbol", "Futbol o‘yini"),
            types.BotCommand("basketbol", "Basketbol o‘yini"),
            types.BotCommand("dart", "Dart o‘yini"),
            types.BotCommand("bouling", "Bouling o‘yini"),
            types.BotCommand("profile", "Profil"),
            types.BotCommand("balance", "Balans"),
            types.BotCommand("daily", "Kunlik bonus"),
            types.BotCommand("loot", "Kunlik sovg‘a qutisi"),
            types.BotCommand("inventory", "Inventar"),
            types.BotCommand("shop", "Do‘kon"),
            types.BotCommand("market", "Bozor"),
            types.BotCommand("top", "Reyting"),
            types.BotCommand("terms", "Bot qoidalari"),
            types.BotCommand("paysupport", "To‘lov bo‘yicha yordam"),
        ])
    except Exception:
        log.exception("Bot command menu could not be set")
    if not ADMIN_IDS:
        log.warning("ADMIN_IDS bo'sh: admin panel hech kimga ochilmaydi (.env ga ADMIN_IDS=123,456 yozing).")
    try:
        bot.remove_webhook()
    except Exception:
        log.exception("Webhook o'chirilmadi")
    log.info("Hreko Casic started. DB=%s | admins=%s", DB_PATH, len(ADMIN_IDS))
    # Kutilayotgan yangilanishlar (jumladan to'lovlar) o'tkazib yuborilmaydi
    bot.infinity_polling(
        timeout=30,
        long_polling_timeout=30,
        allowed_updates=["message", "callback_query", "pre_checkout_query"],
    )
