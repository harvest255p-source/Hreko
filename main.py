#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HREKO CASIC — Uzbek Telegram arcade bot

Features:
- Direct text commands: "bandit 100", "futbol", "dart", etc. (works in groups)
- New users receive 5,000 free Vault points
- Free arcade games with positive-only rewards (no stakes, no balance loss)
- Daily free loot box, inventory, shop, player-to-player virtual marketplace
- Telegram Stars support with fixed, clearly stated virtual-point bonuses
- Hidden admin panel, promo codes, channels, broadcasts, moderation and game setup
- SQLite persistence and safe upgrade from the previous Hreko / old saver.db schema

IMPORTANT:
Games do not accept bets and never deduct points for a game result.
Stars support gives the exact bonus shown before payment; it does not buy random loot.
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

from dotenv import load_dotenv
import telebot
from telebot import types

# ---------------------------------------------------------------------------
# CONFIGURATION
# ---------------------------------------------------------------------------
load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {
    int(value) for value in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",")
    if value.isdigit()
}
DB_PATH = os.getenv("DB_PATH", "saver.db").strip() or "saver.db"

if not TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. .env faylida BOT_TOKEN=... ni kiriting.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("hreko_casic")
bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=True, num_threads=8)
DB_LOCK = threading.RLock()

START_BONUS = 5000
MAX_BANDIT_BASE = 1_000_000_000_000
STAR_PACKAGES = {
    10: 1000,
    25: 3000,
    50: 7000,
    100: 16000,
}
BUTTON_STYLES = {"primary", "success", "danger"}

DEFAULT_SETTINGS = {
    "welcome": (
        "🌌 <b>HREKO CASIC</b> ga xush kelibsiz, {name}!\n\n"
        "🎮 Mini-o‘yinlar, bepul sovg‘alar, inventar va bozor sizni kutmoqda.\n"
        "💠 Boshlang‘ich sovg‘a: <b>5 000 Vault</b>"
    ),
    "daily_reward": "500",
    "currency_name": "Vault",
    "channel_list": "",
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
    """One short-lived SQLite connection per operation; safe for bot threads."""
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
    """Create current schema and migrate the previous uploaded saver.db safely."""
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT DEFAULT '',
            first_name TEXT DEFAULT '',
            balance INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT,
            last_daily TEXT,
            games_played INTEGER NOT NULL DEFAULT 0,
            wins INTEGER NOT NULL DEFAULT 0,
            is_banned INTEGER NOT NULL DEFAULT 0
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

        # Handle older Hreko DBs whose users table has fewer columns.
        add_column_if_missing(c, "users", "wins", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(c, "users", "is_banned", "INTEGER NOT NULL DEFAULT 0")
        add_column_if_missing(c, "items", "active", "INTEGER NOT NULL DEFAULT 1")

        for key, value in DEFAULT_SETTINGS.items():
            c.execute(
                "INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",
                (key, value),
            )
        # Normalize the earlier default label "ball" to the requested Vault name,
        # while preserving any custom currency name chosen by the admin.
        currency = c.execute("SELECT value FROM settings WHERE key='currency_name'").fetchone()
        if currency and str(currency["value"]).strip().casefold() in ("ball", "points", "point"):
            c.execute("UPDATE settings SET value='Vault' WHERE key='currency_name'")

        # Migrate legacy shop_items from the user's earlier main.py.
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
                # Move inventory rows only where the item ID had to change.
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
                "INSERT OR IGNORE INTO items(emoji,name,price,description) VALUES(?,?,?,?)",
                (emoji, name, price, description),
            )

        # Prevent duplicate Stars charge IDs from ever being credited twice.
        c.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_unique_payload "
            "ON payments(payload) WHERE payload IS NOT NULL AND payload!=''"
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_market_open ON market_listings(status, listing_id DESC)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_users_balance ON users(balance DESC)")
        # A challenge marked as processing (1) was locked before its animation.
        # If the bot stopped mid-animation, let the user retry the still-valid task.
        c.execute(
            "UPDATE game_challenges SET used=0 WHERE used=1 AND expires_at > CAST(strftime('%s','now') AS INTEGER)"
        )


def get_setting(key, fallback=""):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else fallback


def set_setting(key, value):
    with db() as c:
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def vault_name():
    return get_setting("currency_name", "Vault") or "Vault"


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
    """Create new users with the welcome gift exactly once; update profile details."""
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        exists = c.execute(
            "SELECT user_id FROM users WHERE user_id=?", (user.id,)
        ).fetchone()
        if not exists:
            start_bonus = max(0, int(get_setting("start_bonus", str(START_BONUS))))
            c.execute(
                "INSERT INTO users(user_id,username,first_name,balance,joined_at) VALUES(?,?,?,?,?)",
                (user.id, user.username or "", user.first_name or "Foydalanuvchi", start_bonus, now),
            )
            if start_bonus:
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (user.id, start_bonus, "Boshlang‘ich sovg‘a", now),
                )
        else:
            c.execute(
                "UPDATE users SET username=?,first_name=? WHERE user_id=?",
                (user.username or "", user.first_name or "Foydalanuvchi", user.id),
            )


def get_user(user_id):
    with db() as c:
        return c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


def get_balance(user_id):
    row = get_user(user_id)
    return int(row["balance"]) if row else 0


def change_balance(user_id, amount, reason):
    amount = int(amount)
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if amount < 0:
            cur = c.execute(
                "UPDATE users SET balance=balance+? WHERE user_id=? AND balance>=?",
                (amount, user_id, -amount),
            )
        else:
            cur = c.execute(
                "UPDATE users SET balance=balance+? WHERE user_id=?",
                (amount, user_id),
            )
        if not cur.rowcount:
            row = c.execute("SELECT user_id FROM users WHERE user_id=?", (user_id,)).fetchone()
            if not row:
                raise ValueError("Foydalanuvchi topilmadi. U avval botga /start yuborsin.")
            raise ValueError("Balansda yetarli Vault yo‘q.")
        c.execute(
            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
            (user_id, amount, reason, now),
        )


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
    """Plain inline buttons by default; native color styling is an admin opt-in."""
    kwargs = {"text": text, "callback_data": callback_data}
    if get_setting("button_colors", "0") == "1" and style in BUTTON_STYLES:
        try:
            return types.InlineKeyboardButton(style=style, **kwargs)
        except TypeError:
            pass
    return types.InlineKeyboardButton(**kwargs)


def reply_button(text, style="primary"):
    """Reply keyboard stays neutral unless the admin enables supported styles."""
    if get_setting("button_colors", "0") == "1" and style in BUTTON_STYLES:
        try:
            return types.KeyboardButton(text=text, style=style)
        except TypeError:
            pass
    return types.KeyboardButton(text=text)

def main_keyboard():
    """Compact, neutral two-column main menu."""
    k = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    k.row(reply_button("👤 Profil"), reply_button("💠 Balans"))
    k.row(reply_button("🎮 O‘yinlar"), reply_button("🎁 Kunlik bonus"))
    k.row(reply_button("🎒 Inventar"), reply_button("🏪 Do‘kon"))
    k.row(reply_button("🛒 Bozor"), reply_button("🏆 Reyting"))
    k.row(reply_button("🎁 Kunlik sovg‘a"), reply_button("🎟 Promo-kod"))
    k.row(reply_button("⭐ Stars"), reply_button("ℹ️ Yordam"))
    return k


def games_menu_text():
    """List games as plain text; users start them by typing a name and amount."""
    lines = [
        "🎮 <b>HREKO CASIC · O‘YINLAR</b>",
        "━━━━━━━━━━━━━━━━━━",
        "<code>bandit 1000</code> — belgilar aylanishi",
        "<code>futbol 1000</code> — futbol",
        "<code>basketbol 1000</code> — basketbol",
        "<code>dart 1000</code> — dart",
        "<code>bouling 1000</code> — bouling",
        "<code>ruletka 1000</code> — omad g‘ildiragi",
        "━━━━━━━━━━━━━━━━━━",
        "O‘yinni boshlash uchun nomi va Vault miqdorini shu chatga yozing. O‘yin xabarlarida inline tugmalar bo‘lmaydi.",
    ]
    with db() as c:
        custom = c.execute(
            "SELECT slug,title,emoji FROM custom_games WHERE active=1 ORDER BY title LIMIT 30"
        ).fetchall()
    if custom:
        lines.extend(["━━━━━━━━━━━━━━━━━━", "<b>ADMIN QO‘SHGAN O‘YINLAR</b>"])
        for row in custom:
            lines.append(f"{row['emoji']} <code>{safe(row['title'])}</code> — nomini yozib boshlang")
    return "\n".join(lines)


def games_keyboard():
    """Kept for old callers; the public games menu intentionally has no inline keys."""
    return None

def admin_keyboard():
    k = types.InlineKeyboardMarkup(row_width=2)
    rows = [
        ("➕ Vault qo‘shish", "adm:add", "success"),
        ("➖ Vault ayirish", "adm:take", "danger"),
        ("🎟 Promo yaratish", "adm:promo", "success"),
        ("📣 Majburiy obuna", "adm:channels", "primary"),
        ("🎁 Kunlik bonus", "adm:bonus", "success"),
        ("🛍 Buyum qo‘shish", "adm:item", "success"),
        ("📨 Xabar tarqatish", "adm:broadcast", "primary"),
        ("🚫 Foydalanuvchini bloklash", "adm:ban", "danger"),
        ("✅ Blokdan chiqarish", "adm:unban", "success"),
        ("📝 Salomlashuv matni", "adm:welcome", "primary"),
        ("📊 Statistika", "adm:stats", "primary"),
        ("💳 Stars to‘lovlari", "adm:payments", "primary"),
        ("📜 Tranzaksiyalar", "adm:logs", "primary"),
        ("👥 Foydalanuvchilar", "adm:users", "primary"),
        ("🛒 Bozor nazorati", "adm:market", "primary"),
        ("📦 Buyumlar ro‘yxati", "adm:items", "primary"),
        ("🧩 O‘yinlar ro‘yxati", "adm:games", "primary"),
        ("🎟 Promo ro‘yxati", "adm:promos", "primary"),
        ("🎁 Bepul quti sozlash", "adm:loot", "success"),
        ("💠 Boshlang‘ich sovg‘a", "adm:startbonus", "primary"),
        ("🪙 Valyuta nomi", "adm:currency", "primary"),
        ("🎒 Inventarga buyum berish", "adm:grantitem", "success"),
        ("🔎 Foydalanuvchini ko‘rish", "adm:lookup", "primary"),
        ("↩️ Bozor e’lonini qaytarish", "adm:cancelmarket", "danger"),
        ("🧰 Texnik bo‘lim", "adm:tech", "success"),
        ("🛠 Texnik rejim", "adm:maintenance", "danger"),
    ]
    for label, data, style in rows:
        k.add(inline_button(label, data, style))
    k.add(inline_button("🔄 Panelni yangilash", "adm:home", "success"))
    return k


def technical_keyboard():
    k = types.InlineKeyboardMarkup(row_width=2)
    rows = [
        ("🎮 Yangi o‘yin / tugma", "admtech:game", "success"),
        ("⏱ Cooldown sozlash", "admtech:cooldown", "primary"),
        ("🎞 Animatsiya vaqtini sozlash", "admtech:animation", "primary"),
        ("🔁 Kunlik limit", "admtech:limit", "primary"),
        ("🗑 O‘yinni o‘chirish", "admtech:disablegame", "danger"),
        ("📋 O‘yinlar ro‘yxati", "admtech:gamelist", "primary"),
        ("🎨 Tugma ranglarini yoqish/o‘chirish", "admtech:colors", "primary"),
        ("➕ Bandit belgisi qo‘shish", "admtech:banditadd", "success"),
        ("📋 Bandit belgilarini ko‘rish", "admtech:banditlist", "primary"),
        ("➖ Bandit belgisini o‘chirish", "admtech:banditremove", "danger"),
        ("↩️ Admin panel", "admtech:home", "success"),
    ]
    for label, data, style in rows:
        k.add(inline_button(label, data, style))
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
        "Bu yerdan yangi o‘yin tugmalari qo‘shish, mavjudlarini boshqarish va tezlikni sozlash mumkin.\n\n"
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
    bot.send_message(chat_id, welcome, reply_markup=main_keyboard())

# ---------------------------------------------------------------------------
# SUBSCRIPTION / PROMO / DAILY / PROFILE
# ---------------------------------------------------------------------------
def channels_list():
    raw = get_setting("channel_list", "")
    values = [x.strip() for x in re.split(r"[,\n\s]+", raw) if x.strip()]
    normalized = []
    for value in values:
        # get_chat_member expects @username or a numeric chat ID, not a t.me URL.
        if value.startswith("https://t.me/"):
            path = value.split("https://t.me/", 1)[1].strip("/")
            if path and not path.startswith(("+", "joinchat/")):
                value = "@" + path.split("/", 1)[0].lstrip("@")
        elif not value.startswith(("@", "-")) and not value.lstrip("-").isdigit():
            value = "@" + value
        normalized.append(value)
    return normalized


def is_subscribed(user_id):
    if is_admin(user_id):
        return True
    for channel in channels_list():
        try:
            chat_ref = channel if channel.startswith("-") else channel
            member = bot.get_chat_member(chat_ref, user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception:
            log.exception("Obuna tekshiruvi muvaffaqiyatsiz: %s", channel)
            return False
    return True


def subscription_prompt(chat_id):
    k = types.InlineKeyboardMarkup(row_width=1)
    for channel in channels_list():
        if channel.startswith("https://t.me/"):
            url = channel
        else:
            url = "https://t.me/" + channel.lstrip("@")
        k.add(types.InlineKeyboardButton("📢 Kanalga o‘tish", url=url))
    k.add(inline_button("🔄 Obunani tekshirish", "checksub", "success"))
    bot.send_message(
        chat_id,
        "🔒 Botdan foydalanish uchun admin belgilagan kanallarga obuna bo‘ling.",
        reply_markup=k,
    )


def daily_bonus(message):
    uid = message.from_user.id
    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    reward = max(0, min(int(get_setting("daily_reward", "500")), 1_000_000))
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT last_daily FROM users WHERE user_id=?", (uid,)).fetchone()
        if row and row["last_daily"] == today:
            return bot.reply_to(message, "⏳ Kunlik bonusni bugun olib bo‘lgansiz. Ertaga yana oling!")
        c.execute(
            "UPDATE users SET balance=balance+?,last_daily=? WHERE user_id=?",
            (reward, today, uid),
        )
        c.execute(
            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
            (uid, reward, "Kunlik bonus", now),
        )
    bot.reply_to(message, f"🎁 Kunlik sovg‘a: <b>+{fmt(reward)} {safe(vault_name())}</b>\n💠 Balans: {fmt(get_balance(uid))}")


def show_profile(chat_id, uid):
    u = get_user(uid)
    if not u:
        return
    with db() as c:
        rank = c.execute(
            "SELECT COUNT(*) n FROM users WHERE balance>?", (u["balance"],)
        ).fetchone()["n"] + 1
        item_count = c.execute(
            "SELECT COALESCE(SUM(quantity),0) n FROM inventory WHERE user_id=?", (uid,)
        ).fetchone()["n"]
        listing_count = c.execute(
            "SELECT COUNT(*) n FROM market_listings WHERE seller_id=? AND status='open'", (uid,)
        ).fetchone()["n"]
    text = (
        "👤 <b>FOYDALANUVCHI PROFILI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧑 Ism: <b>{safe(u['first_name'])}</b>\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"💠 Balans: <b>{fmt(u['balance'])} {safe(vault_name())}</b>\n"
        f"🏆 Reyting: <b>#{rank}</b>\n"
        f"🎮 O‘yinlar: <b>{u['games_played']}</b>\n"
        f"🏅 Yutuqlar: <b>{u['wins']}</b>\n"
        f"🎒 Inventardagi buyumlar: <b>{item_count}</b>\n"
        f"🛒 Faol e’lonlar: <b>{listing_count}</b>\n"
        "━━━━━━━━━━━━━━━━━━"
    )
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
    bot.send_message(chat_id, f"🏪 <b>HREKO DO‘KONI</b>\nValyuta: {safe(vault_name())}\nKerakli buyumni tanlang:", reply_markup=k)


def show_leaderboard(chat_id):
    with db() as c:
        rows = c.execute(
            "SELECT first_name,balance FROM users WHERE is_banned=0 ORDER BY balance DESC LIMIT 10"
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🏆 Reyting hali bo‘sh.")
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>TOP-10 VAULT REYTINGI</b>"]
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
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        promo = c.execute(
            "SELECT * FROM promos WHERE code=? AND active=1 AND uses_left>0", (code,)
        ).fetchone()
        if not promo:
            return bot.reply_to(message, "❌ Promo-kod yaroqsiz yoki ishlatish soni tugagan.")
        used = c.execute(
            "SELECT 1 FROM promo_uses WHERE code=? AND user_id=?", (code, uid)
        ).fetchone()
        if used:
            return bot.reply_to(message, "ℹ️ Bu promo-koddan avval foydalangansiz.")
        c.execute("INSERT INTO promo_uses(code,user_id) VALUES(?,?)", (code, uid))
        c.execute("UPDATE promos SET uses_left=uses_left-1 WHERE code=? AND uses_left>0", (code,))
        c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (promo["amount"], uid))
        c.execute(
            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
            (uid, promo["amount"], "Promo: " + code, now),
        )
    bot.reply_to(message, f"🎉 Promo qabul qilindi! +{fmt(promo['amount'])} {safe(vault_name())}.")

# ---------------------------------------------------------------------------
# GAME ENGINE — free arcade games, with visible result animation
# ---------------------------------------------------------------------------
def animation_seconds():
    """Admin-configurable animation duration; default is five seconds."""
    try:
        return max(1, min(15, int(get_setting("animation_seconds", "5"))))
    except (TypeError, ValueError):
        return 5


def animate_result_message(chat_id, message_id, title, final_text=""):
    """Show a short, editable countdown before revealing the outcome."""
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
            # Telegram can reject an edit if the client already changed the message.
            # Continue the game and send the final result separately below.
            pass
    return seconds


def edit_or_send_result(chat_id, message_id, text):
    try:
        return bot.edit_message_text(text, chat_id, message_id, parse_mode="HTML")
    except Exception:
        return bot.send_message(chat_id, text, parse_mode="HTML")

def take_game_turn(user_id, game_name, cooldown, daily_limit):
    """Atomically enforce cooldown and daily cap. No currency is ever charged."""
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


def record_game_result(user_id, game_name, reward):
    reward = max(0, int(reward))
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute(
            "UPDATE users SET balance=balance+?,games_played=games_played+1,wins=wins+? WHERE user_id=?",
            (reward, 1 if reward > 0 else 0, user_id),
        )
        if reward > 0:
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (user_id, reward, "O‘yin: " + game_name, now),
            )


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
    """Auto-spin three symbols in one message; no questions or inline buttons.

    The typed Vault number is a reward-calculation value, not a stake: no Vault
    is removed from the account. A bone blocks the Vault prize; three bones add
    exactly one bone item to inventory.
    """
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Format: <code>bandit 1000</code>")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Miqdor 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")

    cooldown = max(0, int(get_setting("bandit_cooldown", "5")))
    daily_cap = max(0, int(get_setting("bandit_daily_limit", "0")))
    ok, remaining, reason = take_game_turn(uid, "bandit", cooldown, daily_cap)
    if not ok:
        if reason == "cooldown":
            return bot.reply_to(message, f"⏳ Yana {remaining} soniyadan keyin o‘ynashingiz mumkin.")
        return bot.reply_to(message, "⌛ Bugungi Bandit urinishlari tugadi.")

    # Final result uses the fixed built-in symbol set. Admin-added symbols are
    # cosmetic animation decorations only and cannot change outcomes or Vault.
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

    # The same Telegram message is edited each second to create the reel animation.
    for tick in range(seconds):
        current = final_symbols if tick == seconds - 1 else [
            secrets.choice(animation_pool) for _ in range(3)
        ]
        frame = (
            "🎰 <b>HREKO CASIC · BANDIT</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"┃  {current[0]}   │   {current[1]}   │   {current[2]}  ┃\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"<i>Aylanmoqda {'●' * (tick + 1)}{'○' * (seconds - tick - 1)}</i>"
        )
        try:
            bot.edit_message_text(frame, message.chat.id, status.message_id, parse_mode="HTML")
        except Exception:
            log.exception("Bandit animation edit failed")
        time.sleep(1)

    bones = final_symbols.count("🦴")
    multiplier = 0.0
    if bones == 3:
        add_item_to_inventory(uid, "Suyak", 1)
        record_game_result(uid, "Bandit", 0)
        outcome = "🦴 <b>3 ta suyak!</b> Inventaringizga 1 ta suyak qo‘shildi."
    elif bones:
        record_game_result(uid, "Bandit", 0)
        outcome = "🦴 Suyak chiqdi — bu aylanishda Vault mukofoti yo‘q."
    else:
        sun_count = final_symbols.count("☀️")
        lute_count = final_symbols.count("🪕")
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

        reward = int(base * multiplier)
        record_game_result(uid, "Bandit", reward)
        if reward > 0:
            outcome = (
                f"🎉 <b>{multiplier:g}x</b> · +<b>{fmt(reward)} {safe(vault_name())}</b>"
            )
        else:
            outcome = "🙂 Bu safar Vault bonusi chiqmadi."

    final_text = (
        "🎰 <b>HREKO CASIC · BANDIT</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"┃  {final_symbols[0]}   │   {final_symbols[1]}   │   {final_symbols[2]}  ┃\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{outcome}\n"
        f"💠 Balans: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>"
    )
    edit_or_send_result(message.chat.id, status.message_id, final_text)

def play_number_quiz(message, base=100):
    """Automatic, button-free lucky wheel animation for the ruletka command."""
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Format: <code>ruletka 1000</code>")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Miqdor 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")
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

    prizes = [("🦴", 0.0), ("🍒", 1.0), ("🪕", 1.5), ("☀️", 2.0), ("💎", 3.0)]
    selected = secrets.choice(prizes)
    seconds = animation_seconds()
    status = bot.send_message(message.chat.id, "🎡 <b>RULETKA</b>\n\n🎡 Aylanmoqda...")
    for tick in range(seconds):
        symbol = selected[0] if tick == seconds - 1 else secrets.choice([x[0] for x in prizes])
        frame = (
            "🎡 <b>RULETKA</b>\n━━━━━━━━━━━━━━━━━━\n"
            f"        {symbol}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"<i>Aylanmoqda {'●' * (tick + 1)}{'○' * (seconds - tick - 1)}</i>"
        )
        try:
            bot.edit_message_text(frame, message.chat.id, status.message_id, parse_mode="HTML")
        except Exception:
            log.exception("Wheel animation edit failed")
        time.sleep(1)

    multiplier = selected[1]
    reward = int(base * multiplier)
    record_game_result(uid, "Ruletka", reward)
    outcome = (
        f"🎉 <b>{multiplier:g}x</b> · +<b>{fmt(reward)} {safe(vault_name())}</b>"
        if reward else "🦴 Bu safar bonus chiqmadi."
    )
    edit_or_send_result(
        message.chat.id,
        status.message_id,
        f"🎡 <b>RULETKA NATIJASI</b>\n{selected[0]}\n{outcome}\n"
        f"💠 Balans: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>",
    )

def resolve_challenge(call, challenge_id, answer):
    """Lock the challenge first, animate for five seconds, then credit once."""
    uid = call.from_user.id
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT * FROM game_challenges WHERE challenge_id=?", (challenge_id,)
        ).fetchone()
        if not row:
            return bot.answer_callback_query(call.id, "Topshiriq topilmadi.", show_alert=True)
        if int(row["user_id"]) != uid:
            return bot.answer_callback_query(call.id, "Bu topshiriq boshqa foydalanuvchi uchun.", show_alert=True)
        if int(row["chat_id"]) != int(call.message.chat.id):
            return bot.answer_callback_query(call.id, "Topshiriq boshqa chatda yaratilgan.", show_alert=True)
        if int(row["used"]) or int(row["expires_at"]) < now:
            return bot.answer_callback_query(call.id, "Topshiriq muddati tugagan yoki ishlatilgan.", show_alert=True)
        correct = str(answer) == str(row["answer"])
        reward = int(row["reward"]) if correct else 0
        # 1 = processing. Prevents duplicate callback clicks while animation runs.
        c.execute(
            "UPDATE game_challenges SET used=1 WHERE challenge_id=? AND used=0",
            (challenge_id,),
        )

    bot.answer_callback_query(call.id, "Natija animatsiyasi boshlandi!")
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    animate_result_message(
        call.message.chat.id,
        call.message.message_id,
        "🎰 <b>HREKO CASIC · O‘YIN NATIJASI</b>",
    )

    # Credit only after the animation; the state transition makes this idempotent.
    final_status = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        locked = c.execute(
            "SELECT used FROM game_challenges WHERE challenge_id=?", (challenge_id,)
        ).fetchone()
        if not locked or int(locked["used"]) != 1:
            return
        c.execute("UPDATE game_challenges SET used=2 WHERE challenge_id=? AND used=1", (challenge_id,))
        if correct:
            c.execute(
                "UPDATE users SET balance=balance+?,games_played=games_played+1,wins=wins+? WHERE user_id=?",
                (reward, 1 if reward > 0 else 0, uid),
            )
            if reward > 0:
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (uid, reward, "Belgilar / raqam sinovi", datetime.now().isoformat(timespec="seconds")),
                )
            if row["item_name"]:
                item = c.execute("SELECT item_id FROM items WHERE name=?", (row["item_name"],)).fetchone()
                if item:
                    c.execute(
                        "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) "
                        "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1",
                        (uid, item["item_id"]),
                    )

    if correct and row["item_name"]:
        result = f"🎉 To‘g‘ri! Inventaringizga 1 ta <b>{safe(row['item_name'])}</b> qo‘shildi."
    elif correct:
        result = f"🎉 To‘g‘ri! <b>+{fmt(reward)} {safe(vault_name())}</b> oldingiz."
    else:
        result = "🙂 Javob noto‘g‘ri. Balansingiz o‘zgarmadi — keyingi urinishda yana sinab ko‘ring."
    final_text = (
        f"🎰 <b>O‘YIN NATIJASI</b>\n{safe(row['prompt'])}\n\n{result}\n"
        f"💠 Balans: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>"
    )
    edit_or_send_result(call.message.chat.id, call.message.message_id, final_text)


def play_dice_game(message, game_name, base=100):
    uid = message.from_user.id
    try:
        base = int(base)
    except (TypeError, ValueError):
        return bot.reply_to(message, "Vault qiymati butun son bo‘lsin.")
    if base < 1 or base > MAX_BANDIT_BASE:
        return bot.reply_to(message, f"Qiymat 1 dan {fmt(MAX_BANDIT_BASE)} gacha bo‘lsin.")

    config = {
        "football": {"title": "⚽ FUTBOL", "emoji": "⚽", "threshold": 3, "reward": 120},
        "basket": {"title": "🏀 BASKETBOL", "emoji": "🏀", "threshold": 4, "reward": 120},
        "dart": {"title": "🎯 DART", "emoji": "🎯", "threshold": 4, "reward": 100},
        "bowling": {"title": "🎳 BOULING", "emoji": "🎳", "threshold": 4, "reward": 110},
    }
    if game_name == "wheel":
        return play_number_quiz(message, base)

    cfg = config[game_name]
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
        reward = int(base * multiplier) if won else 0
        status = bot.send_message(
            message.chat.id,
            f"{cfg['title']} · <b>{fmt(base)} {safe(vault_name())} HISOBLASH QIYMATI</b>\n"
            "Telegram animatsiyasi bajarildi. Natija ochilmoqda...",
        )
        animate_result_message(message.chat.id, status.message_id, cfg["title"])
        record_game_result(uid, cfg["title"], reward)
        outcome = f"🎉 <b>+{fmt(reward)} {safe(vault_name())}</b>" if won else "🙂 Bu safar bonus chiqmadi. Balansingiz kamaymadi."
        result_text = (
            f"{cfg['title']}\nNatija: <b>{value}</b>\n"
            f"Hisoblash qiymati: {fmt(base)} {safe(vault_name())}\n{outcome}\n"
            f"💠 Balans: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>"
        )
        edit_or_send_result(message.chat.id, status.message_id, result_text)
    except Exception:
        log.exception("Telegram dice game failed: %s", game_name)
        bot.send_message(message.chat.id, "O‘yin animatsiyasini yuborib bo‘lmadi. Birozdan keyin urinib ko‘ring.")


def play_custom_game(message, slug):
    uid = message.from_user.id
    with db() as c:
        game = c.execute(
            "SELECT * FROM custom_games WHERE slug=? AND active=1", (slug,)
        ).fetchone()
    if not game:
        return bot.reply_to(message, "Bu o‘yin topilmadi yoki admin uni o‘chirgan.")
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
    reward = int(game["reward"])
    record_game_result(uid, game["title"], reward)
    result_text = (
        f"{game['emoji']} <b>{safe(game['title'])}</b>\n{safe(game['description'])}\n"
        f"✅ Mukofot: <b>+{fmt(reward)} {safe(vault_name())}</b>\n"
        f"💠 Balans: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>"
    )
    edit_or_send_result(message.chat.id, status.message_id, result_text)

# ---------------------------------------------------------------------------
# FREE LOOT BOX — not purchasable with Stars or Vault
# ---------------------------------------------------------------------------
def open_free_loot(message):
    uid = message.from_user.id
    if get_setting("loot_enabled", "1") != "1":
        return bot.reply_to(message, "🎁 Kunlik sovg‘a admin tomonidan vaqtincha yopilgan.")
    today = date.today().isoformat()
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        already = c.execute(
            "SELECT 1 FROM loot_opens WHERE user_id=? AND day=?", (uid, today)
        ).fetchone()
        if already:
            return bot.reply_to(message, "🎁 Bugungi bepul qutingizni ochib bo‘lgansiz. Ertaga yana ochasiz!")
        c.execute(
            "INSERT INTO loot_opens(user_id,day,opened_at) VALUES(?,?,?)", (uid, today, now)
        )
    # A fixed daily rotation: a free gift, never a paid/random prize draw.
    outcomes = [
        ("points", 150), ("points", 250), ("points", 500),
        ("item", "Suyak"), ("item", "Kristall"),
        ("item", "Omad tumori"), ("points", 1000),
    ]
    pick = outcomes[(date.today().toordinal() + uid) % len(outcomes)]
    if pick[0] == "points":
        amount = int(pick[1])
        change_balance(uid, amount, "Kunlik bepul sovg‘a qutisi")
        result = f"💠 Sizga <b>+{fmt(amount)} {safe(vault_name())}</b> tushdi!"
    else:
        item_name = str(pick[1])
        if not add_item_to_inventory(uid, item_name, 1):
            amount = 200
            change_balance(uid, amount, "Bepul sovg‘a qutisi — buyum topilmadi")
            result = f"💠 Buyum mavjud emas ekan. O‘rniga +{amount} Vault berildi."
        else:
            with db() as c:
                item = c.execute("SELECT emoji FROM items WHERE name=?", (item_name,)).fetchone()
            result = f"🎒 Inventaringizga {item['emoji'] if item else '🎁'} <b>{safe(item_name)}</b> qo‘shildi!"
    bot.send_message(message.chat.id, f"🎁 <b>BEPUL KUNLIK SOVG‘A QUTISI</b>\n{result}\n💠 Balans: {fmt(get_balance(uid))}")

# ---------------------------------------------------------------------------
# MARKETPLACE — player-to-player virtual item exchange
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
            f"Sotuvchi: {safe(row['first_name'])} · Narx: <b>{fmt(row['price'])} {safe(vault_name())}</b>"
        )
        k.add(inline_button(f"🛍 #{row['listing_id']} · {fmt(row['price'])}", f"marketbuy:{row['listing_id']}", "success"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k)


def create_listing(message, item_id, quantity, price):
    uid = message.from_user.id
    item_id, quantity, price = int(item_id), int(quantity), int(price)
    if quantity < 1 or price < 1 or quantity > 10000 or price > 10_000_000:
        return bot.reply_to(message, "❌ Miqdor 1–10 000, narx 1–10 000 000 oralig‘ida bo‘lsin.")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        inv = c.execute(
            "SELECT quantity FROM inventory WHERE user_id=? AND item_id=?", (uid, item_id)
        ).fetchone()
        item = c.execute("SELECT name FROM items WHERE item_id=? AND active=1", (item_id,)).fetchone()
        if not item or not inv or inv["quantity"] < quantity:
            return bot.reply_to(message, "❌ Inventarda bu buyumdan yetarli miqdor yo‘q. /inventar")
        c.execute(
            "UPDATE inventory SET quantity=quantity-? WHERE user_id=? AND item_id=?",
            (quantity, uid, item_id),
        )
        c.execute(
            "INSERT INTO market_listings(seller_id,item_id,quantity,price,status,created_at) VALUES(?,?,?,?, 'open',?)",
            (uid, item_id, quantity, price, datetime.now().isoformat(timespec="seconds")),
        )
        listing_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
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
                raise ValueError("Vault yetarli emas.")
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
            bot.send_message(row["seller_id"], f"🛒 E’loningiz sotildi! +{fmt(row['price'])} {safe(vault_name())} hisobingizga qo‘shildi.")
        except Exception:
            pass
    except ValueError as exc:
        if from_callback:
            bot.answer_callback_query(message_or_call.id, str(exc), show_alert=True)
        else:
            bot.reply_to(message_or_call, "❌ " + safe(exc))

# ---------------------------------------------------------------------------
# TELEGRAM STARS — fixed support rewards only, no paid random boxes
# ---------------------------------------------------------------------------
def show_star_packages(chat_id):
    k = types.InlineKeyboardMarkup(row_width=2)
    for stars, points in STAR_PACKAGES.items():
        k.add(inline_button(f"⭐ {stars} Stars · +{fmt(points)} Vault", f"pay:{stars}:{points}", "success"))
    bot.send_message(
        chat_id,
        "⭐ <b>LOYIHANI QO‘LLAB-QUVVATLASH</b>\n"
        "Har bir paketning bonusi oldindan aniq ko‘rsatilgan. To‘lov tasdiqlangach aynan shu miqdor beriladi.\n"
        "🎁 Tasodifiy pullik loot-box yo‘q.",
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
            description=f"Aniq bonus: {fmt(points)} Vault",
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
        now = datetime.now().isoformat(timespec="seconds")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            exists = c.execute(
                "SELECT 1 FROM payments WHERE payload=?", (payment.telegram_payment_charge_id,)
            ).fetchone()
            if exists:
                return bot.send_message(message.chat.id, "✅ Bu to‘lov avval hisobga olingan.")
            c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (points, uid))
            c.execute(
                "INSERT INTO payments(user_id,stars,points,payload,created_at) VALUES(?,?,?,?,?)",
                (uid, stars, points, payment.telegram_payment_charge_id, now),
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (uid, points, "Telegram Stars — aniq bonus", now),
            )
        bot.send_message(
            message.chat.id,
            f"✅ To‘lov tasdiqlandi! +<b>{fmt(points)} Vault</b> balansingizga qo‘shildi.",
            reply_markup=main_keyboard(),
        )
        for admin_id in ADMIN_IDS:
            try:
                bot.send_message(admin_id, f"⭐ Yangi Stars to‘lovi\nID: <code>{uid}</code>\nStars: {stars}\nBonus: {fmt(points)} Vault")
            except Exception:
                pass
    except Exception:
        log.exception("Stars payment processing failed")
        bot.send_message(message.chat.id, "To‘lov tekshiruvida muammo bo‘ldi. To‘lov ID sini admin bilan ulashing.")

# ---------------------------------------------------------------------------
# ADMIN PANEL — private and allow-listed only
# ---------------------------------------------------------------------------
def send_admin_panel(chat_id):
    if get_setting("maintenance", "0") == "1":
        maintenance_label = "🛠 Texnik rejim: YOQILGAN"
    else:
        maintenance_label = "🟢 Texnik rejim: O‘CHIQ"
    bot.send_message(
        chat_id,
        "⚙️ <b>HREKO CASIC · BOSHQARUV MARKAZI</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🛡 Faqat ruxsat berilgan adminlar uchun.\n"
        "Kerakli bo‘limni tanlang:\n"
        f"\n{maintenance_label}",
        reply_markup=admin_keyboard(),
    )


def admin_prompt(message, action):
    prompts = {
        "add": "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>",
        "take": "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>",
        "promo": "Format: <code>KOD VAULT FOYDALANISH_SONI</code>",
        "channels": "Kanal username yoki havolalarini vergul bilan yuboring. O‘chirish uchun <code>off</code>. Bot kanal a’zolarini tekshira olishi uchun kanalga admin qilib qo‘ying.",
        "bonus": "Yangi kunlik bonus miqdorini yuboring. Masalan: <code>500</code>",
        "cooldown": "Format: <code>UMUMIY_COOLDOWN BANDIT_COOLDOWN</code>. Masalan: <code>5 5</code> (soniya).",
        "animation": "Natija animatsiyasi necha soniya bo‘lsin? 1–15 oralig‘ida yuboring. Masalan: <code>5</code>",
        "limit": "Kunlik o‘yin limitini yuboring. <code>0</code> — cheksiz, masalan <code>0</code> yoki <code>20</code>.",
        "disablegame": "O‘chiriladigan o‘yinning slug nomini yuboring. Uni /games ro‘yxatidan ko‘rishingiz mumkin.",
        "banditsymboladd": (
            "Yangi dekorativ belgi qo‘shish formati:\n"
            "<code>EMOJI|NOMI|IZOH</code>\n"
            "Masalan: <code>🔥|Olov|Animatsiyada ko‘rinadigan olov belgisi</code>\n"
            "Belgi aylanish animatsiyasida chiqadi; mavjud natija/mukofot qoidalarini o‘zgartirmaydi."
        ),
        "banditsymbolremove": "O‘chiriladigan qo‘shimcha Bandit belgisi ID raqamini yuboring. ID ni belgilar ro‘yxatidan ko‘rasiz.",
        "item": "Format: <code>EMOJI|NOMI|NARX|TAVSIF</code>",
        "game": "Format: <code>slug|Nomi|Emoji|Bonus|Cooldown|KunlikLimit|Rang|Tavsif</code>\nRang: <code>primary</code> (ko‘k), <code>success</code> (yashil), <code>danger</code> (qizil).",
        "broadcast": "Barcha bot foydalanuvchilariga yuboriladigan xabarni yozing:",
        "ban": "Bloklanadigan foydalanuvchining Telegram ID raqamini yuboring:",
        "unban": "Blokdan chiqariladigan foydalanuvchining Telegram ID raqamini yuboring:",
        "welcome": "Yangi salomlashuv matnini yuboring. <code>{name}</code> foydalanuvchi ismi bilan almashtiriladi.",
        "startbonus": "Yangi foydalanuvchining boshlang‘ich sovg‘asini Vault miqdorida yuboring:",
        "currency": "Valyuta nomini yuboring. Masalan: <code>Vault</code>",
        "grantitem": "Format: <code>USER_ID ITEM_ID MIQDOR</code>",
        "lookup": "Tekshiriladigan foydalanuvchining Telegram ID sini yuboring:",
        "cancelmarket": "Qaytariladigan bozor e’lon ID sini yuboring:",
    }
    sent = bot.send_message(message.chat.id, prompts.get(action, "Qiymatni yuboring:"), reply_markup=types.ForceReply(selective=True))
    bot.register_next_step_handler(sent, admin_input, action)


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
            change_balance(user_id, amount if action == "add" else -amount, "Admin qo‘shdi" if action == "add" else "Admin ayirdi")
            result = "✅ Balans yangilandi."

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
            result = f"✅ Promo yaratildi: <code>{safe(code)}</code> · {fmt(amount)} Vault · {uses} marta."

        elif action == "channels":
            if raw.lower() == "off":
                set_setting("channel_list", "")
                result = "✅ Majburiy obuna o‘chirildi."
            else:
                channel_values = [x.strip() for x in raw.split(",") if x.strip()]
                set_setting("channel_list", ",".join(channel_values))
                result = "✅ Majburiy obuna kanallari saqlandi. Bot har bir kanalga a’zo bo‘lishni tekshiradi."

        elif action == "bonus":
            value = int(raw)
            if not 0 <= value <= 1_000_000:
                raise ValueError("Bonus 0–1 000 000 oralig‘ida bo‘lsin.")
            set_setting("daily_reward", value)
            result = f"✅ Kunlik bonus: {fmt(value)} Vault."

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
            result = f"✅ <code>{safe(slug)}</code> o‘yini o‘chirildi. Uni keyin yana qo‘shib/faollashtirib bo‘ladi."

        elif action == "banditsymboladd":
            parts = [part.strip() for part in raw.split("|", 2)]
            if len(parts) != 3:
                raise ValueError("Format: EMOJI|NOMI|IZOH")
            emoji, title, description = parts
            if not emoji or len(emoji) > 16:
                raise ValueError("Emoji/belgi 1–16 belgidan iborat bo‘lsin.")
            if not title or len(title) > 40:
                raise ValueError("Belgi nomi 1–40 belgidan iborat bo‘lsin.")
            if len(description) > 120:
                raise ValueError("Izoh 120 belgidan oshmasin.")
            if any(ch in emoji + title + description for ch in "\n\r"):
                raise ValueError("Yangi qator ishlatmang.")
            with db() as c:
                cur = c.execute(
                    "INSERT INTO bandit_symbols(emoji,title,description,active,created_by,created_at) "
                    "VALUES(?,?,?,1,?,?)",
                    (emoji, title, description, message.from_user.id, datetime.now().isoformat(timespec="seconds")),
                )
                symbol_id = cur.lastrowid
            result = (
                f"✅ Bandit animatsiyasi uchun <b>{safe(emoji)} {safe(title)}</b> "
                f"belgisi qo‘shildi. ID: <code>{symbol_id}</code>. "
                "Bu qo‘shimcha belgi dekorativ: yakuniy natija va Vault hisobiga ta’sir qilmaydi."
            )

        elif action == "banditsymbolremove":
            symbol_id = int(raw)
            with db() as c:
                cur = c.execute(
                    "DELETE FROM bandit_symbols WHERE symbol_id=? AND active=1",
                    (symbol_id,),
                )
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
                raise ValueError("Mukofot 0–100 000, cooldown 0–86400, limit 0–100 000. Limit 0 bo‘lsa cheksiz.")
            if style not in BUTTON_STYLES:
                raise ValueError("Rang primary, success yoki danger bo‘lsin.")
            with db() as c:
                c.execute(
                    "INSERT INTO custom_games(slug,title,emoji,reward,cooldown,daily_limit,style,description,active) "
                    "VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(slug) DO UPDATE SET title=excluded.title,emoji=excluded.emoji,reward=excluded.reward,"
                    "cooldown=excluded.cooldown,daily_limit=excluded.daily_limit,style=excluded.style,description=excluded.description,active=1",
                    (slug, title, emoji or "🎮", reward, cooldown, limit, style, description),
                )
            result = f"✅ <b>{safe(title)}</b> yangi o‘yini qo‘shildi. Tugma /games bo‘limida chiqadi."

        elif action == "broadcast":
            if not raw:
                raise ValueError("Xabar bo‘sh bo‘lmasin.")
            with db() as c:
                ids = [r["user_id"] for r in c.execute("SELECT user_id FROM users WHERE is_banned=0").fetchall()]
            sent_count, failed_count = 0, 0
            for user_id in ids:
                try:
                    bot.send_message(user_id, raw)
                    sent_count += 1
                    time.sleep(0.035)
                except Exception:
                    failed_count += 1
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
            result = f"✅ Yangi foydalanuvchilar uchun sovg‘a: {fmt(value)} Vault. Bu faqat keyin ro‘yxatdan o‘tadiganlarga beriladi."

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
                f"Balans: <b>{fmt(target['balance'])} {safe(vault_name())}</b>\n"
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
    """Show admin-managed, decorative symbols used only during Bandit animation."""
    with db() as c:
        rows = c.execute(
            "SELECT symbol_id,emoji,title,description FROM bandit_symbols "
            "WHERE active=1 ORDER BY symbol_id"
        ).fetchall()
    if not rows:
        text = (
            "📋 <b>QO‘SHIMCHA BANDIT BELGILARI</b>\n\n"
            "Hozircha qo‘shimcha belgi yo‘q. Texnik bo‘limdan yangi belgi qo‘shishingiz mumkin."
        )
    else:
        lines = ["📋 <b>QO‘SHIMCHA BANDIT BELGILARI</b>"]
        for row in rows:
            desc = f" — {safe(row['description'])}" if row["description"] else ""
            lines.append(
                f"<code>{row['symbol_id']}</code> · {safe(row['emoji'])} "
                f"<b>{safe(row['title'])}</b>{desc}"
            )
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
            return bot.send_message(chat_id, f"📊 <b>BOT STATISTIKASI</b>\n👥 Foydalanuvchilar: {users}\n🚫 Bloklangan: {banned}\n💠 Muomaladagi Vault: {fmt(total)}\n⭐ Qabul qilingan Stars: {stars}")
        if action == "payments":
            rows = c.execute("SELECT user_id,stars,points,created_at FROM payments ORDER BY id DESC LIMIT 15").fetchall()
            lines = [f"{r['user_id']} — ⭐{r['stars']} → {fmt(r['points'])} Vault · {r['created_at'][:16]}" for r in rows]
            return bot.send_message(chat_id, "💳 <b>OXIRGI STAR TO‘LOVLARI</b>\n" + ("\n".join(lines) if lines else "Hozircha to‘lov yo‘q."))
        if action == "logs":
            rows = c.execute("SELECT user_id,amount,reason,created_at FROM transactions ORDER BY id DESC LIMIT 20").fetchall()
            lines = [f"<code>{r['user_id']}</code> · {r['amount']:+} · {safe(r['reason'])} · {r['created_at'][:16]}" for r in rows]
            return bot.send_message(chat_id, "📜 <b>OXIRGI TRANZAKSIYALAR</b>\n" + ("\n".join(lines) if lines else "Tranzaksiya yo‘q."))
        if action == "users":
            rows = c.execute("SELECT user_id,first_name,balance,joined_at FROM users ORDER BY joined_at DESC LIMIT 20").fetchall()
            lines = [f"<code>{r['user_id']}</code> · {safe(r['first_name'])} · {fmt(r['balance'])} Vault" for r in rows]
            return bot.send_message(chat_id, "👥 <b>SO‘NGGI FOYDALANUVCHILAR</b>\n" + ("\n".join(lines) if lines else "Foydalanuvchi yo‘q."))
        if action == "market":
            open_count = c.execute("SELECT COUNT(*) n FROM market_listings WHERE status='open'").fetchone()["n"]
            sold_count = c.execute("SELECT COUNT(*) n FROM market_listings WHERE status='sold'").fetchone()["n"]
            return bot.send_message(chat_id, f"🛒 <b>BOZOR NAZORATI</b>\nFaol e’lonlar: {open_count}\nSotilgan e’lonlar: {sold_count}")
        if action == "items":
            rows = c.execute("SELECT item_id,emoji,name,price,active FROM items ORDER BY item_id").fetchall()
            lines = [f"<code>{r['item_id']}</code> {r['emoji']} {safe(r['name'])} — {fmt(r['price'])} Vault {'✅' if r['active'] else '⛔'}" for r in rows]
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
        "/balance — Vault balansingiz\n"
        "/games — o‘yinlar ro‘yxati\n"
        "/daily — kunlik sovg‘a\n"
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
        "<b>O‘YINLAR</b>\n"
        "<code>bandit 1000</code> — uchta belgi avtomatik aylanadi va natija o‘sha xabarda chiqadi.\n"
        "<code>futbol 100</code> — futbol animatsiyasi; sonni o‘zgartirish mumkin.\n"
        "<code>basketbol 100</code> — basketbol animatsiyasi.\n"
        "<code>dart 100</code> — dart animatsiyasi.\n"
        "<code>bouling 100</code> — bouling animatsiyasi.\n"
        "<code>ruletka 1000</code> — avtomatik omad g‘ildiragi.\n"
        "Natija 5 soniyalik animatsiyadan keyin chiqadi. Kiritilgan Vault miqdori mukofotni hisoblash uchun ishlatiladi; balansdan Vault yechilmaydi.\n"
        "Cooldown odatda 5 soniya; kunlik limit 0 bo‘lsa cheksiz urinish mumkin.\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>BELGILAR SINOVI QOIDALARI</b>\n"
        "☀️ Quyosh — 2x bonus.\n"
        "🪕 Dutor — +0.5x qo‘shimcha bonus.\n"
        "☀️ + 🪕 — jami 2.5x.\n"
        "🦴 Bitta yoki ikkita suyak — Vault bonusi yo‘q; balans o‘zgarmaydi.\n"
        "🦴🦴🦴 Uchta suyak — inventarga avtomatik 1 ta suyak qo‘shiladi.\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>BOZOR VA INVENTAR</b>\n"
        "/inventory orqali buyum ID sini ko‘ring. Keyin /sell ID MIQDOR NARX yuboring.\n"
        "/market e’lonlarni ko‘rsatadi; /buy E’LON_ID orqali xarid qilinadi. Savdo faqat virtual Vault bilan.\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>STARS</b>\n"
        "Stars paketlarida bonus miqdori oldindan aniq ko‘rsatiladi. Pullik tasodifiy quti mavjud emas.\n"
        "Vault — virtual ball; pulga almashtirilmaydi.\n"
        "Adminlar yangi o‘yin, cooldown, animatsiya, limit, tugma ranglari va Bandit animatsiyasi uchun dekorativ belgilarni /admin → Texnik bo‘limdan sozlaydi.\n"
        "Guruhda o‘ynash uchun botning Privacy Mode sozlamasini BotFather orqali o‘chirish kerak."
    )


def maybe_group_command(message):
    """Parse plain-text game names and /commands; forwarding is not required."""
    raw = (message.text or "").strip()
    if not raw:
        return False
    text = raw
    if text.startswith("/"):
        # Support /bandit@BotName 100 and remove bot mention.
        first, *rest = text.split(maxsplit=1)
        command = first.split("@", 1)[0].lower()
        arg_text = rest[0].strip() if rest else ""
        if command == "/bandit":
            base = 100
            if arg_text:
                try:
                    base = int(arg_text.split()[0])
                except ValueError:
                    return bot.reply_to(message, "Format: /bandit 100")
            play_bandit(message, base)
            return True
        game_commands = {
            "/futbol": "football", "/football": "football",
            "/basketbol": "basket", "/basket": "basket",
            "/dart": "dart", "/bouling": "bowling", "/bowling": "bowling",
            "/ruletka": "wheel",
        }
        if command in game_commands:
            try:
                amount = int(arg_text.split()[0]) if arg_text else 100
            except ValueError:
                return bot.reply_to(message, "Vault qiymatini butun son bilan yozing. Masalan: /futbol 100")
            play_dice_game(message, game_commands[command], amount)
            return True
        command_map = {
            "/profile": "profile", "/balance": "balance", "/games": "games",
            "/daily": "daily", "/loot": "loot", "/inventory": "inventory",
            "/shop": "shop", "/market": "market", "/top": "top",
            "/help": "help", "/id": "id", "/promo": "promo",
        }
        if command == "/sell":
            parts = arg_text.split()
            if len(parts) != 3:
                return bot.reply_to(message, "Format: <code>/sell ITEM_ID MIQDOR NARX</code>")
            try:
                create_listing(message, *map(int, parts))
            except ValueError as exc:
                bot.reply_to(message, "❌ " + safe(exc))
            return True
        if command == "/buy":
            try:
                buy_listing(message, int(arg_text), False)
            except ValueError:
                bot.reply_to(message, "Format: <code>/buy E’LON_ID</code>")
            return True
        if command == "/start" or command == "/menu":
            send_home(message.chat.id, message.from_user.first_name or "do‘stim")
            return True
        if command in command_map:
            route_simple_command(message, command_map[command])
            return True
        return False

    lower = text.casefold().strip()
    # Direct game phrase support: bandit 100, bandit, and localized game names.
    bandit_match = re.fullmatch(r"(?:🎰\s*)?bandit(?:\s+([+-]?\d+))?", lower, flags=re.IGNORECASE)
    if bandit_match:
        base = int(bandit_match.group(1) or 100)
        play_bandit(message, base)
        return True
    # Accept an optional positive Vault display value with every built-in game:
    # "futbol 100", "basketbol 2500", "bandit 100". It is not deducted.
    for alias, game_id in sorted(GAME_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        match = re.fullmatch(re.escape(alias.casefold()) + r"(?:\s+([+-]?\d+))?", lower)
        if match:
            amount = int(match.group(1) or 100)
            if game_id == "bandit":
                play_bandit(message, amount)
            elif game_id in ("football", "basket", "dart", "bowling", "wheel"):
                play_dice_game(message, game_id, amount)
            return True

    # Custom game names / slugs may be typed directly, too.
    with db() as c:
        custom = c.execute(
            "SELECT slug,title FROM custom_games WHERE active=1"
        ).fetchall()
    for row in custom:
        if lower in (row["slug"].casefold(), row["title"].casefold()):
            play_custom_game(message, row["slug"])
            return True
    return False


def route_simple_command(message, action):
    uid = message.from_user.id
    if action == "profile":
        return show_profile(message.chat.id, uid)
    if action == "balance":
        return bot.reply_to(message, f"💠 Balansingiz: <b>{fmt(get_balance(uid))} {safe(vault_name())}</b>")
    if action == "games":
        return bot.send_message(message.chat.id, games_menu_text())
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
        "1. Vault — faqat bot ichidagi virtual ball. Uni naqd pulga yoki boshqa pul birligiga almashtirib bo‘lmaydi.\n"
        "2. Mini-o‘yinlarda tikish yo‘q; o‘yin boshlash uchun balansdan Vault yechilmaydi.\n"
        "3. Stars paketida beriladigan aniq Vault miqdori to‘lovdan oldin ko‘rsatiladi.\n"
        "4. Stars evaziga tasodifiy sovrinli quti sotilmaydi.\n"
        "5. Bozor savdosi faqat bot ichidagi virtual buyumlar va Vault bilan amalga oshadi.\n"
        "6. Muammo yoki to‘lov bo‘yicha savol uchun /paysupport yuboring."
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


@bot.message_handler(content_types=["text"], func=lambda m: True)
def text_router(message):
    if not message.from_user or message.from_user.is_bot:
        return
    ensure_user(message.from_user)
    uid = message.from_user.id

    # Private admin menu remains invisible to ordinary users.
    if is_admin(uid) and message.chat.type == "private" and message.text.strip() == "⚙️ Admin panel":
        return send_admin_panel(message.chat.id)

    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.send_message(message.chat.id, reason)
    if not is_subscribed(uid):
        return subscription_prompt(message.chat.id)

    # Existing menu labels route through the same engine as direct messages.
    menu_map = {
        "👤 profil": "profile", "profil": "profile",
        "💠 balans": "balance", "balans": "balance",
        "🎮 o‘yinlar": "games", "🎮 o'yinlar": "games", "o‘yinlar": "games",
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
    lower = message.text.strip().casefold()
    if lower in menu_map:
        action = menu_map[lower]
        if action == "stars":
            return show_star_packages(message.chat.id)
        return route_simple_command(message, action)

    if maybe_group_command(message):
        return

    # A quiet response in private chats; do not spam groups with every sentence.
    if message.chat.type == "private":
        bot.send_message(message.chat.id, "Menyudan foydalaning yoki o‘yin nomini yuboring. /help", reply_markup=main_keyboard())


def callback_actor_message(call):
    """Adapt a callback message so a game sees the clicking user, not the bot sender."""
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
            if is_subscribed(uid):
                bot.answer_callback_query(call.id, "Obuna tasdiqlandi!")
                return bot.send_message(call.message.chat.id, "✅ Xush kelibsiz!", reply_markup=main_keyboard())
            return bot.answer_callback_query(call.id, "Hali barcha kanallarga obuna bo‘lmagansiz.", show_alert=True)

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
            return admin_prompt(call.message, action)

        if data.startswith("game:"):
            game_id = data.split(":", 1)[1]
            if not is_subscribed(uid):
                return bot.answer_callback_query(call.id, "Avval kanalga obuna bo‘ling.", show_alert=True)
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

        if data.startswith("challenge:"):
            _, challenge_text, answer = data.split(":", 2)
            return resolve_challenge(call, int(challenge_text), answer)

        if data.startswith("shopbuy:"):
            item_id = int(data.split(":", 1)[1])
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                item = c.execute("SELECT * FROM items WHERE item_id=? AND active=1", (item_id,)).fetchone()
                if not item:
                    return bot.answer_callback_query(call.id, "Buyum topilmadi.", show_alert=True)
                cur = c.execute(
                    "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                    (item["price"], uid, item["price"]),
                )
                if not cur.rowcount:
                    return bot.answer_callback_query(call.id, "Vault yetarli emas.", show_alert=True)
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1",
                    (uid, item_id),
                )
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (uid, -item["price"], "Do‘kon: " + item["name"], datetime.now().isoformat(timespec="seconds")),
                )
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
            types.BotCommand("bandit", "Bandit 100"),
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
            types.BotCommand("sell", "Buyumni sotuvga qo‘yish"),
            types.BotCommand("buy", "Bozordan xarid"),
            types.BotCommand("top", "Reyting"),
            types.BotCommand("id", "Telegram ID"),
            types.BotCommand("terms", "Bot qoidalari"),
            types.BotCommand("paysupport", "To‘lov bo‘yicha yordam"),
        ])
    except Exception:
        log.exception("Bot command menu could not be set")
    log.info("Hreko Casic started. DB=%s | admins=%s", DB_PATH, len(ADMIN_IDS))
    bot.infinity_polling(skip_pending=False, timeout=30, long_polling_timeout=30)
