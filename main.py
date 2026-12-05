#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
HREKO CASIC — Uzbek Telegram arcade bot connected directly to saver.db.
"""

import os
import re
import math
import html
import time
import secrets
import random
import logging
import sqlite3
import threading
from functools import wraps
from datetime import datetime, date
from contextlib import contextmanager
from types import SimpleNamespace

from io import BytesIO

from dotenv import load_dotenv
import telebot
from telebot import types, apihelper

try:  # profil rasmi uchun (pip install Pillow); bo'lmasa profil oddiy matn bo'lib chiqadi
    from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageFilter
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
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSET_DIR = os.path.join(BASE_DIR, "assets")
DB_PATH = os.path.join(BASE_DIR, "saver.db")


def asset_path(*parts):
    """Return a safe path inside the bundled assets directory."""
    path = os.path.abspath(os.path.join(ASSET_DIR, *parts))
    if os.path.commonpath((os.path.abspath(ASSET_DIR), path)) != os.path.abspath(ASSET_DIR):
        raise ValueError("Asset path assets papkasidan tashqariga chiqmasligi kerak.")
    return path


ITEM_ASSET_BY_NAME = {
    "suyak": "bone",
    "qo‘lqop (perchatka)": "glove", "qolqop (perchatka)": "glove", "perchatka": "glove",
    "kovboy shlyapasi": "cowboy_hat", "shlyapa": "cowboy_hat", "kovboy hat": "cowboy_hat",
    "omad tumori": "lucky_amulet", "tumor": "lucky_amulet", "amulet": "lucky_amulet",
    "kristall": "crystal", "olmos": "crystal", "diamond": "crystal",
    "maxsus chipta": "ticket", "chipta": "ticket", "ticket": "ticket",
    "oltin toj": "gold_crown", "toj": "gold_crown", "crown": "gold_crown",
    "yorqin qanot": "wings", "qanot": "wings", "wings": "wings",
}

def _normal_item_name(value):
    return " ".join(str(value or "").casefold().replace("’", "'").replace("ʻ", "'").split())

def item_asset_slug(item_name):
    """Return a strict item-specific slug. Unknown names never inherit another item's art."""
    key = _normal_item_name(item_name)
    return ITEM_ASSET_BY_NAME.get(key)

def item_asset_path(item_name, item_id=None):
    """Only return an exact product image (custom ID image or exact named default asset)."""
    if item_id is not None:
        for ext in ("jpg", "jpeg", "png", "webp"):
            custom = asset_path("items", f"custom_{int(item_id)}.{ext}")
            if os.path.isfile(custom):
                return custom
    slug = item_asset_slug(item_name)
    if not slug:
        return None
    for ext in ("jpg", "jpeg", "png", "webp"):
        path = asset_path("items", f"{slug}.{ext}")
        if os.path.isfile(path):
            return path
    return None

def item_animation_path(item_name, item_id=None):
    """Matching animated preview; no generic GIF fallback is allowed."""
    if item_id is not None:
        custom = asset_path("items", "animated", f"custom_{int(item_id)}.gif")
        if os.path.isfile(custom):
            return custom
    slug = item_asset_slug(item_name)
    if not slug:
        return None
    path = asset_path("items", "animated", f"{slug}.gif")
    return path if os.path.isfile(path) else None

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
MIN_ITEM_PRICE = 10_000_000
GLOVE_ITEM_NAME = "Qo‘lqop (Perchatka)"
GLOVE_ITEM_PRICE = MIN_ITEM_PRICE
CLAN_BASE_UPGRADE_COST = 1_000
CUSTOM_GAME_WIN_CHANCE = 50
# Balans tikiladigan o'yinlar (bandit, ruletka...) yoqilgan; PvP garovi balansdan olib qo'yiladi, duel vaqtida ham boshqa o'yinlar o'ynash mumkin.
ENABLE_BALANCE_WAGER_GAMES = True

STAR_PACKAGES = {
    10: 5_000_000,
    25: 13_000_000,
    50: 27_500_000,
    100: 60_000_000,
}

BACKGROUND_THEMES = [
    ("Qorli o‘rmon", "🌲", 5_000_000, "forest", "Qor bosgan archa va muzli osmon"),
    ("Yangi yil chiroqlari", "🎄", 7_500_000, "lights", "Rangli yangi yil chiroqlari"),
    ("Muz qal’asi", "🏰", 10_000_000, "castle", "Moviy muz saroyi"),
    ("Muz ajdahosi", "🐉", 15_000_000, "dragon", "Muzli ajdaho silueti"),
    ("Olov ajdahosi", "🔥", 17_500_000, "fire", "Qorong‘i fondagi olov ajdahosi"),
    ("Anime qish", "❄️", 12_500_000, "anime", "Anime uslubidagi qish manzarasi"),
    ("Neon qor", "💠", 12_000_000, "neon", "Neon rangli qor yog‘ishi"),
    ("Muz galaktikasi", "🌌", 20_000_000, "galaxy", "Yulduzli muz galaktikasi"),
    ("Binafsha aurora", "💜", 15_000_000, "aurora", "Binafsha shimol yog‘dusi"),
    ("Oltin bo‘ron", "✨", 25_000_000, "gold", "Oltin rangli qish bo‘roni"),
    ("Rojdestvo shaharchasi", "🏘️", 9_000_000, "village", "Qorli bayram shaharchasi"),
    ("Qutb kechasi", "🌙", 8_000_000, "night", "Yulduzli qutb kechasi"),
    ("Kristall vodiy", "💎", 18_000_000, "crystal", "Yaltiroq muz kristallari"),
    ("Sakura qishi", "🌸", 13_000_000, "sakura", "Qor bilan qoplangan sakura"),
    ("Muz tog‘lari", "🏔️", 6_500_000, "mountain", "Baland qorli tog‘lar"),
    ("Soyadagi ajdaho", "🐲", 22_000_000, "shadow", "To‘q rangli ajdaho manzarasi"),
    ("Moviy alanga", "🧊", 14_000_000, "bluefire", "Moviy muz alangasi"),
    ("Yulduzli tun", "⭐", 7_000_000, "stars", "Yulduzlar va mayin qor"),
    ("Qishki anime shahar", "🌃", 16_000_000, "animecity", "Anime uslubidagi tungi shahar"),
    ("Afsonaviy ajdaho", "🐉", 30_000_000, "legenddragon", "Afsonaviy ajdaho va aurora"),
]
# Narxlar ko'tarildi: barcha fonlar 2 baravar qimmat + 4 ta yangi fon qo'shildi.
BACKGROUND_THEMES = [(n, e, p * 2, s, d) for n, e, p, s, d in BACKGROUND_THEMES] + [
    ("Aysberg bandargohi", "🛳️", 44_000_000, "iceberg", "Muz tog‘lari orasidagi tungi bandargoh"),
    ("Qorbobo vodiysi", "⛄", 36_000_000, "snowman", "Qorbobo va qorli archalar"),
    ("Fonus bayrami", "🏮", 52_000_000, "lantern", "Osmonda uchayotgan yorqin fonuslar"),
    ("Vulqon va qor", "🌋", 80_000_000, "volcano", "Qor ostidagi olovli vulqon"),
]
BACKGROUND_STYLES = {row[3] for row in BACKGROUND_THEMES} | {
    "winter", "aurora", "forest", "lights", "castle", "dragon", "fire", "anime",
    "neon", "galaxy", "gold", "village", "night", "crystal", "sakura", "mountain",
    "shadow", "bluefire", "stars", "animecity", "legenddragon"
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
        "referred_by": "INTEGER",
        "language": "TEXT NOT NULL DEFAULT ''",
    },
    "items": {
        "emoji": "TEXT NOT NULL DEFAULT '🎁'",
        "price": "INTEGER NOT NULL DEFAULT 0",
        "description": "TEXT DEFAULT ''",
        "active": "INTEGER NOT NULL DEFAULT 1",
        "image_file_id": "TEXT NOT NULL DEFAULT ''",
    },
    "clans": {"level": "INTEGER NOT NULL DEFAULT 1"},
    "promos": {"active": "INTEGER NOT NULL DEFAULT 1"},
    "market_listings": {"status": "TEXT NOT NULL DEFAULT 'open'"},
    "duels": {
        "challenger_stake": "INTEGER NOT NULL DEFAULT 0",
        "opponent_stake": "INTEGER NOT NULL DEFAULT 0",
        "started_at": "INTEGER NOT NULL DEFAULT 0",
        "ends_at": "INTEGER NOT NULL DEFAULT 0",
        "max_end": "INTEGER NOT NULL DEFAULT 0",
        "panel_message_id": "INTEGER NOT NULL DEFAULT 0",
        "challenger_dm_message_id": "INTEGER NOT NULL DEFAULT 0",
        "opponent_dm_message_id": "INTEGER NOT NULL DEFAULT 0",
        "last_result": "TEXT NOT NULL DEFAULT ''",
    },
}

DEFAULT_SETTINGS = {
    "welcome": (
        "❄️ <b>HREKO CASIC · WINTER SEASON 1.3</b> ga xush kelibsiz, {name}!\n\n"
        "☃️ Qishki profil fonlari, inventar, do‘kon va garovli PvP sizni kutmoqda.\n"
        "💠 Boshlang‘ich sovg‘a: <b>5 000 Balans</b>"
    ),
    "daily_reward": "500",
    "referral_reward": "50000",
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
    ("🦴", "Suyak", MIN_ITEM_PRICE, "Keyingi PvP duel uchun +1 kuch beradi."),
    ("🧤", GLOVE_ITEM_NAME, GLOVE_ITEM_PRICE, "Kunlik 10 000 balans limitidan oshgan o‘tkazmada avtomatik ishlatiladi."),
    ("🎩", "Kovboy shlyapasi", MIN_ITEM_PRICE, "Profil bezagi; ishlatganda profilga o‘rnatiladi."),
    ("🧿", "Omad tumori", 15_000_000, "Keyingi PvP duel uchun +2 kuch beradi."),
    ("💎", "Kristall", 20_000_000, "Keyingi PvP duel uchun +3 kuch beradi."),
    ("🎟️", "Maxsus chipta", 16_000_000, "Keyingi PvP duel uchun +2 kuch beradi."),
    ("👑", "Oltin toj", 30_000_000, "Profil bezagi va PvP uchun +1 doimiy kuch."),
    ("🪽", "Yorqin qanot", 24_000_000, "Profil bezagi va PvP uchun +1 doimiy kuch."),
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
        CREATE TABLE IF NOT EXISTS backgrounds (
            background_id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            emoji TEXT NOT NULL DEFAULT '🖼️',
            price INTEGER NOT NULL DEFAULT 5000000,
            style TEXT NOT NULL DEFAULT 'winter',
            description TEXT DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_by INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_backgrounds (
            user_id INTEGER NOT NULL,
            background_id INTEGER NOT NULL,
            purchased_at TEXT NOT NULL,
            PRIMARY KEY(user_id, background_id)
        );
        CREATE TABLE IF NOT EXISTS profile_settings (
            user_id INTEGER PRIMARY KEY,
            background_id INTEGER,
            background_enabled INTEGER NOT NULL DEFAULT 0,
            cosmetic_item_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS user_effects (
            user_id INTEGER NOT NULL,
            effect TEXT NOT NULL,
            power INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id, effect)
        );
        CREATE TABLE IF NOT EXISTS duels (
            duel_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            challenger_id INTEGER NOT NULL,
            opponent_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            round_no INTEGER NOT NULL DEFAULT 1,
            challenger_score INTEGER NOT NULL DEFAULT 0,
            opponent_score INTEGER NOT NULL DEFAULT 0,
            challenger_choice TEXT NOT NULL DEFAULT '',
            opponent_choice TEXT NOT NULL DEFAULT '',
            challenger_power INTEGER NOT NULL DEFAULT 0,
            opponent_power INTEGER NOT NULL DEFAULT 0,
            expires_at INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pending_transfers (
            request_id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            chat_id INTEGER NOT NULL,
            amount INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            expires_at INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS event_chats (
            chat_id INTEGER PRIMARY KEY,
            title TEXT DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_event_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS chest_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL,
            ends_at INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'active'
        );
        CREATE TABLE IF NOT EXISTS chest_boxes (
            event_id INTEGER NOT NULL,
            box_no INTEGER NOT NULL,
            reward INTEGER NOT NULL,
            opened_by INTEGER,
            opener_name TEXT NOT NULL DEFAULT '',
            opened_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(event_id, box_no)
        );
        CREATE TABLE IF NOT EXISTS chest_cooldowns (
            user_id INTEGER PRIMARY KEY,
            last_open_ms INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS referrals (
            invitee_id INTEGER PRIMARY KEY,
            inviter_id INTEGER NOT NULL,
            reward INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_referrals_inviter ON referrals(inviter_id);
        CREATE TABLE IF NOT EXISTS group_game_locks (
            chat_id INTEGER NOT NULL,
            game_key TEXT NOT NULL,
            user_id INTEGER NOT NULL,
            started_at INTEGER NOT NULL,
            PRIMARY KEY(chat_id, game_key)
        );
        CREATE TABLE IF NOT EXISTS chat_profile_owners (
            chat_id INTEGER PRIMARY KEY,
            owner_id INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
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

        # Old shop_items/items prices are multiplied only once; the 5,000,000 floor applies.
        price_migration = c.execute(
            "SELECT value FROM settings WHERE key='v12_item_prices_scaled'"
        ).fetchone()
        if not price_migration:
            c.execute(
                "UPDATE items SET price=MAX(COALESCE(price,0)*75, ?) ",
                (MIN_ITEM_PRICE,),
            )
            c.execute(
                "INSERT INTO settings(key,value) VALUES('v12_item_prices_scaled','1')"
            )

        # v13: narxlar ko'tarildi. Faqat bir marta, standart buyum/fonlar qo'shilishidan OLDIN ishlaydi.
        if not c.execute("SELECT value FROM settings WHERE key='v13_prices_raised'").fetchone():
            c.execute("UPDATE items SET price=MAX(COALESCE(price,0)*2, ?)", (MIN_ITEM_PRICE,))
            c.execute("UPDATE backgrounds SET price=COALESCE(price,0)*2")
            c.execute("INSERT INTO settings(key,value) VALUES('v13_prices_raised','1')")

        for emoji, name, price, description in DEFAULT_ITEMS:
            c.execute(
                "INSERT INTO items(emoji,name,price,description) "
                "SELECT ?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM items WHERE name=?)",
                (emoji, name, max(int(price), MIN_ITEM_PRICE), description, name),
            )

        # Seed the 20 built-in winter profile backgrounds without overwriting user/admin edits.
        for bg_name, bg_emoji, bg_price, bg_style, bg_desc in BACKGROUND_THEMES:
            c.execute(
                "INSERT OR IGNORE INTO backgrounds(name,emoji,price,style,description,active,created_by,created_at) "
                "VALUES(?,?,?,?,?,1,0,?)",
                (bg_name, bg_emoji, bg_price, bg_style, bg_desc, datetime.now().isoformat(timespec='seconds')),
            )

        # Import IDs and balances from an existing legacy text file, if one is present.
        import_legacy_users_txt(c)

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
        # Eski (garovsiz, vaqtsiz) duellar yangi tizimda yakunlanmaydi — yopib qo'yiladi
        c.execute("UPDATE duels SET status='expired' WHERE status='active' AND ends_at=0")
        c.execute("UPDATE settings SET value=REPLACE(value,'garovsiz PvP','PvP') WHERE key='welcome'")


def import_legacy_users_txt(con):
    """Import legacy `foydalanuvchilar.txt` or `users.txt` rows as ID BALANCE.

    Accepted examples: `123456789 5000000`, `123456789:5000000`, `123456789,5000000`.
    Existing database balances are never overwritten.
    """
    marker = con.execute(
        "SELECT value FROM settings WHERE key='v12_legacy_text_imported'"
    ).fetchone()
    if marker:
        return 0
    base_dir = os.path.dirname(os.path.abspath(__file__))
    source = next((os.path.join(base_dir, name) for name in
                   ("foydalanuvchilar.txt", "users.txt")
                   if os.path.isfile(os.path.join(base_dir, name))), None)
    if not source:
        log.info("Legacy users text fayli topilmadi; mavjud SQLite foydalanuvchilari o‘zgartirilmadi.")
        return 0

    imported = 0
    parsed_rows = 0
    with open(source, "r", encoding="utf-8-sig") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith(("#", "//")):
                continue
            nums = re.findall(r"\d+", line)
            if len(nums) < 2:
                continue
            try:
                user_id = int(nums[0])
                balance = max(0, int("".join(nums[1:])))
            except ValueError:
                continue
            if user_id <= 0:
                continue
            parsed_rows += 1
            cur = con.execute(
                "INSERT OR IGNORE INTO users(user_id,username,first_name,balance,joined_at) VALUES(?,?,?,?,?)",
                (user_id, "", "Foydalanuvchi", balance, datetime.now().isoformat(timespec="seconds")),
            )
            imported += max(0, cur.rowcount)
    if parsed_rows:
        con.execute(
            "INSERT INTO settings(key,value) VALUES('v12_legacy_text_imported',?)",
            (str(imported),),
        )
        log.info("Legacy matn faylidan import: %s ta foydalanuvchi (%s).", imported, os.path.basename(source))
    else:
        log.warning("%s faylida ID va balans juftliklari topilmadi; keyingi ishga tushishda qayta tekshiriladi.", os.path.basename(source))
    return imported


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
        created = False
        if not row:
            created = True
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
    return created


def get_user(user_id):
    with db() as c:
        return c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()


# ---------------------------------------------------------------------------
# PER-USER LANGUAGE (admin interface intentionally remains Uzbek)
# ---------------------------------------------------------------------------
LANGUAGES = {
    "uz": "🇺🇿 O‘zbekcha",
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
}
I18N = {
    "uz": {
        "choose": "🌐 <b>Tilni tanlang</b>\nBot qaysi tilda ishlashini xohlaysiz?",
        "saved": "✅ Til o‘zgartirildi: <b>{language}</b>",
        "language_menu": "🌐 Tillar",
        "profile": "❄️ Profil", "balance": "💠 Balans", "games": "🎮 O‘yinlar",
        "duel": "⚔️ PvP duel", "daily": "🎁 Kunlik bonus", "loot": "🎁 Kunlik sovg‘a",
        "inventory": "🎒 Inventar", "shop": "🏪 Do‘kon", "backgrounds": "🖼 Fonlarim",
        "market": "🛒 Bozor", "top": "🏆 Reyting", "stars": "⭐ Stars",
        "ref": "👥 Referal", "promo": "🎟 Promo-kod", "help": "ℹ️ Yordam",
        "welcome": "❄️ <b>HREKO CASIC</b> ga xush kelibsiz, {name}!\n\nMenyu orqali kerakli bo‘limni tanlang.",
        "balance_line": "💠 Balansingiz: <b>{amount} {currency}</b>",
        "help_title": "ℹ️ <b>YORDAM</b>\nAsosiy buyruqlar: /start, /profile, /balance, /daily, /shop, /inventory, /market, /top, /ref, /stars, /help",
        "games_title": "🎮 <b>O‘YINLAR</b>\nO‘zingizga yoqqan o‘yinni tanlang.",
        "change_language": "🌐 Tilni o‘zgartirish",
    },
    "ru": {
        "choose": "🌐 <b>Выберите язык</b>\nНа каком языке вы хотите пользоваться ботом?",
        "saved": "✅ Язык изменён: <b>{language}</b>",
        "language_menu": "🌐 Язык",
        "profile": "❄️ Профиль", "balance": "💠 Баланс", "games": "🎮 Игры",
        "duel": "⚔️ PvP-дуэль", "daily": "🎁 Ежедневный бонус", "loot": "🎁 Ежедневный подарок",
        "inventory": "🎒 Инвентарь", "shop": "🏪 Магазин", "backgrounds": "🖼 Мои фоны",
        "market": "🛒 Рынок", "top": "🏆 Рейтинг", "stars": "⭐ Stars",
        "ref": "👥 Рефералы", "promo": "🎟 Промокод", "help": "ℹ️ Помощь",
        "welcome": "❄️ Добро пожаловать в <b>HREKO CASIC</b>, {name}!\n\nВыберите нужный раздел в меню.",
        "balance_line": "💠 Ваш баланс: <b>{amount} {currency}</b>",
        "help_title": "❄️ <b>HREKO CASIC · WINTER SEASON 1.3</b>\n━━━━━━━━━━━━━━━━━━\n<b>ОСНОВНЫЕ КОМАНДЫ:</b>\n• /start — меню и профиль\n• /profile — профиль и график баланса\n• /balance — ваш баланс\n• /daily — ежедневный бонус (может требоваться подписка на бонусный канал)\n• /loot — ежедневный бесплатный сундук\n• /top — топ-10 игроков\n• /promo CODE — активировать промокод\n• /stars — поддержать проект через Telegram Stars\n• /ref — реферальная ссылка и награды\n━━━━━━━━━━━━━━━━━━\n<b>МАГАЗИН, ИНВЕНТАРЬ И РЫНОК:</b>\n• /shop — предметы и фоны профиля\n• /backgrounds — управление купленными фонами\n• /inventory — ваши предметы\n• /use ID_OR_NAME — использовать предмет или установить его в профиле\n• /sell ID QUANTITY PRICE — выставить предмет на рынок\n• /market — объявления на рынке\n• /buy ID — купить предмет с рынка\n• /clan — меню кланов\n• +AMOUNT @username или ответ +AMOUNT — перевод баланса (дневной лимит 10 000, затем требуется 🧤 перчатка)\n━━━━━━━━━━━━━━━━━━\n<b>ИГРЫ И PvP:</b>\n• <code>bandit 1000</code> · <code>ruletka 1000</code> · <code>futbol 1000</code> · <code>basketbol 1000</code> · <code>dart 1000</code> · <code>bouling 1000</code>\n• <code>/duel @username</code> — PvP-дуэль со ставками (1–3 часа)\n• <code>/event_on</code> · <code>/event_off</code> — включить или выключить события с сундуками в группе",
        "games_title": "❄️ <b>HREKO CASIC · ЗИМНИЕ ИГРЫ</b>\n━━━━━━━━━━━━━━━━━━\n⚔️ <b>PvP-дуэль</b> — игра 1 на 1 с другом, длительность от 1 до 3 часов.\n• <code>/duel @username</code> — пригласить на дуэль\n• Или ответьте на сообщение пользователя командой <code>/duel</code>.\n• Во время дуэли можно увеличивать 💰 ставку: победитель забирает банк, ставка проигравшего не возвращается.\n• Без дополнительных ставок дуэль завершается через 1 час; каждая ставка продлевает время на 15 минут.\n━━━━━━━━━━━━━━━━━━\n🎁 В группах каждые 2 часа появляется событие с 4 сундуками на 5 минут.\n🎲 В каждой группе одинаковая игра запускается только одна за раз; игры в личном чате не блокируются.",
        "change_language": "🌐 Изменить язык",
    },
    "en": {
        "choose": "🌐 <b>Choose your language</b>\nWhich language would you like to use the bot in?",
        "saved": "✅ Language changed to: <b>{language}</b>",
        "language_menu": "🌐 Language",
        "profile": "❄️ Profile", "balance": "💠 Balance", "games": "🎮 Games",
        "duel": "⚔️ PvP duel", "daily": "🎁 Daily bonus", "loot": "🎁 Daily gift",
        "inventory": "🎒 Inventory", "shop": "🏪 Shop", "backgrounds": "🖼 My backgrounds",
        "market": "🛒 Market", "top": "🏆 Leaderboard", "stars": "⭐ Stars",
        "ref": "👥 Referrals", "promo": "🎟 Promo code", "help": "ℹ️ Help",
        "welcome": "❄️ Welcome to <b>HREKO CASIC</b>, {name}!\n\nChoose a section from the menu.",
        "balance_line": "💠 Your balance: <b>{amount} {currency}</b>",
        "help_title": "❄️ <b>HREKO CASIC · WINTER SEASON 1.3</b>\n━━━━━━━━━━━━━━━━━━\n<b>MAIN COMMANDS:</b>\n• /start — menu and profile\n• /profile — profile and balance chart\n• /balance — your balance\n• /daily — daily bonus (bonus-channel subscription may be required)\n• /loot — daily free gift crate\n• /top — top-10 leaderboard\n• /promo CODE — redeem a promo code\n• /stars — support the project with Telegram Stars\n• /ref — referral link and rewards\n━━━━━━━━━━━━━━━━━━\n<b>SHOP, INVENTORY AND MARKET:</b>\n• /shop — items and profile backgrounds\n• /backgrounds — manage purchased backgrounds\n• /inventory — your items\n• /use ID_OR_NAME — use an item or equip it on your profile\n• /sell ID QUANTITY PRICE — list an item on the market\n• /market — market listings\n• /buy ID — buy an item from the market\n• /clan — clan menu\n• +AMOUNT @username or reply +AMOUNT — transfer balance (daily limit 10,000; a 🧤 glove is needed above it)\n━━━━━━━━━━━━━━━━━━\n<b>GAMES AND PvP:</b>\n• <code>bandit 1000</code> · <code>ruletka 1000</code> · <code>futbol 1000</code> · <code>basketbol 1000</code> · <code>dart 1000</code> · <code>bouling 1000</code>\n• <code>/duel @username</code> — PvP duel with stakes (1–3 hours)\n• <code>/event_on</code> · <code>/event_off</code> — enable or disable crate events in a group",
        "games_title": "❄️ <b>HREKO CASIC · WINTER GAMES</b>\n━━━━━━━━━━━━━━━━━━\n⚔️ <b>PvP duel</b> — play 1v1 with a friend for 1 to 3 hours.\n• <code>/duel @username</code> — challenge a player\n• Or reply to a user's message with <code>/duel</code>.\n• You can add 💰 stakes during a duel: the winner takes the pot and the loser's stake is not returned.\n• Without additional stakes, the duel ends after 1 hour; each stake adds 15 minutes.\n━━━━━━━━━━━━━━━━━━\n🎁 A group crate event with 4 crates appears every 2 hours and lasts 5 minutes.\n🎲 Only one instance of the same game can run in a group at a time; private-chat games are not affected.",
        "change_language": "🌐 Change language",
    },
}

def user_language(user_id):
    # Admin tools and the admin-facing home interface always remain Uzbek.
    try:
        if is_admin(int(user_id)):
            return "uz"
        row = get_user(int(user_id))
        code = (row["language"] or "").lower() if row else ""
        return code if code in LANGUAGES else "uz"
    except Exception:
        return "uz"

def tr(user_id, key, **kwargs):
    lang = user_language(user_id)
    template = I18N.get(lang, I18N["uz"]).get(key, I18N["uz"].get(key, key))
    try:
        return template.format(**kwargs)
    except (KeyError, ValueError):
        return template

def language_keyboard():
    markup = types.InlineKeyboardMarkup(row_width=1)
    for code, label in LANGUAGES.items():
        markup.add(types.InlineKeyboardButton(label, callback_data=f"lang:set:{code}"))
    return markup

def show_language_picker(chat_id, user_id, edit_message_id=None):
    text = I18N[user_language(user_id)]["choose"]
    if edit_message_id:
        return bot.edit_message_text(text, chat_id, edit_message_id, reply_markup=language_keyboard())
    return bot.send_message(chat_id, text, reply_markup=language_keyboard())

def save_user_language(user_id, code):
    if code not in LANGUAGES:
        return False
    with db() as c:
        c.execute("UPDATE users SET language=? WHERE user_id=?", (code, int(user_id)))
    return True



# ---------------------------------------------------------------------------
# FULL USER-FACING LOCALIZATION LAYER
# Admins intentionally keep the original Uzbek interface.
# ---------------------------------------------------------------------------
_TEXT_TRANSLATIONS = {
    "ru": {},
    "en": {},
}

def _add_translation(uz, ru, en):
    _TEXT_TRANSLATIONS["ru"][uz] = ru
    _TEXT_TRANSLATIONS["en"][uz] = en

# Main sections, profiles, inventory, shop and marketplace.
_add_translation("❄️ <b>WINTER SEASON · PROFIL</b>", "❄️ <b>ЗИМНИЙ СЕЗОН · ПРОФИЛЬ</b>", "❄️ <b>WINTER SEASON · PROFILE</b>")
_add_translation("🧑 Ism:", "🧑 Имя:", "🧑 Name:")
_add_translation("🛡 Klan:", "🛡 Клан:", "🛡 Clan:")
_add_translation("🏆 Reyting:", "🏆 Рейтинг:", "🏆 Rank:")
_add_translation("🎮 O‘yinlar:", "🎮 Игры:", "🎮 Games:")
_add_translation("🏅 Yutuqlar:", "🏅 Победы:", "🏅 Wins:")
_add_translation("🎒 Inventardagi buyumlar:", "🎒 Предметы в инвентаре:", "🎒 Inventory items:")
_add_translation("🖼 Profil foni:", "🖼 Фон профиля:", "🖼 Profile background:")
_add_translation("✨ Bezak:", "✨ Украшение:", "✨ Cosmetic:")
_add_translation("🛒 Faol e’lonlar:", "🛒 Активные объявления:", "🛒 Active listings:")
_add_translation("🏆 <b>TOP-10 BALANS REYTINGI</b>", "🏆 <b>ТОП-10 ПО БАЛАНСУ</b>", "🏆 <b>TOP-10 BALANCE LEADERBOARD</b>")
_add_translation("🎒 <b>INVENTAR</b>", "🎒 <b>ИНВЕНТАРЬ</b>", "🎒 <b>INVENTORY</b>")
_add_translation("ID — Buyum — Soni", "ID — Предмет — Количество", "ID — Item — Quantity")
_add_translation("\n🧤 Buyumni ishlatish: <code>/use ID</code> yoki <code>use nomi</code>", "\n🧤 Использовать предмет: <code>/use ID</code> или <code>use name</code>", "\n🧤 Use an item: <code>/use ID</code> or <code>use name</code>")
_add_translation("🛒 Buyumni bozorga qo‘yish: <code>/sell ID MIQDOR NARX</code>", "🛒 Выставить предмет на рынок: <code>/sell ID QUANTITY PRICE</code>", "🛒 List an item on the market: <code>/sell ID QUANTITY PRICE</code>")
_add_translation("🎁 <b>BUYUMLAR GURUHI</b>", "🎁 <b>КАТЕГОРИИ ПРЕДМЕТОВ</b>", "🎁 <b>ITEM CATEGORIES</b>")
_add_translation("Ko‘rish va xarid qilish uchun kerakli buyumni tanlang:", "Выберите предмет для просмотра и покупки:", "Choose an item to view and purchase:")
_add_translation("Qishki kolleksiya buyumi", "Предмет зимней коллекции", "Winter collection item")
_add_translation("💠 Narx:", "💠 Цена:", "💠 Price:")
_add_translation("❄️ <b>HREKO CASIC · QISHKI DO‘KON</b>", "❄️ <b>HREKO CASIC · ЗИМНИЙ МАГАЗИН</b>", "❄️ <b>HREKO CASIC · WINTER SHOP</b>")
_add_translation("Valyuta:", "Валюта:", "Currency:")
_add_translation("Bo‘limni tanlang:", "Выберите раздел:", "Choose a section:")
_add_translation("🖼 <b>QISHKI PROFIL FONLARI</b>", "🖼 <b>ЗИМНИЕ ФОНЫ ПРОФИЛЯ</b>", "🖼 <b>WINTER PROFILE BACKGROUNDS</b>")
_add_translation("✅ Sotib olingan", "✅ Куплено", "✅ Purchased")
_add_translation("👤 Fonlarim", "👤 Мои фоны", "👤 My backgrounds")
_add_translation("⬅️ Do‘kon bo‘limlari", "⬅️ Разделы магазина", "⬅️ Shop sections")
_add_translation("🖼 <b>MENING FONLARIM</b>", "🖼 <b>МОИ ФОНЫ</b>", "🖼 <b>MY BACKGROUNDS</b>")
_add_translation("🟢 O‘rnatilgan", "🟢 Установлен", "🟢 Equipped")
_add_translation("⚪️ O‘rnatilmagan", "⚪️ Не установлен", "⚪️ Not equipped")
_add_translation("✅ Yoqish", "✅ Включить", "✅ Enable")
_add_translation("🗑 O‘chirish", "🗑 Удалить", "🗑 Delete")
_add_translation("🔕 Fonlarni o‘chirish", "🔕 Отключить фоны", "🔕 Disable backgrounds")
_add_translation("🛍 Yangi fon olish", "🛍 Купить новый фон", "🛍 Get a new background")
_add_translation("🛍 Купить", "🛍 Купить", "🛍 Buy")
_add_translation("🛍 Sotib olish", "🛍 Купить", "🛍 Purchase")
_add_translation("⬅️ Buyumlar ro‘yxati", "⬅️ Список предметов", "⬅️ Item list")
_add_translation("🛒 Xarid qilish", "🛒 Купить", "🛒 Purchase")
_add_translation("🖼 Rasm admin tomonidan hali biriktirilmagan.", "🖼 Администратор ещё не добавил изображение.", "🖼 The admin has not added an image yet.")
_add_translation("🖼 Bu buyum uchun rasm biriktirilmagan.", "🖼 Для этого предмета не добавлено изображение.", "🖼 No image has been added for this item.")
_add_translation("🛒 <b>O‘YINCHILAR BOZORI</b>", "🛒 <b>РЫНОК ИГРОКОВ</b>", "🛒 <b>PLAYER MARKET</b>")
_add_translation("Hozircha sotuvda buyum yo‘q. Inventardan /sell orqali e’lon qo‘ying.", "Пока нет предметов на продажу. Выставьте предмет из инвентаря командой /sell.", "There are no items for sale yet. List an item from your inventory with /sell.")
_add_translation("🛒 <b>HREKO BOZORI · WINTER 1.3</b>", "🛒 <b>РЫНОК HREKO · WINTER 1.3</b>", "🛒 <b>HREKO MARKET · WINTER 1.3</b>")
_add_translation("Har bir e’lon faqat o‘z buyumining rasmini ko‘rsatadi.", "В каждом объявлении показывается изображение именно этого предмета.", "Each listing displays only the image belonging to that item.")
_add_translation("👤 Sotuvchi:", "👤 Продавец:", "👤 Seller:")
_add_translation("🆔 E’lon:", "🆔 Объявление:", "🆔 Listing:")
_add_translation("🛍 Sotib olish", "🛍 Купить", "🛍 Buy")
_add_translation("🛒 E’loningiz sotildi! +", "🛒 Ваше объявление продано! На ваш счёт зачислено +", "🛒 Your listing was sold! + was added to your balance:")
_add_translation(" hisobingizga qo‘shildi.", " зачислено на ваш счёт.", " was added to your account.")

# Language, access and common feedback.
_add_translation("🔒 Botdan foydalanish uchun admin belgilagan kanallarga obuna bo‘ling.", "🔒 Чтобы пользоваться ботом, подпишитесь на каналы, указанные администратором.", "🔒 Subscribe to the channels selected by the admin to use the bot.")
_add_translation("📢 Kanalga o‘tish", "📢 Перейти на канал", "📢 Open channel")
_add_translation("🔄 Obunani tekshirish", "🔄 Проверить подписку", "🔄 Check subscription")
_add_translation("🎁 Kunlik bonusni olish uchun bonus kanaliga obuna bo‘ling:", "🎁 Подпишитесь на бонусный канал, чтобы получить ежедневный бонус:", "🎁 Subscribe to the bonus channel to claim your daily reward:")
_add_translation("⛔ Hisobingiz vaqtincha cheklangan. Admin bilan bog‘laning.", "⛔ Доступ к вашему аккаунту временно ограничен. Свяжитесь с администратором.", "⛔ Your account is temporarily restricted. Contact an admin.")
_add_translation("❌ Buyum topilmadi.", "❌ Предмет не найден.", "❌ Item not found.")
_add_translation("🏪 Buyumlar bo‘limi hozircha bo‘sh.", "🏪 Раздел предметов пока пуст.", "🏪 The items section is empty for now.")
_add_translation("🎒 Inventaringiz hozircha bo‘sh. Do‘kon yoki bepul qutidan buyum oling!", "🎒 Ваш инвентарь пока пуст. Получите предмет в магазине или из бесплатного сундука!", "🎒 Your inventory is empty. Get an item from the shop or a free crate!")
_add_translation("🖼 Sizda hali fon yo‘q. Do‘kon → Profil fonlari bo‘limidan xarid qiling.", "🖼 У вас пока нет фонов. Купите их в Магазин → Фоны профиля.", "🖼 You do not have any backgrounds yet. Buy one in Shop → Profile backgrounds.")
_add_translation("Referal havolasini olish uchun bot username sozlangan bo‘lishi kerak.", "Чтобы получить реферальную ссылку, у бота должно быть задано имя пользователя.", "The bot must have a username configured before you can get a referral link.")
_add_translation("🔗 Havolani ulashish", "🔗 Поделиться ссылкой", "🔗 Share link")
_add_translation("👥 <b>REFERAL DASTURI · WINTER SEASON 1.3</b>", "👥 <b>РЕФЕРАЛЬНАЯ ПРОГРАММА · WINTER SEASON 1.3</b>", "👥 <b>REFERRAL PROGRAM · WINTER SEASON 1.3</b>")
_add_translation("🔗 Sizning havolangiz:", "🔗 Ваша ссылка:", "🔗 Your link:")
_add_translation("👤 Taklif qilingan do‘stlar:", "👤 Приглашено друзей:", "👤 Friends invited:")
_add_translation("💠 Jami olingan mukofot:", "💠 Всего получено наград:", "💠 Total rewards earned:")
_add_translation("🎁 Har bir yangi do‘st uchun:", "🎁 За каждого нового друга:", "🎁 For each new friend:")
_add_translation("Mukofot do‘st botga birinchi marta aynan sizning referal havolangiz orqali kirganda beriladi.", "Награда начисляется, когда друг впервые запускает бота именно по вашей реферальной ссылке.", "The reward is granted when a friend starts the bot for the first time using your referral link.")
_add_translation("🎉 Do‘stingiz taklif havolasi orqali qo‘shildi! +", "🎉 Ваш друг присоединился по реферальной ссылке! Начислено +", "🎉 Your friend joined through your referral link! +")
_add_translation(" referal mukofoti berildi.", " — реферальная награда.", " referral reward has been credited.")

# Clan and balance transfer messages.
_add_translation("🛡 <b>DO‘STLAR / KLAN TIZIMI</b>", "🛡 <b>ДРУЗЬЯ / СИСТЕМА КЛАНОВ</b>", "🛡 <b>FRIENDS / CLAN SYSTEM</b>")
_add_translation("Siz hali hech qanday klanda emassiz.", "Вы пока не состоите ни в одном клане.", "You are not in a clan yet.")
_add_translation("⭐ Daraja:", "⭐ Уровень:", "⭐ Level:")
_add_translation("👥 A’zolar soni:", "👥 Участников:", "👥 Members:")
_add_translation("⬆️ Keyingi daraja narxi:", "⬆️ Цена следующего уровня:", "⬆️ Next level cost:")
_add_translation("<b>BUYRUQLAR:</b>", "<b>КОМАНДЫ:</b>", "<b>COMMANDS:</b>")
_add_translation("— yangi klan ochish", "— создать новый клан", "— create a new clan")
_add_translation("— klan/do‘st jamoasiga qo‘shilish", "— вступить в клан", "— join a clan")
_add_translation("— balans orqali klan darajasini ko‘tarish (2x)", "— повысить уровень клана за баланс (×2)", "— upgrade the clan level using balance (×2)")
_add_translation("— klandan chiqish", "— покинуть клан", "— leave the clan")
_add_translation("<b>MAVJUD KLANLAR:</b>", "<b>СУЩЕСТВУЮЩИЕ КЛАНЫ:</b>", "<b>AVAILABLE CLANS:</b>")
_add_translation("🚪 Klandan chiqish", "🚪 Покинуть клан", "🚪 Leave clan")
_add_translation("⬆️ Daraja oshirish (", "⬆️ Повысить уровень (", "⬆️ Upgrade level (")
_add_translation("❌ Klan nomi 2–28 belgidan iborat bo‘lsin. Masalan:", "❌ Название клана должно содержать 2–28 символов. Например:", "❌ Clan names must be 2–28 characters long. For example:")
_add_translation("ℹ️ Siz allaqachon klandasiz. Avval", "ℹ️ Вы уже состоите в клане. Сначала отправьте", "ℹ️ You are already in a clan. First send")
_add_translation("❌ Bu nomdagi klan allaqachon mavjud.", "❌ Клан с таким названием уже существует.", "❌ A clan with this name already exists.")
_add_translation("✅ Klandan chiqdingiz.", "✅ Вы покинули клан.", "✅ You left the clan.")
_add_translation("❌ Bunday klan topilmadi.", "❌ Такой клан не найден.", "❌ Clan not found.")
_add_translation("❌ Siz hech qanday klanda emassiz.", "❌ Вы не состоите в клане.", "❌ You are not in a clan.")
_add_translation("❌ Siz klanda emassiz. Avval klan yarating yoki qo‘shiling.", "❌ Вы не состоите в клане. Сначала создайте клан или вступите в него.", "❌ You are not in a clan. Create or join one first.")
_add_translation("❌ Klan topilmadi.", "❌ Клан не найден.", "❌ Clan not found.")
_add_translation("Klan darajasini ko‘tarish uchun", "Для повышения уровня клана требуется", "To upgrade the clan level, you need")
_add_translation("Joriy balans:", "Текущий баланс:", "Current balance:")
_add_translation("🎉 ", "🎉 ", "🎉 ")
_add_translation(" klani ", " клан повышен до ", " clan upgraded to ")
_add_translation("ga ko‘tarildi!", "!", "!")
_add_translation("📉 Sarflandi:", "📉 Потрачено:", "📉 Spent:")
_add_translation("💠 Balans:", "💠 Баланс:", "💠 Balance:")
_add_translation("⬆️ Keyingi daraja narxi:", "⬆️ Цена следующего уровня:", "⬆️ Next level cost:")
_add_translation("❌ Miqdor 1 dan katta bo‘lsin.", "❌ Сумма должна быть больше 1.", "❌ The amount must be greater than 1.")
_add_translation("❌ Qabul qiluvchi botda ro‘yxatdan o‘tmagan yoki bot hisobi.", "❌ Получатель не зарегистрирован в боте или это бот-аккаунт.", "❌ The recipient is not registered with the bot or is a bot account.")
_add_translation("❌ O‘zingizga balans o‘tkaza olmaysiz.", "❌ Нельзя переводить баланс самому себе.", "❌ You cannot transfer balance to yourself.")
_add_translation("❌ O‘tkazma miqdori 1 dan 1 000 000 000 000 gacha bo‘lishi kerak.", "❌ Сумма перевода должна быть от 1 до 1 000 000 000 000.", "❌ The transfer amount must be between 1 and 1,000,000,000,000.")
_add_translation("❌ Qabul qiluvchi botda ro‘yxatdan o‘tmagan.", "❌ Получатель не зарегистрирован в боте.", "❌ The recipient is not registered with the bot.")
_add_translation("❌ Qabul qiluvchi botda /start yuborishi kerak.", "❌ Получатель должен отправить боту команду /start.", "❌ The recipient must send /start to the bot.")
_add_translation("❌ Botga balans o‘tkazib bo‘lmaydi.", "❌ Нельзя переводить баланс боту.", "❌ You cannot transfer balance to a bot.")
_add_translation("💠 <b>BALANS O‘TKAZMASI</b>", "💠 <b>ПЕРЕВОД БАЛАНСА</b>", "💠 <b>BALANCE TRANSFER</b>")
_add_translation("Qabul qiluvchi:", "Получатель:", "Recipient:")
_add_translation("Miqdor:", "Сумма:", "Amount:")
_add_translation("O‘tkazishni tasdiqlaysizmi? 3 daqiqada javob bering.", "Подтвердить перевод? Ответьте в течение 3 минут.", "Confirm the transfer? Respond within 3 minutes.")
_add_translation("✅ Tasdiqlash", "✅ Подтвердить", "✅ Confirm")
_add_translation("❌ Kerakmas", "❌ Отмена", "❌ Cancel")
_add_translation("💠 Sizga <b>", "💠 Пользователь <b>", "💠 User <b>")
_add_translation("</b> <b>", "</b> перевёл вам <b>", "</b> transferred <b>")
_add_translation("</b> o‘tkazdi!", "</b>!", "</b> to you!")
_add_translation("✅ <b>", "✅ <b>", "✅ <b>")
_add_translation("</b>ga <b>", "</b> — <b>", "</b> — <b>")
_add_translation("</b> o‘tkazildi!", "</b> переведено!", "</b> transferred!")
_add_translation("💠 Sizning balansingiz:", "💠 Ваш баланс:", "💠 Your balance:")
_add_translation("📊 Bugungi o‘tkazma:", "📊 Переведено сегодня:", "📊 Transferred today:")
_add_translation("🎉 ", "🎉 ", "🎉 ")

# Daily rewards, promo codes and referral flow.
_add_translation("⏳ Kunlik bonusni bugun olib bo‘lgansiz. Ertaga yana oling!", "⏳ Вы уже получили ежедневный бонус сегодня. Приходите завтра!", "⏳ You have already claimed today's daily bonus. Come back tomorrow!")
_add_translation("🎁 Kunlik sovg‘a:", "🎁 Ежедневный подарок:", "🎁 Daily reward:")
_add_translation("🎁 Kunlik bonus", "🎁 Ежедневный бонус", "🎁 Daily bonus")
_add_translation("🎁 Kunlik sovg‘a qutisi", "🎁 Ежедневный подарочный сундук", "🎁 Daily gift crate")
_add_translation("❌ Promo-kod formati noto‘g‘ri.", "❌ Неверный формат промокода.", "❌ Invalid promo code format.")
_add_translation("❌ Promo-kod yaroqsiz yoki ishlatish soni tugagan.", "❌ Промокод недействителен или лимит его использований исчерпан.", "❌ The promo code is invalid or its usage limit has been reached.")
_add_translation("ℹ️ Bu promo-koddan avval foydalangansiz.", "ℹ️ Вы уже использовали этот промокод.", "ℹ️ You have already used this promo code.")
_add_translation("🎉 Promo qabul qilindi! +", "🎉 Промокод принят! Начислено +", "🎉 Promo code accepted! +")
_add_translation("✅ Promo yaratildi:", "✅ Промокод создан:", "✅ Promo code created:")
_add_translation("🎁 Bugungi bepul qutingizni ochib bo‘lgansiz. Ertaga yana ochasiz!", "🎁 Вы уже открыли бесплатный сундук сегодня. Попробуйте завтра!", "🎁 You have already opened today's free crate. Come back tomorrow!")
_add_translation("🎁 <b>BEPUL KUNLIK SOVG‘A QUTISI</b>", "🎁 <b>ЕЖЕДНЕВНЫЙ БЕСПЛАТНЫЙ ПОДАРОЧНЫЙ СУНДУК</b>", "🎁 <b>FREE DAILY GIFT CRATE</b>")
_add_translation("🎁 Bepul sovg‘a qutisi: ", "🎁 Бесплатный подарочный сундук: ", "🎁 Free gift crate: ")
_add_translation("💠 Sizga <b>+", "💠 Вы получили <b>+", "💠 You received <b>+")
_add_translation("</b> tushdi!", "</b>!", "</b>!")
_add_translation("🎒 Inventaringizga ", "🎒 В ваш инвентарь добавлен предмет ", "🎒 Added to your inventory: ")
_add_translation(" qo‘shildi!", "!", "!")
_add_translation("💠 Buyum mavjud emas ekan. O‘rniga +", "💠 Предмет недоступен. Вместо него начислено +", "💠 The item was unavailable. Instead, you received +")

# Duel and event language.
_add_translation("Duel uchun foydalanuvchining xabariga javob qilib <code>/duel</code> yozing yoki <code>/duel @username</code> yuboring.", "Чтобы вызвать на дуэль, ответьте на сообщение пользователя командой <code>/duel</code> или отправьте <code>/duel @username</code>.", "To challenge someone, reply to their message with <code>/duel</code> or send <code>/duel @username</code>.")
_add_translation("O‘zingiz bilan duel o‘ynay olmaysiz.", "Нельзя вызвать на дуэль самого себя.", "You cannot duel yourself.")
_add_translation("Bu foydalanuvchi avval botga /start yuborishi kerak.", "Этот пользователь должен сначала отправить боту /start.", "This user must send /start to the bot first.")
_add_translation("⚔️ Siz allaqachon PvP duelidasiz. Avval uni tugating.", "⚔️ Вы уже участвуете в PvP-дуэли. Сначала завершите её.", "⚔️ You are already in a PvP duel. Finish it first.")
_add_translation("⚔️ Bu o‘yinchi hozir boshqa duelda.", "⚔️ Этот игрок сейчас участвует в другой дуэли.", "⚔️ This player is already in another duel.")
_add_translation("✅ Qabul qilish", "✅ Принять", "✅ Accept")
_add_translation("❌ Rad etish", "❌ Отклонить", "❌ Decline")
_add_translation("❄️ <b>PvP DUEL TAKLIFI</b>", "❄️ <b>ПРИГЛАШЕНИЕ НА PvP-ДУЭЛЬ</b>", "❄️ <b>PvP DUEL INVITATION</b>")
_add_translation(" ni 1v1 duelga chaqirdi.", " приглашает вас на дуэль 1 на 1.", " challenged you to a 1v1 duel.")
_add_translation("⏳ 3 daqiqa ichida javob bering.", "⏳ Ответьте в течение 3 минут.", "⏳ Respond within 3 minutes.")
_add_translation("⏱ Duel kamida 1 soat, ko‘pi bilan 3 soat davom etadi.", "⏱ Дуэль длится от 1 до 3 часов.", "⏱ The duel lasts from 1 to 3 hours.")
_add_translation("💰 Duel davomida garov qo‘shish mumkin: g‘olib bankni oladi, yutqazgan garovi qaytarilmaydi. Garov duel vaqtida balansdan olib qo‘yiladi.", "💰 Во время дуэли можно увеличить ставку: победитель забирает банк, ставка проигравшего не возвращается. Ставка списывается с баланса во время дуэли.", "💰 You can add to the stake during the duel: the winner takes the pot, and the loser's stake is not returned. Stakes are deducted from balance during the duel.")
_add_translation("⚔️ Hujum", "⚔️ Атака", "⚔️ Attack")
_add_translation("🛡 Himoya", "🛡 Защита", "🛡 Defend")
_add_translation("✨ Maxsus", "✨ Особый", "✨ Special")
_add_translation("⚔️ <b>PvP DUEL · ", "⚔️ <b>PvP-ДУЭЛЬ · ", "⚔️ <b>PvP DUEL · ")
_add_translation("-raund</b>", "-й раунд</b>", "-round</b>")
_add_translation("❄️ Duel boshlandi! Birinchi o‘yinchi yurish qiladi, keyin navbat raqibiga o‘tadi.", "❄️ Дуэль началась! Первый игрок делает ход, затем очередь переходит сопернику.", "❄️ The duel has started! The first player makes a move, then it is the opponent's turn.")
_add_translation("🏁 <b>PvP DUEL YAKUNLANDI</b>", "🏁 <b>PvP-ДУЭЛЬ ЗАВЕРШЕНА</b>", "🏁 <b>PvP DUEL FINISHED</b>")
_add_translation("⚪ Hozircha durang", "⚪ Пока ничья", "⚪ Currently tied")
_add_translation("🤝 Durang — garovlar qaytarildi", "🤝 Ничья — ставки возвращены", "🤝 Draw — stakes returned")
_add_translation(" ochko · garov ", " очков · ставка ", " points · stake ")
_add_translation("🏦 Bank:", "🏦 Банк:", "🏦 Pot:")
_add_translation("⏳ Qolgan vaqt:", "⏳ Осталось времени:", "⏳ Time remaining:")
_add_translation(" (min 1 soat, max 3 soat)", " (мин. 1 час, макс. 3 часа)", " (min 1 hour, max 3 hours)")
_add_translation("💰 Garov qo‘shsangiz vaqt +15 daqiqa uzayadi. Garov duel vaqtida balansdan olib qo‘yiladi.", "💰 При увеличении ставки время продлевается на 15 минут. Ставка списывается с баланса во время дуэли.", "💰 Adding to the stake extends the timer by 15 minutes. Stakes are deducted from balance during the duel.")
_add_translation(" yutyapti · 🔴 ", " ведёт · 🔴 ", " is leading · 🔴 ")
_add_translation(" yutqazyapti", " проигрывает", " is behind")
_add_translation("🏆 G‘olib:", "🏆 Победитель:", "🏆 Winner:")
_add_translation("💰 Bank ", "💰 Банк ", "💰 Pot ")
_add_translation(" ga o‘tdi. Yutqazganning garovi qaytarilmadi.", " забирает. Ставка проигравшего не возвращается.", " won it. The loser's stake is not returned.")
_add_translation("Duel taklifi rad etildi.", "Приглашение на дуэль отклонено.", "Duel invitation declined.")
_add_translation("Duel boshlandi!", "Дуэль началась!", "The duel has started!")
_add_translation("Raund yakunlandi!", "Раунд завершён!", "Round finished!")
_add_translation("Tanlov noto‘g‘ri.", "Неверный выбор.", "Invalid choice.")
_add_translation("Tanlov qabul qilindi. Navbat raqibingizda.", "Выбор принят. Ход соперника.", "Choice accepted. It is your opponent's turn.")
_add_translation("Bu duel faol emas yoki allaqachon javob berilgan.", "Эта дуэль неактивна или на неё уже ответили.", "This duel is inactive or has already been answered.")
_add_translation("Bu taklif sizga yuborilmagan.", "Это приглашение отправлено не вам.", "This invitation was not sent to you.")
_add_translation("Duel taklifi muddati tugagan.", "Срок действия приглашения на дуэль истёк.", "The duel invitation has expired.")
_add_translation("Duel faol emas.", "Дуэль неактивна.", "The duel is not active.")
_add_translation("Duel vaqti tugadi, natija e’lon qilinmoqda.", "Время дуэли истекло, объявляются результаты.", "The duel timer has ended. Results are being announced.")
_add_translation("Bu raunddagi tanlovingiz saqlangan. Raqibingizni kuting.", "Ваш выбор в этом раунде сохранён. Ожидайте соперника.", "Your move for this round is saved. Wait for your opponent.")
_add_translation("💰 ", "💰 ", "💰 ")
_add_translation(" garov qo‘shildi. Vaqt uzaydi.", " добавлено к ставке. Время продлено.", " added to the stake. Time extended.")
_add_translation("🎁 Eventlar faqat Telegram guruhlarida ishlaydi.", "🎁 События доступны только в группах Telegram.", "🎁 Events are available only in Telegram groups.")
_add_translation("✅ Guruhda eventlar yoqildi. Har 2 soatda sandiq eventi chiqadi.", "✅ События в группе включены. Сундук появляется каждые 2 часа.", "✅ Group events enabled. A crate event will appear every 2 hours.")
_add_translation("🔕 Guruhda eventlar o‘chirildi.", "🔕 События в группе отключены.", "🔕 Group events disabled.")
_add_translation("ℹ️ Bu guruhda event allaqachon davom etmoqda yoki yuborib bo‘lmadi.", "ℹ️ В этой группе событие уже идёт или его не удалось запустить.", "ℹ️ An event is already running in this group or could not be started.")
_add_translation("Bu sandiq allaqachon ochilgan.", "Этот сундук уже открыт.", "This crate has already been opened.")
_add_translation("🎉 Guruh egasi profilini aniqlab bo‘lmadi.", "🎉 Не удалось определить профиль владельца группы.", "🎉 Could not identify the group owner's profile.")
_add_translation("Guruh egasi profilini aniqlab bo‘lmadi.", "Не удалось определить профиль владельца группы.", "Could not identify the group owner's profile.")

# Games, game errors and marketplace purchases.
_add_translation("🎮 O‘yinlar", "🎮 Игры", "🎮 Games")
_add_translation("🎮 <b>O‘YINLAR</b>", "🎮 <b>ИГРЫ</b>", "🎮 <b>GAMES</b>")
_add_translation("❄️ <b>HREKO CASIC · QISHKI O‘YINLAR</b>", "❄️ <b>HREKO CASIC · ЗИМНИЕ ИГРЫ</b>", "❄️ <b>HREKO CASIC · WINTER GAMES</b>")
_add_translation("— do‘stingiz bilan 1v1, kamida 1 soat, ko‘pi bilan 3 soat.", "— 1 на 1 с другом, от 1 до 3 часов.", "— 1v1 with a friend, lasting 1 to 3 hours.")
_add_translation("— duelga chaqirish", "— пригласить на дуэль", "— challenge to a duel")
_add_translation("• Yoki foydalanuvchi xabariga javob qilib", "• Или ответьте на сообщение пользователя командой", "• Or reply to a user's message with")
_add_translation("• Duel davomida 💰 garov qo‘shiladi: g‘olib bankni oladi, yutqazganning garovi qaytarilmaydi.", "• Во время дуэли 💰 можно увеличить ставку: победитель забирает банк, ставка проигравшего не возвращается.", "• 💰 Stakes can be increased during a duel: the winner takes the pot and the loser's stake is not returned.")
_add_translation("• Garov kiritilmasa duel 1 soatda to‘xtaydi; har garov vaqtni +15 daqiqa uzaytiradi.", "• Без ставок дуэль заканчивается через 1 час; каждая ставка добавляет 15 минут.", "• Without additional stakes, the duel ends after 1 hour; each added stake extends it by 15 minutes.")
_add_translation("🎁 Guruhlarda har 2 soatda sandiq eventi chiqadi (4 ta sandiq, 5 daqiqa).", "🎁 В группах каждые 2 часа появляется событие с сундуками (4 сундука, 5 минут).", "🎁 A crate event appears in groups every 2 hours (4 crates, 5 minutes).")
_add_translation("🎲 Har bir guruhda bir xil o‘yin navbat bilan ishlaydi; shaxsiy chatdagi o‘yinlar guruh blokirovkasiga kirmaydi.", "🎲 В каждой группе одинаковые игры запускаются по очереди; игры в личном чате не блокируются группой.", "🎲 The same game runs one at a time in each group; private-chat games are not affected by group locks.")
_add_translation("🏆 Reyting hali bo‘sh.", "🏆 Рейтинг пока пуст.", "🏆 The leaderboard is empty for now.")
_add_translation("🎮 Balans tikiladigan tasodifiy o‘yinlar o‘chirilgan.", "🎮 Случайные игры со ставками отключены.", "🎮 Random games with balance wagers are disabled.")
_add_translation("Miqdor 1 dan", "Сумма должна быть от 1 до", "Amount must be between 1 and")
_add_translation(" gacha bo‘lsin.", ".", ".")
_add_translation("Qiymat 1 dan", "Значение должно быть от 1 до", "Value must be between 1 and")
_add_translation("Balans qiymati butun son bo‘lsin.", "Сумма баланса должна быть целым числом.", "The balance amount must be a whole number.")
_add_translation("⏳ Yana ", "⏳ Повторите через ", "⏳ Try again in ")
_add_translation(" soniyadan keyin o‘ynashingiz mumkin.", " секунд.", " seconds.")
_add_translation("⌛ Bugungi Bandit urinishlari tugadi.", "⌛ Попытки в Бандите на сегодня закончились.", "⌛ Your Bandit attempts for today are used up.")
_add_translation("O‘yin animatsiyasini yuborib bo‘lmadi. Birozdan keyin urinib ko‘ring.", "Не удалось отправить анимацию игры. Попробуйте немного позже.", "Could not send the game animation. Please try again shortly.")
_add_translation("Telegram animatsiyasi bajarildi. Natija ochilmoqda...", "Анимация Telegram завершена. Показываем результат...", "Telegram animation finished. Revealing the result...")
_add_translation("⚪ Sharcha doira ichida aylanishni boshladi...", "⚪ Шарик начал вращаться по кругу...", "⚪ The ball started spinning around the wheel...")
_add_translation("🎰 <b>BEPUL KUNLIK SOVG‘A QUTISI</b>", "🎰 <b>БЕСПЛАТНЫЙ ЕЖЕДНЕВНЫЙ ПОДАРОЧНЫЙ СУНДУК</b>", "🎰 <b>FREE DAILY GIFT CRATE</b>")
_add_translation("❌ Bu o‘yin topilmadi yoki admin uni o‘chirgan.", "❌ Игра не найдена или администратор отключил её.", "❌ This game was not found or has been disabled by the admin.")
_add_translation("❌ Balansingizda yetarli mablag‘ yo‘q. Joriy balans:", "❌ Недостаточно средств на балансе. Текущий баланс:", "❌ Insufficient balance. Current balance:")
_add_translation("❌ Miqdor 1–10 000, narx 1–1 000 000 000 000 oralig‘ida bo‘lsin.", "❌ Количество должно быть 1–10 000, цена — от 1 до 1 000 000 000 000.", "❌ Quantity must be 1–10,000 and price must be between 1 and 1,000,000,000,000.")
_add_translation("❌ Inventarda bu buyumdan yetarli miqdor yo‘q. /inventory", "❌ В инвентаре недостаточно этого предмета. /inventory", "❌ You do not have enough of this item in your inventory. /inventory")
_add_translation("✅ Xarid qilindi!", "✅ Покупка выполнена!", "✅ Purchase complete!")
_add_translation("Xarid muvaffaqiyatli!", "Покупка успешна!", "Purchase successful!")
_add_translation("✅ Bu to‘lov avval hisobga olingan.", "✅ Этот платёж уже был учтён.", "✅ This payment has already been processed.")
_add_translation("To‘lov tekshiruvida muammo bo‘ldi. To‘lov ID sini admin bilan ulashing.", "При проверке платежа возникла проблема. Передайте ID платежа администратору.", "There was a problem verifying the payment. Share the payment ID with an admin.")
_add_translation("✅ To‘lov tasdiqlandi! +", "✅ Платёж подтверждён! Начислено +", "✅ Payment confirmed! +")
_add_translation(" balansingizga qo‘shildi.", " добавлено на ваш баланс.", " was added to your balance.")
_add_translation("⭐ <b>LOYIHANI QO‘LLAB-QUVVATLASH</b>", "⭐ <b>ПОДДЕРЖАТЬ ПРОЕКТ</b>", "⭐ <b>SUPPORT THE PROJECT</b>")
_add_translation("Har bir paketning bonusi oldindan aniq ko‘rsatilgan. To‘lov tasdiqlangach aynan shu ", "Бонус каждого пакета указан заранее. После подтверждения платежа будет начислено именно ", "Each package shows its bonus in advance. Once payment is confirmed, exactly ")
_add_translation(" miqdori beriladi.", " в указанном количестве.", " will be credited.")
_add_translation("Stars to‘lovi botning shaxsiy chatida amalga oshiriladi.", "Оплата Stars доступна в личном чате с ботом.", "Stars payments are available in the bot's private chat.")
_add_translation("To‘lov oynasini ochib bo‘lmadi.", "Не удалось открыть окно оплаты.", "Could not open the payment window.")
_add_translation("Avval majburiy kanalga obuna bo‘ling.", "Сначала подпишитесь на обязательный канал.", "Subscribe to the required channel first.")
_add_translation("Obuna tasdiqlandi!", "Подписка подтверждена!", "Subscription confirmed!")
_add_translation("Hali barcha kanallarga obuna bo‘lmagansiz.", "Вы ещё подписались не на все каналы.", "You have not subscribed to all channels yet.")

# General buttons and short labels. Admin keyboards are excluded by recipient checks.
_BUTTON_TRANSLATIONS = {
    "ru": {
        "🛍 Buyumlar":"🛍 Предметы", "🖼 Profil fonlari":"🖼 Фоны профиля",
        "⬅️ Do‘kon bo‘limlari":"⬅️ Разделы магазина", "🛍 Yangi fon olish":"🛍 Новый фон",
        "👤 Fonlarim":"👤 Мои фоны", "🔕 Fonlarni o‘chirish":"🔕 Отключить фоны",
        "🛒 Xarid qilish":"🛒 Купить", "⬅️ Buyumlar ro‘yxati":"⬅️ Список предметов",
        "✅ Qabul qilish":"✅ Принять", "❌ Rad etish":"❌ Отклонить",
        "⚔️ Hujum":"⚔️ Атака", "🛡 Himoya":"🛡 Защита", "✨ Maxsus":"✨ Особый",
        "🚪 Klandan chiqish":"🚪 Покинуть клан", "✅ Yoqish":"✅ Включить", "🗑 O‘chirish":"🗑 Удалить",
        "🛍 Sotib olish":"🛍 Купить", "🔄 Obunani tekshirish":"🔄 Проверить подписку",
        "✅ Tasdiqlash":"✅ Подтвердить", "❌ Kerakmas":"❌ Отмена",
    },
    "en": {
        "🛍 Buyumlar":"🛍 Items", "🖼 Profil fonlari":"🖼 Profile backgrounds",
        "⬅️ Do‘kon bo‘limlari":"⬅️ Shop sections", "🛍 Yangi fon olish":"🛍 Get a background",
        "👤 Fonlarim":"👤 My backgrounds", "🔕 Fonlarni o‘chirish":"🔕 Disable backgrounds",
        "🛒 Xarid qilish":"🛒 Purchase", "⬅️ Buyumlar ro‘yxati":"⬅️ Item list",
        "✅ Qabul qilish":"✅ Accept", "❌ Rad etish":"❌ Decline",
        "⚔️ Hujum":"⚔️ Attack", "🛡 Himoya":"🛡 Defend", "✨ Maxsus":"✨ Special",
        "🚪 Klandan chiqish":"🚪 Leave clan", "✅ Yoqish":"✅ Enable", "🗑 O‘chirish":"🗑 Delete",
        "🛍 Sotib olish":"🛍 Purchase", "🔄 Obunani tekshirish":"🔄 Check subscription",
        "✅ Tasdiqlash":"✅ Confirm", "❌ Kerakmas":"❌ Cancel",
    },
}

# Additional messages used by mini-games, crates, transfers and user prompts.
_add_translation("⌛ Bu event tugagan.", "⌛ Это событие завершилось.", "⌛ This event has ended.")
_add_translation("Sandiq topilmadi.", "Сундук не найден.", "Crate not found.")
_add_translation("❌ Bu sandiqni boshqa o‘yinchi allaqachon ochgan.", "❌ Этот сундук уже открыл другой игрок.", "❌ Another player has already opened this crate.")
_add_translation("⏳ Keyingi sandiqni ochish uchun ", "⏳ Чтобы открыть следующий сундук, подождите ", "⏳ Wait ")
_add_translation(" soniya kuting.", " секунд.", " seconds before opening the next crate.")
_add_translation("🎁 <b>QISHKI SANDIQ EVENTI</b>", "🎁 <b>ЗИМНЕЕ СОБЫТИЕ С СУНДУКАМИ</b>", "🎁 <b>WINTER CRATE EVENT</b>")
_add_translation("⏳ Qolgan vaqt:", "⏳ Осталось времени:", "⏳ Time left:")
_add_translation("🏁 <b>Event tugadi!</b>", "🏁 <b>Событие завершено!</b>", "🏁 <b>Event ended!</b>")
_add_translation("📦 Ochilgan sandiqlar:", "📦 Открыто сундуков:", "📦 Crates opened:")
_add_translation("-sandiq:", "-й сундук:", " crate:")
_add_translation(" yopiq", " закрыт", " closed")
_add_translation(" ochilmay qoldi", " не был открыт", " was not opened")
_add_translation("ℹ️ Har sandiqni faqat bitta o‘yinchi ocha oladi. Keyingi sandiqni ochish uchun 6 soniya kuting.", "ℹ️ Каждый сундук может открыть только один игрок. Перед открытием следующего подождите 6 секунд.", "ℹ️ Each crate can be opened by only one player. Wait 6 seconds before opening the next crate.")
_add_translation("❌ Bu so‘rov faol emas.", "❌ Этот запрос больше не активен.", "❌ This request is no longer active.")
_add_translation("❌ Faqat o‘tkazma yuboruvchisi tasdiqlashi mumkin.", "❌ Подтвердить перевод может только его отправитель.", "❌ Only the sender can confirm this transfer.")
_add_translation("❌ Tasdiqlash vaqti tugagan.", "❌ Время подтверждения истекло.", "❌ The confirmation period has expired.")
_add_translation("O‘tkazma bekor qilindi.", "Перевод отменён.", "Transfer cancelled.")
_add_translation("❎ Balans o‘tkazmasi bekor qilindi.", "❎ Перевод баланса отменён.", "❎ Balance transfer cancelled.")
_add_translation("O‘tkazma tekshirilmoqda...", "Проверяем перевод...", "Checking the transfer...")
_add_translation("❌ @", "❌ Пользователь @", "❌ User @")
_add_translation(" foydalanuvchisi bot bazasida topilmadi.", " не найден в базе бота.", " was not found in the bot database.")
_add_translation("❌ Balans berish uchun foydalanuvchi xabariga reply qiling yoki", "❌ Чтобы перевести баланс, ответьте на сообщение пользователя или отправьте", "❌ To transfer balance, reply to a user's message or send")
_add_translation("❌ Bu buyum inventaringizda yo‘q.", "❌ Этого предмета нет в вашем инвентаре.", "❌ You do not have this item in your inventory.")
_add_translation("🧤 Perchatka kunlik 10 000 balans limitidan oshgan o‘tkazmada avtomatik ishlatiladi.", "🧤 Перчатка автоматически используется для переводов сверх дневного лимита 10 000.", "🧤 The glove is automatically used for transfers above the daily 10,000 balance limit.")
_add_translation("✨ ", "✨ ", "✨ ")
_add_translation(" profilingizga bezak sifatida o‘rnatildi. Buyum inventarda qoladi.", " установлено в профиле как украшение. Предмет останется в инвентаре.", " was equipped as a profile cosmetic. The item remains in your inventory.")
_add_translation("✅ ", "✅ ", "✅ ")
_add_translation(" ishlatildi. Keyingi PvP duelingizga <b>+ kuch</b> qo‘shildi.", " использован. В следующей PvP-дуэли вы получите <b>+силу</b>.", " used. You gain <b>+power</b> in your next PvP duel.")
_add_translation("Format: <code>/use ITEM_ID</code> yoki <code>use buyum nomi</code>", "Формат: <code>/use ITEM_ID</code> или <code>use item name</code>", "Format: <code>/use ITEM_ID</code> or <code>use item name</code>")
_add_translation("Bir nechta buyum topildi. Aniq ID raqamini yozing.", "Найдено несколько предметов. Укажите точный ID.", "Several items were found. Enter the exact ID.")
_add_translation("❌ Kunlik o‘tkazma limiti", "❌ Дневной лимит переводов", "❌ Daily transfer limit")
_add_translation(" tugadi!", " исчерпан!", " has been reached!")
_add_translation("Undan ko‘p o‘tkazish uchun do‘kondan", "Чтобы перевести больше, купите в магазине", "To transfer more, buy from the shop")
_add_translation(" sotib oling.", ".", ".")
_add_translation("❌ Promo-kod yaroqsiz yoki ishlatish soni tugagan.", "❌ Промокод недействителен или лимит использований исчерпан.", "❌ Promo code is invalid or its usage limit has been reached.")
_add_translation("🎉 Promo qabul qilindi! +", "🎉 Промокод принят! +", "🎉 Promo code accepted! +")
_add_translation("🎰 <b>HREKO CASIC · BANDIT</b>", "🎰 <b>HREKO CASIC · БАНДИТ</b>", "🎰 <b>HREKO CASIC · BANDIT</b>")
_add_translation("🎡 <b>HREKO RULETKA</b>", "🎡 <b>HREKO РУЛЕТКА</b>", "🎡 <b>HREKO ROULETTE</b>")
_add_translation("🎡 <b>HREKO RULETKA (SHARCHA AYLANMASI)</b>", "🎡 <b>HREKO РУЛЕТКА (ВРАЩЕНИЕ ШАРИКА)</b>", "🎡 <b>HREKO ROULETTE (BALL SPIN)</b>")
_add_translation("🎡 <b>HREKO RULETKA NATIJASI</b>", "🎡 <b>РЕЗУЛЬТАТ РУЛЕТКИ HREKO</b>", "🎡 <b>HREKO ROULETTE RESULT</b>")
_add_translation("Natija tayyorlanmoqda...", "Подготавливаем результат...", "Preparing the result...")
_add_translation("🎉 Sharcha <b>", "🎉 Шарик остановился на <b>", "🎉 The ball stopped on <b>")
_add_translation("</b> da to‘xtadi! <b>+", "</b>! Начислено <b>+", "</b>! <b>+ ")
_add_translation(" qo‘shildi.", " добавлено.", " added.")
_add_translation("⚫ Sharcha <b>", "⚫ Шарик остановился на <b>", "⚫ The ball stopped on <b>")
_add_translation("</b> da to‘xtadi! Tikilgan <b>-", "</b>! Ставка <b>-", "</b>! Your stake <b>-")
_add_translation("</b> qaytarilmaydi.", "</b> не возвращается.", "</b> is not returned.")
_add_translation("💥 Sharcha <b>", "💥 Шарик остановился на <b>", "💥 The ball stopped on <b>")
_add_translation("</b> da to‘xtadi! Balansdan <b>-", "</b>! С баланса списано <b>-", "</b>! Deducted from balance: <b>-")
_add_translation(" ayirildi (minimal balans 0).", " (минимальный баланс — 0).", " (minimum balance is 0).")
_add_translation("⚪ To‘xtagan sektor:", "⚪ Сектор остановки:", "⚪ Stopped sector:")
_add_translation("💰 Tikilgan summa:", "💰 Сумма ставки:", "💰 Wager amount:")
_add_translation("🎉 <b>", "🎉 <b>", "🎉 <b>")
_add_translation("Yutqazdingiz —", "Вы проиграли —", "You lost —")
_add_translation(" balansdan ayirildi va qaytarib berilmaydi.", " списано с баланса и не возвращается.", " was deducted from your balance and will not be returned.")
_add_translation("📉 Balansdan <b>-", "📉 С баланса списано <b>-", "📉 Deducted from balance: <b>-")
_add_translation(" ayirildi (0 dan pastga tushmaydi).", " (баланс не может быть ниже нуля).", " (balance cannot fall below zero).")
_add_translation(" Inventaringizga 1 ta suyak qo‘shildi.", " В ваш инвентарь добавлена 1 кость.", " 1 bone was added to your inventory.")
_add_translation("🦴 <b>3 ta suyak!</b>", "🦴 <b>3 кости!</b>", "🦴 <b>3 bones!</b>")
_add_translation("🦴 Suyak chiqdi —", "🦴 Выпала кость —", "🦴 A bone appeared —")
_add_translation("💥 Yutqazdingiz —", "💥 Вы проиграли —", "💥 You lost —")
_add_translation("Bugungi urinishlar tugadi.", "Попытки на сегодня закончились.", "Today's attempts are used up.")
_add_translation("⏳ ", "⏳ ", "⏳ ")
_add_translation(" soniya kuting.", " секунд.", " seconds.")
_add_translation("Miqdor 1 dan ", "Сумма должна быть от 1 до ", "Amount must be between 1 and ")
_add_translation(" gacha bo‘lsin.", ".", ".")
_add_translation("Qiymat 1 dan ", "Значение должно быть от 1 до ", "Value must be between 1 and ")
_add_translation("⚽ FUTBOL", "⚽ ФУТБОЛ", "⚽ FOOTBALL")
_add_translation("🏀 BASKETBOL", "🏀 БАСКЕТБОЛ", "🏀 BASKETBALL")
_add_translation("🎯 DART", "🎯 ДАРТС", "🎯 DARTS")
_add_translation("🎳 BOULING", "🎳 БОУЛИНГ", "🎳 BOWLING")
_add_translation(" TIKILDI</b>", " СТАВКА</b>", " WAGERED</b>")
_add_translation("Natija: <b>", "Результат: <b>", "Result: <b>")
_add_translation("Tikilgan miqdor:", "Сумма ставки:", "Wager:")
_add_translation("Miqdorni kiriting:", "Введите сумму:", "Enter the amount:")
_add_translation("🎁 Kunlik sovg‘a qutisini ochish uchun bonus kanaliga obuna bo‘ling:", "🎁 Подпишитесь на бонусный канал, чтобы открыть ежедневный подарочный сундук:", "🎁 Subscribe to the bonus channel to open the daily gift crate:")
_add_translation("🎁 Kunlik sovg‘a admin tomonidan vaqtincha yopilgan.", "🎁 Ежедневный подарок временно отключён администратором.", "🎁 The daily gift is temporarily disabled by the admin.")
_add_translation("🎰 Qo‘shimcha Bandit belgilari hali qo‘shilmagan.", "🎰 Дополнительные символы Бандита пока не добавлены.", "🎰 No extra Bandit symbols have been added yet.")
_add_translation("🧩 Qo‘shimcha o‘yinlar hali qo‘shilmagan.", "🧩 Дополнительные игры пока не добавлены.", "🧩 No extra games have been added yet.")
_add_translation("✅ ", "✅ ", "✅ ")
_add_translation(" inventaringizga qo‘shildi!", " добавлено в ваш инвентарь!", " was added to your inventory!")
_add_translation("Bu o‘yin topilmadi yoki admin uni o‘chirgan.", "Игра не найдена или отключена администратором.", "This game was not found or has been disabled by the admin.")
_add_translation("Anonim o‘yinchi profilini aniqlab bo‘lmadi.", "Не удалось определить профиль анонимного игрока.", "Could not identify the anonymous player's profile.")
_add_translation("Shaxsiy bot chatida esa bemalol o‘ynash mumkin.", "В личном чате с ботом можно играть без ограничений.", "You can play freely in a private chat with the bot.")
_add_translation(" shu o‘yinni tugatmaguncha guruhda <b>", " не завершит эту игру, повторный запуск в группе <b>", " finishes this game, it cannot be started again in the group: <b>")
_add_translation("</b> qayta boshlanmaydi.\n", "</b>\n", "</b>\n")
_add_translation("🔒 Botdan foydalanish uchun admin belgilagan kanallarga obuna bo‘ling.", "🔒 Чтобы пользоваться ботом, подпишитесь на каналы, указанные администратором.", "🔒 Subscribe to the channels selected by the admin to use the bot.")
_add_translation("Guruh egasi profilini aniqlab bo‘lmadi.", "Не удалось определить профиль владельца группы.", "Could not identify the group owner's profile.")
_add_translation("❌ Miqdor va foydalanish soni 1 dan katta bo‘lsin.", "❌ Количество и число использований должны быть больше 1.", "❌ The amount and usage count must be greater than 1.")
_add_translation("❌ Rasm yuborilmadi. Buyum uchun rasm yuboring.", "❌ Изображение не отправлено. Отправьте изображение предмета.", "❌ No image was sent. Send an image for the item.")
_add_translation("❌ Bo‘sh qiymat yuborildi.", "❌ Отправлено пустое значение.", "❌ An empty value was sent.")
_add_translation("❌ Noto‘g‘ri amal.", "❌ Неверное действие.", "❌ Invalid action.")
_add_translation("Noma’lum amal.", "Неизвестное действие.", "Unknown action.")
_add_translation("Saqlandi!", "Сохранено!", "Saved!")
_add_translation("Fon xarid qilindi!", "Фон куплен!", "Background purchased!")
_add_translation("Xarid qilindi!", "Покупка выполнена!", "Purchased!")
_add_translation("Ruxsat yo‘q.", "Нет доступа.", "Access denied.")
_add_translation("Noto‘g‘ri til tanlandi.", "Выбран неверный язык.", "Invalid language selected.")
_add_translation("Language saved", "Язык сохранён", "Language saved")
_add_translation("Bu fon sizning kolleksiyangizda yo‘q.", "Этого фона нет в вашей коллекции.", "This background is not in your collection.")
_add_translation("Fon topilmadi yoki vaqtincha o‘chirilgan.", "Фон не найден или временно отключён.", "Background not found or temporarily disabled.")
_add_translation("Bu fon sizda allaqachon bor.", "Этот фон у вас уже есть.", "You already own this background.")
_add_translation("Balans yetarli emas. Kerak:", "Недостаточно средств. Требуется:", "Insufficient balance. Required:")
_add_translation(" fonini xarid qildingiz. Uni /fonlarim orqali profilingizga o‘rnating.", " — фон куплен. Установите его в профиле командой /fonlarim.", " background purchased. Equip it in your profile using /fonlarim.")
_add_translation("profilingizga o‘rnatildi.", "установлено в вашем профиле.", "was equipped on your profile.")
_add_translation("🔕 Profil foningiz o‘chirildi. Standart qishki fon ishlatiladi.", "🔕 Фон профиля отключён. Будет использоваться стандартный зимний фон.", "🔕 Your profile background is disabled. The default winter background will be used.")
_add_translation("🗑 Fon kolleksiyangizdan o‘chirildi. Xarid uchun balans qaytarilmaydi.", "🗑 Фон удалён из вашей коллекции. Средства за покупку не возвращаются.", "🗑 Background removed from your collection. The purchase balance will not be refunded.")
_add_translation("🎉 Promo qabul qilindi! +", "🎉 Промокод принят! +", "🎉 Promo code accepted! +")
_add_translation("To‘lov ID sini admin bilan ulashing.", "Поделитесь ID платежа с администратором.", "Share the payment ID with an admin.")
_add_translation("Rasm admin tomonidan hali biriktirilmagan.", "Администратор ещё не прикрепил изображение.", "The admin has not attached an image yet.")

_add_translation("Hreko Casic qo‘llab-quvvatlash", "Поддержка Hreko Casic", "Support Hreko Casic")
_add_translation("Aniq bonus: ", "Точный бонус: ", "Exact bonus: ")
_add_translation("To‘lov ma’lumotlari mos kelmadi. Qayta urinib ko‘ring.", "Данные платежа не совпадают. Попробуйте ещё раз.", "Payment details did not match. Please try again.")
_add_translation("🛠 Botda texnik ishlar ketmoqda. Keyinroq urinib ko‘ring.", "🛠 В боте ведутся технические работы. Попробуйте позже.", "🛠 The bot is undergoing maintenance. Please try again later.")
_add_translation("❌ Foydalanuvchi topilmadi.", "❌ Пользователь не найден.", "❌ User not found.")
_add_translation("❌ E’lon topilmadi yoki sotib bo‘lingan.", "❌ Объявление не найдено или уже куплено.", "❌ Listing not found or already purchased.")
_add_translation("❌ O‘zingizning e’loningizni sotib ololmaysiz.", "❌ Нельзя покупать собственное объявление.", "❌ You cannot buy your own listing.")
_add_translation("❌ Balans yetarli emas.", "❌ Недостаточно средств.", "❌ Insufficient balance.")
_add_translation("✅ Bu to‘lov avval hisobga olingan.", "✅ Этот платёж уже был учтён.", "✅ This payment has already been processed.")
_add_translation("Sotuvda buyum yo‘q.", "Нет предметов на продаже.", "No items are currently listed for sale.")
_add_translation("✅ ", "✅ ", "✅ ")
_add_translation(" bozorga qo‘yildi. E’lon ID:", " выставлен на рынок. ID объявления:", " listed on the market. Listing ID:")
_add_translation("❌ Miqdor 1 dan katta bo‘lsin.", "❌ Сумма должна быть больше 1.", "❌ The amount must be greater than 1.")
_add_translation("❌ Miqdor va foydalanish soni 1 dan katta bo‘lsin.", "❌ Сумма и количество использований должны быть больше 1.", "❌ The amount and number of uses must be greater than 1.")
_add_translation("❌ O‘yin animatsiyasini yuborib bo‘lmadi.", "❌ Не удалось отправить анимацию игры.", "❌ Could not send the game animation.")
_add_translation("Miqdorni kiriting: <code>", "Введите сумму: <code>", "Enter an amount: <code>")
_add_translation("</code>", "</code>", "</code>")
_add_translation("🎟 Promo-kodni kiriting:", "🎟 Введите промокод:", "🎟 Enter the promo code:")
_add_translation("Format: <code>/sell ITEM_ID MIQDOR NARX</code>", "Формат: <code>/sell ITEM_ID QUANTITY PRICE</code>", "Format: <code>/sell ITEM_ID QUANTITY PRICE</code>")
_add_translation("Format: <code>/buy LISTING_ID</code>", "Формат: <code>/buy LISTING_ID</code>", "Format: <code>/buy LISTING_ID</code>")
_add_translation("Format: <code>/promo KOD</code>", "Формат: <code>/promo CODE</code>", "Format: <code>/promo CODE</code>")
_add_translation("⛔ Bu bo‘lim faqat adminlar uchun.", "⛔ Этот раздел доступен только администраторам.", "⛔ This section is for admins only.")
_add_translation("⛔ Bu buyruq faqat bot adminlari uchun.", "⛔ Эта команда доступна только администраторам бота.", "⛔ This command is for bot admins only.")
_add_translation("⛔ Eventlarni faqat guruh adminlari yoqib/o‘chira oladi.", "⛔ Только администраторы группы могут включать и отключать события.", "⛔ Only group admins can enable or disable events.")
_add_translation("❌ Miqdor 1 dan katta bo‘lsin.", "❌ Сумма должна быть больше 1.", "❌ The amount must be greater than 1.")

_add_translation("✅ Siz <b>", "✅ Вы вступили в клан <b>", "✅ You joined clan <b>")
_add_translation("</b> klaniga qo‘shildingiz (", "</b> (уровень ", "</b> (level ")
_add_translation("-daraja).", "-й уровень).", ").")
_add_translation(" klani yaratildi! ID: <code>", " создан! ID: <code>", " created! ID: <code>")
_add_translation("</code> · 1-daraja.", "</code> · уровень 1.", "</code> · level 1.")
_add_translation("❌ Format: <code>/klan_kir ID_YOKI_NOMI</code>", "❌ Формат: <code>/klan_kir ID_OR_NAME</code>", "❌ Format: <code>/klan_kir ID_OR_NAME</code>")
_add_translation("Bu so‘rov faol emas.", "Этот запрос больше не активен.", "This request is no longer active.")
_add_translation("Faqat o‘tkazma yuboruvchisi tasdiqlashi mumkin.", "Подтвердить перевод может только его отправитель.", "Only the transfer sender can confirm it.")
_add_translation("Tasdiqlash vaqti tugagan.", "Время подтверждения истекло.", "The confirmation period has expired.")
_add_translation("Duel rad etildi.", "Дуэль отклонена.", "Duel declined.")
_add_translation("Siz bu duel ishtirokchisi emassiz.", "Вы не участвуете в этой дуэли.", "You are not a participant in this duel.")
_add_translation("Noto‘g‘ri miqdor.", "Неверная сумма.", "Invalid amount.")
_add_translation("Format: <code>bandit 1000</code>", "Формат: <code>bandit 1000</code>", "Format: <code>bandit 1000</code>")
_add_translation("Format: <code>ruletka 1000</code>", "Формат: <code>ruletka 1000</code>", "Format: <code>ruletka 1000</code>")
_add_translation("💠 Admin hisobingizni o‘zgartirdi: <b>", "💠 Администратор изменил ваш баланс на: <b>", "💠 An admin changed your balance by: <b>")
_add_translation("🧑 Ism: <b>", "🧑 Имя: <b>", "🧑 Name: <b>")
_add_translation("Qishki standart", "Стандартный зимний", "Default winter")
_add_translation("Qishki fon", "Зимний фон", "Winter background")
_add_translation("Yo‘q", "Нет", "None")
_add_translation("✅ Profil foningiz o‘rnatildi.", "✅ Фон профиля установлен.", "✅ Profile background equipped.")
_add_translation("Xarid uchun balans qaytarilmaydi.", "Средства за покупку не возвращаются.", "The purchase balance will not be refunded.")
_add_translation("Yutqazdingiz", "Вы проиграли", "You lost")
_add_translation("Siz hali hech qanday klanda emassiz.", "Вы пока не состоите ни в одном клане.", "You are not in a clan yet.")
_add_translation("🔄 Obunani tekshirish", "🔄 Проверить подписку", "🔄 Check subscription")
_add_translation(" ishlatildi. Keyingi PvP duelingizga <b>+", " использован. В следующей PvP-дуэли вы получите <b>+", " used. You will gain <b>+")
_add_translation(" kuch</b> qo‘shildi.", " силы</b>.", " power</b> in your next PvP duel.")
_add_translation("Noto‘g‘ri amal.", "Неверное действие.", "Invalid action.")
_add_translation("-daraja", "-й уровень", "-level")
_add_translation(" ta</b>", " участников</b>", " members</b>")
_add_translation(" (har darajada 2x)", " (каждый уровень в 2 раза дороже)", " (cost doubles each level)")
_add_translation("Fon xarid qilindi!", "Фон куплен!", "Background purchased!")
_add_translation("Bu fon sizda allaqachon bor.", "Этот фон у вас уже есть.", "You already own this background.")
_add_translation("❌ Miqdor 1 dan katta bo‘lsin.", "❌ Сумма должна быть больше 1.", "❌ The amount must be greater than 1.")
_add_translation("Format: <code>/klan_kir ID_YOKI_NOMI</code>", "Формат: <code>/clan_join ID_OR_NAME</code>", "Format: <code>/clan_join ID_OR_NAME</code>")
_add_translation("✅ Buyum qo‘shildi:", "✅ Предмет добавлен:", "✅ Item added:")
_add_translation("✅ Yangi Bandit belgisi qo‘shildi (ID: <code>", "✅ Добавлен новый символ Бандита (ID: <code>", "✅ New Bandit symbol added (ID: <code>")
_add_translation("❌ Belgilar ID raqamini yuboring.", "❌ Отправьте ID символа.", "❌ Send the symbol ID.")
_add_translation("❌ Faol Bandit belgisi topilmadi.", "❌ Активный символ Бандита не найден.", "❌ No active Bandit symbol found.")
_add_translation("❌ Buyum ID raqamini kiriting.", "❌ Введите ID предмета.", "❌ Enter the item ID.")
_add_translation("❌ Bunday ID li buyum topilmadi.", "❌ Предмет с таким ID не найден.", "❌ No item with that ID was found.")
_add_translation("❌ Noto‘g‘ri ma’lumot. STYLE ni tekshiring.", "❌ Неверные данные. Проверьте STYLE.", "❌ Invalid data. Check STYLE.")
_add_translation("❌ Parametrlar noto‘g‘ri.", "❌ Неверные параметры.", "❌ Invalid parameters.")
_add_translation("❌ Telegram ID raqamini kiriting.", "❌ Введите Telegram ID.", "❌ Enter the Telegram ID.")
_add_translation("❌ Salomlashuv matni 1500 belgidan oshmasin.", "❌ Текст приветствия не должен превышать 1500 символов.", "❌ The welcome text must not exceed 1,500 characters.")
_add_translation("❌ E’lon ID raqamini kiriting.", "❌ Введите ID объявления.", "❌ Enter the listing ID.")
_add_translation("❌ Faol e’lon topilmadi.", "❌ Активное объявление не найдено.", "❌ No active listing was found.")
_add_translation("e’lon bekor qilindi va buyum sotuvchiga qaytarildi.", "объявление отменено, а предмет возвращён продавцу.", "listing cancelled and the item returned to the seller.")
_add_translation("❌ Buyruqni bajarishda xato yuz berdi.", "❌ При выполнении команды произошла ошибка.", "❌ An error occurred while executing the command.")
_add_translation("Balans", "Баланс", "Balance")
_add_translation("Suyak", "Кость", "Bone")
_add_translation("Qo‘lqop (Perchatka)", "Перчатка", "Glove")
_add_translation("Kovboy shlyapasi", "Ковбойская шляпа", "Cowboy hat")
_add_translation("Omad tumori", "Амулет удачи", "Lucky amulet")
_add_translation("Kristall", "Кристалл", "Crystal")
_add_translation("Maxsus chipta", "Специальный билет", "Special ticket")
_add_translation("Oltin toj", "Золотая корона", "Golden crown")
_add_translation("Yorqin qanot", "Светящиеся крылья", "Glowing wings")
_add_translation("Keyingi PvP duel uchun +1 kuch beradi.", "Даёт +1 силу для следующей PvP-дуэли.", "Gives +1 power for your next PvP duel.")
_add_translation("Kunlik 10 000 balans limitidan oshgan o‘tkazmada avtomatik ishlatiladi.", "Автоматически используется при переводе сверх дневного лимита 10 000 баланса.", "Automatically used for transfers above the daily 10,000 balance limit.")
_add_translation("Profil bezagi; ishlatganda profilga o‘rnatiladi.", "Украшение профиля; при использовании устанавливается в профиль.", "Profile cosmetic; using it equips it on your profile.")
_add_translation("Keyingi PvP duel uchun +2 kuch beradi.", "Даёт +2 силы для следующей PvP-дуэли.", "Gives +2 power for your next PvP duel.")
_add_translation("Keyingi PvP duel uchun +3 kuch beradi.", "Даёт +3 силы для следующей PvP-дуэли.", "Gives +3 power for your next PvP duel.")
_add_translation("Profil bezagi va PvP uchun +1 doimiy kuch.", "Украшение профиля и постоянные +1 силы для PvP.", "Profile cosmetic and permanent +1 PvP power.")
_add_translation("Qorli o‘rmon", "Снежный лес", "Snowy forest")
_add_translation("Qor bosgan archa va muzli osmon", "Заснеженные ели и ледяное небо", "Snow-covered fir trees and an icy sky")
_add_translation("Yangi yil chiroqlari", "Новогодние огни", "New Year lights")
_add_translation("Rangli yangi yil chiroqlari", "Разноцветные новогодние огни", "Colorful New Year lights")
_add_translation("Muz qal’asi", "Ледяной замок", "Ice castle")
_add_translation("Moviy muz saroyi", "Голубой ледяной дворец", "Blue ice palace")
_add_translation("Muz ajdahosi", "Ледяной дракон", "Ice dragon")
_add_translation("Muzli ajdaho silueti", "Силуэт ледяного дракона", "Silhouette of an ice dragon")
_add_translation("Olov ajdahosi", "Огненный дракон", "Fire dragon")
_add_translation("Qorong‘i fondagi olov ajdahosi", "Огненный дракон на тёмном фоне", "A fire dragon against a dark background")
_add_translation("Anime qish", "Аниме-зима", "Anime winter")
_add_translation("Anime uslubidagi qish manzarasi", "Зимний пейзаж в стиле аниме", "Anime-style winter scenery")
_add_translation("Neon qor", "Неоновый снег", "Neon snow")
_add_translation("Neon rangli qor yog‘ishi", "Неоновый снегопад", "Neon-colored snowfall")
_add_translation("Muz galaktikasi", "Ледяная галактика", "Ice galaxy")
_add_translation("Yulduzli muz galaktikasi", "Звёздная ледяная галактика", "A starry ice galaxy")
_add_translation("Binafsha aurora", "Фиолетовая аврора", "Purple aurora")
_add_translation("Binafsha shimol yog‘dusi", "Фиолетовое северное сияние", "Purple northern lights")
_add_translation("Oltin bo‘ron", "Золотая буря", "Golden storm")
_add_translation("Oltin rangli qish bo‘roni", "Золотая зимняя буря", "Golden winter storm")
_add_translation("Rojdestvo shaharchasi", "Рождественский городок", "Christmas village")
_add_translation("Qorli bayram shaharchasi", "Праздничный заснеженный городок", "A snowy holiday village")
_add_translation("Qutb kechasi", "Полярная ночь", "Polar night")
_add_translation("Yulduzli qutb kechasi", "Звёздная полярная ночь", "Starry polar night")
_add_translation("Kristall vodiy", "Хрустальная долина", "Crystal valley")
_add_translation("Yaltiroq muz kristallari", "Сверкающие ледяные кристаллы", "Shimmering ice crystals")
_add_translation("Sakura qishi", "Зимняя сакура", "Winter sakura")
_add_translation("Qor bilan qoplangan sakura", "Сакура, покрытая снегом", "Snow-covered sakura")
_add_translation("Muz tog‘lari", "Ледяные горы", "Ice mountains")
_add_translation("Baland qorli tog‘lar", "Высокие заснеженные горы", "Tall snow-covered mountains")
_add_translation("Soyadagi ajdaho", "Дракон в тени", "Dragon in the shadows")
_add_translation("To‘q rangli ajdaho manzarasi", "Тёмный пейзаж с драконом", "A dark dragon landscape")
_add_translation("Moviy alanga", "Синее пламя", "Blue flame")
_add_translation("Moviy muz alangasi", "Синее ледяное пламя", "Blue ice flame")
_add_translation("Yulduzli tun", "Звёздная ночь", "Starry night")
_add_translation("Yulduzlar va mayin qor", "Звёзды и лёгкий снег", "Stars and gentle snowfall")
_add_translation("Qishki anime shahar", "Зимний аниме-город", "Winter anime city")
_add_translation("Anime uslubidagi tungi shahar", "Ночной город в стиле аниме", "Anime-style night city")
_add_translation("Afsonaviy ajdaho", "Легендарный дракон", "Legendary dragon")
_add_translation("Afsonaviy ajdaho va aurora", "Легендарный дракон и северное сияние", "Legendary dragon and aurora")
_add_translation("Aysberg bandargohi", "Порт среди айсбергов", "Iceberg harbor")
_add_translation("Muz tog‘lari orasidagi tungi bandargoh", "Ночной порт среди ледяных гор", "A night harbor among icy mountains")
_add_translation("Qorbobo vodiysi", "Долина Деда Мороза", "Santa's valley")
_add_translation("Qorbobo va qorli archalar", "Дед Мороз и заснеженные ели", "Santa and snow-covered fir trees")
_add_translation("Fonus bayrami", "Праздник фонарей", "Lantern festival")
_add_translation("Osmonda uchayotgan yorqin fonuslar", "Яркие фонари, летящие в небе", "Bright lanterns floating in the sky")
_add_translation("Vulqon va qor", "Вулкан и снег", "Volcano and snow")
_add_translation("Qor ostidagi olovli vulqon", "Огненный вулкан под снегом", "A fiery volcano beneath the snow")
_add_translation("Qishki standart", "Стандартный зимний", "Default winter")
_add_translation("Standart qishki fon ishlatiladi.", "Будет использоваться стандартный зимний фон.", "The default winter background will be used.")
_add_translation("Boshqa o‘yinchi", "Другой игрок", "Another player")
def _translate_user_text(value, user_id):
    if not isinstance(value, str) or not user_id:
        return value
    try:
        lang = user_language(int(user_id))
    except Exception:
        return value
    if lang == "uz":
        return value
    table = _TEXT_TRANSLATIONS.get(lang, {})
    # Longer phrases are substituted first so that labels are not partially rewritten.
    for source in sorted(table, key=len, reverse=True):
        if source in value:
            value = value.replace(source, table[source])
    return value

def _translate_user_markup(markup, user_id):
    if markup is None or not user_id:
        return markup
    try:
        lang = user_language(int(user_id))
    except Exception:
        return markup
    if lang == "uz":
        return markup
    translations = _BUTTON_TRANSLATIONS.get(lang, {})
    for attr in ("keyboard", "inline_keyboard"):
        rows = getattr(markup, attr, None)
        if rows:
            for row in rows:
                for button in row:
                    label = getattr(button, "text", None)
                    if isinstance(label, str):
                        button.text = translations.get(label, _translate_user_text(label, user_id))
    return markup

_CALLBACK_USER_IDS = {}
_PRECHECKOUT_USER_IDS = {}
_LOCALIZATION_CONTEXT = threading.local()

def _install_user_localization_wrappers():
    def wrap(method_name, text_positions=(), caption_kw=None, chat_position=0,
             callback_position=None, reply_message=False, markup_kw="reply_markup"):
        original = getattr(bot, method_name, None)
        if original is None or getattr(original, "_hreko_localized", False):
            return
        def localized(*args, **kwargs):
            user_id = None
            try:
                if callback_position is not None:
                    callback_id = str(args[callback_position] if len(args) > callback_position else kwargs.get("callback_query_id", ""))
                    user_id = _CALLBACK_USER_IDS.get(callback_id)
                elif reply_message and args:
                    user_id = int(args[0].from_user.id)
                else:
                    chat_id = args[chat_position] if len(args) > chat_position else kwargs.get("chat_id")
                    if chat_id is not None and int(chat_id) > 0:
                        user_id = int(chat_id)
                    else:
                        # In group chats, use the user who triggered the current update.
                        user_id = getattr(_LOCALIZATION_CONTEXT, "user_id", None)
                if user_id and is_admin(user_id):
                    user_id = None
            except Exception:
                user_id = None
            if user_id:
                args = list(args)
                for pos in text_positions:
                    if len(args) > pos:
                        args[pos] = _translate_user_text(args[pos], user_id)
                if caption_kw and caption_kw in kwargs:
                    kwargs[caption_kw] = _translate_user_text(kwargs[caption_kw], user_id)
                if markup_kw and markup_kw in kwargs:
                    kwargs[markup_kw] = _translate_user_markup(kwargs[markup_kw], user_id)
                args = tuple(args)
            return original(*args, **kwargs)
        localized._hreko_localized = True
        setattr(bot, method_name, localized)

    wrap("send_message", text_positions=(1,), chat_position=0)
    wrap("send_photo", caption_kw="caption", chat_position=0)
    wrap("send_animation", caption_kw="caption", chat_position=0)
    wrap("send_video", caption_kw="caption", chat_position=0)
    # Invoice title/description are keyword-only in the bot's current call site.
    original_invoice = getattr(bot, "send_invoice", None)
    if original_invoice is not None and not getattr(original_invoice, "_hreko_localized", False):
        def localized_invoice(*args, **kwargs):
            try:
                chat_id = args[0] if args else kwargs.get("chat_id")
                user_id = int(chat_id) if chat_id is not None and int(chat_id) > 0 else None
                if user_id and is_admin(user_id):
                    user_id = None
            except Exception:
                user_id = None
            if user_id:
                for key in ("title", "description"):
                    if key in kwargs:
                        kwargs[key] = _translate_user_text(kwargs[key], user_id)
            return original_invoice(*args, **kwargs)
        localized_invoice._hreko_localized = True
        bot.send_invoice = localized_invoice
    wrap("edit_message_text", text_positions=(0,), chat_position=1)
    wrap("edit_message_caption", caption_kw="caption", chat_position=1)
    wrap("reply_to", text_positions=(1,), reply_message=True)
    wrap("answer_callback_query", text_positions=(1,), callback_position=0, markup_kw=None)
    original_precheckout = getattr(bot, "answer_pre_checkout_query", None)
    if original_precheckout is not None and not getattr(original_precheckout, "_hreko_localized", False):
        def localized_precheckout(*args, **kwargs):
            query_id = str(args[0] if args else kwargs.get("pre_checkout_query_id", ""))
            user_id = _PRECHECKOUT_USER_IDS.get(query_id)
            if user_id and not is_admin(user_id) and "error_message" in kwargs:
                kwargs["error_message"] = _translate_user_text(kwargs["error_message"], user_id)
            return original_precheckout(*args, **kwargs)
        localized_precheckout._hreko_localized = True
        bot.answer_pre_checkout_query = localized_precheckout

_install_user_localization_wrappers()


_CHAT_OWNER_CACHE = {}
_CHAT_OWNER_LOCK = threading.Lock()
_ANONYMOUS_SENDER_IDS = {1087968824}

def chat_owner_user(chat_id):
    """Resolve anonymous group/channel posts to the chat creator's Telegram profile."""
    chat_id = int(chat_id)
    now = int(time.time())
    with _CHAT_OWNER_LOCK:
        hit = _CHAT_OWNER_CACHE.get(chat_id)
        if hit and now - hit[0] < 3600:
            return hit[1]
    try:
        admins = bot.get_chat_administrators(chat_id)
        creator = next((m.user for m in admins if getattr(m, "status", "") == "creator"), None)
        if creator is None:
            return None
        proxy = SimpleNamespace(
            id=int(creator.id), username=getattr(creator, "username", None) or "",
            first_name=getattr(creator, "first_name", None) or "Guruh egasi", is_bot=False,
        )
        with db() as c:
            c.execute(
                "INSERT INTO chat_profile_owners(chat_id,owner_id,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(chat_id) DO UPDATE SET owner_id=excluded.owner_id,updated_at=excluded.updated_at",
                (chat_id, proxy.id, now),
            )
        with _CHAT_OWNER_LOCK:
            _CHAT_OWNER_CACHE[chat_id] = (now, proxy)
        return proxy
    except Exception:
        log.info("Anonim chat egasini aniqlab bo'lmadi: %s", chat_id)
        return None

def message_with_profile_owner(message):
    """Copy a Telegram message wrapper with a real profile owner for anonymous posts."""
    user = getattr(message, "from_user", None)
    sender_chat = getattr(message, "sender_chat", None)
    chat_type = getattr(getattr(message, "chat", None), "type", "")
    anonymous = (
        (sender_chat is not None and (user is None or getattr(user, "is_bot", False)
         or int(getattr(user, "id", 0) or 0) in _ANONYMOUS_SENDER_IDS))
        or (chat_type == "channel" and user is None)
    )
    if not anonymous:
        return message
    source_chat_id = int(getattr(sender_chat, "id", None) or message.chat.id)
    owner = chat_owner_user(source_chat_id)
    if owner is None:
        return None
    try:
        payload = dict(message.__dict__)
    except Exception:
        payload = {}
    payload["from_user"] = owner
    return SimpleNamespace(**payload)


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


def apply_start_referral(invitee_id, payload):
    """Credit the inviter once when a genuinely new user joins through /start ref_ID."""
    match = re.fullmatch(r"ref_(\d+)", (payload or "").strip())
    if not match:
        return False
    inviter_id = int(match.group(1))
    if inviter_id <= 0 or inviter_id == int(invitee_id):
        return False
    try:
        reward = max(0, min(1_000_000_000, int(get_setting("referral_reward", "50000"))))
    except (TypeError, ValueError):
        reward = 50_000
    if reward <= 0:
        return False
    now = datetime.now().isoformat(timespec="seconds")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        inviter = c.execute("SELECT user_id FROM users WHERE user_id=?", (inviter_id,)).fetchone()
        invitee = c.execute("SELECT referred_by FROM users WHERE user_id=?", (invitee_id,)).fetchone()
        if not inviter or not invitee or invitee["referred_by"] is not None:
            return False
        try:
            c.execute(
                "INSERT INTO referrals(invitee_id,inviter_id,reward,created_at) VALUES(?,?,?,?)",
                (invitee_id, inviter_id, reward, now),
            )
        except sqlite3.IntegrityError:
            return False
        c.execute("UPDATE users SET referred_by=? WHERE user_id=?", (inviter_id, invitee_id))
        c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (reward, inviter_id))
        c.execute(
            "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
            (inviter_id, reward, f"Referal mukofoti: {invitee_id}", now),
        )
    try:
        bot.send_message(inviter_id, f"🎉 Do‘stingiz taklif havolasi orqali qo‘shildi! +<b>{fmt(reward)}</b> {safe(bal_name())} referal mukofoti berildi.")
    except Exception:
        pass
    return True

def show_referral(chat_id, uid):
    try:
        me = bot.get_me()
        username = getattr(me, "username", "") or ""
    except Exception:
        username = ""
    if not username:
        return bot.send_message(chat_id, "Referal havolasini olish uchun bot username sozlangan bo‘lishi kerak.")
    with db() as c:
        row = c.execute(
            "SELECT COUNT(*) AS total,COALESCE(SUM(reward),0) AS earned FROM referrals WHERE inviter_id=?",
            (uid,),
        ).fetchone()
    reward = max(0, int(get_setting("referral_reward", "50000") or 0))
    link = f"https://t.me/{username}?start=ref_{uid}"
    bot.send_message(
        chat_id,
        "👥 <b>REFERAL DASTURI · WINTER SEASON 1.3</b>\n━━━━━━━━━━━━━━━━━━\n"
        f"🔗 Sizning havolangiz:\n<code>{link}</code>\n\n"
        f"👤 Taklif qilingan do‘stlar: <b>{row['total']}</b>\n"
        f"💠 Jami olingan mukofot: <b>{fmt(row['earned'])}</b> {safe(bal_name())}\n"
        f"🎁 Har bir yangi do‘st uchun: <b>{fmt(reward)}</b> {safe(bal_name())}\n\n"
        "Mukofot do‘st botga birinchi marta aynan sizning referal havolangiz orqali kirganda beriladi.",
        reply_markup=types.InlineKeyboardMarkup().add(
            types.InlineKeyboardButton("🔗 Havolani ulashish", url=f"https://t.me/share/url?url={link}")
        ),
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


def main_keyboard(user_id=None):
    lang = user_language(user_id) if user_id is not None else "uz"
    words = I18N[lang]
    k = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    k.row(reply_button(words["profile"]), reply_button(words["balance"]))
    k.row(reply_button(words["games"]), reply_button(words["duel"]))
    k.row(reply_button(words["daily"]), reply_button(words["loot"]))
    k.row(reply_button(words["inventory"]), reply_button(words["shop"]))
    k.row(reply_button(words["backgrounds"]), reply_button(words["market"]))
    k.row(reply_button(words["top"]), reply_button(words["stars"]))
    k.row(reply_button(words["ref"]), reply_button(words["promo"]))
    k.row(reply_button(words["help"]), reply_button(words["language_menu"]))
    return k


def games_menu_text():
    return (
        "❄️ <b>HREKO CASIC · QISHKI O‘YINLAR</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚔️ <b>PvP duel</b> — do‘stingiz bilan 1v1, kamida 1 soat, ko‘pi bilan 3 soat.\n"
        "• <code>/duel @username</code> — duelga chaqirish\n"
        "• Yoki foydalanuvchi xabariga javob qilib <code>/duel</code> yuboring.\n"
        "• Duel davomida 💰 garov qo‘shiladi: g‘olib bankni oladi, yutqazganning garovi qaytarilmaydi.\n"
        "• Garov kiritilmasa duel 1 soatda to‘xtaydi; har garov vaqtni +15 daqiqa uzaytiradi.\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🎁 Guruhlarda har 2 soatda sandiq eventi chiqadi (4 ta sandiq, 5 daqiqa).\n"
        "🎲 Har bir guruhda bir xil o‘yin navbat bilan ishlaydi; shaxsiy chatdagi o‘yinlar guruh blokirovkasiga kirmaydi."
    )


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
        inline_button("🖼 Buyum rasmi", "adm:itemphoto", "primary"),
        inline_button("👥 Referal mukofoti", "adm:referral", "success"),
    )
    k.row(
        inline_button("🎒 Buyum berish", "adm:grantitem", "success"),
        inline_button("🛒 Bozor nazorati", "adm:market", "primary"),
    )
    k.row(
        inline_button("↩️ Bozor qaytarish", "adm:cancelmarket", "danger"),
        inline_button("💳 Stars to‘lovlari", "adm:payments", "primary"),
    )
    k.row(
        inline_button("🎨 Fon qo‘shish", "adm:bg", "success"),
        inline_button("🖼 Fonlar ro‘yxati", "adm:backgrounds", "primary"),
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


def send_home(chat_id, first_name="do‘stim", user_id=None):
    if user_id is not None and user_language(user_id) != "uz":
        welcome = tr(user_id, "welcome", name=safe(first_name))
    else:
        welcome = get_setting("welcome", DEFAULT_SETTINGS["welcome"])
    welcome = welcome.replace("{name}", safe(first_name))
    if user_id is None or user_language(user_id) == "uz":
        if "WINTER" not in welcome.upper() and "QISH" not in welcome.upper():
            welcome = "❄️ <b>WINTER SEASON · v1.3</b> ☃️\n━━━━━━━━━━━━━━━━━━\n" + welcome
    try:
        animated = asset_path("ui", "welcome_animated.gif")
        banner = asset_path("ui", "welcome_banner.jpg")
        if os.path.isfile(animated) and len(welcome) <= 1024:
            with open(animated, "rb") as media:
                bot.send_animation(chat_id, media, caption=welcome, reply_markup=main_keyboard(user_id))
        elif os.path.isfile(banner) and len(welcome) <= 1024:
            with open(banner, "rb") as photo:
                bot.send_photo(chat_id, photo, caption=welcome, reply_markup=main_keyboard(user_id))
        else:
            bot.send_message(chat_id, welcome, reply_markup=main_keyboard(user_id))
    except apihelper.ApiTelegramException as exc:
        if "parse entities" not in str(exc).lower():
            # Agar banner yuborish Telegram cheklovi sababli ishlamasa, matn ko'rinishiga qaytamiz.
            log.warning("Welcome animatsiyasi/banner yuborilmadi; matnga o'tilmoqda: %s", exc)
            try:
                bot.send_message(chat_id, welcome, reply_markup=main_keyboard(user_id))
            except apihelper.ApiTelegramException as text_exc:
                if "parse entities" not in str(text_exc).lower():
                    raise
                bot.send_message(chat_id, welcome, parse_mode="", reply_markup=main_keyboard(user_id))
        else:
            # Admin yozgan salomlashuv matnida noto'g'ri HTML bo'lsa ham bot jim qolmasin.
            bot.send_message(chat_id, welcome, parse_mode="", reply_markup=main_keyboard(user_id))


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
        if channel.startswith("https://t.me/"):
            # Maxfiy taklif havolasi (+xxxx) orqali a'zolikni tekshirib bo'lmaydi;
            # aks holda barcha foydalanuvchilar bloklanib qolardi.
            log.warning("Taklif havolasi bo'yicha obunani tekshirib bo'lmaydi, o'tkazib yuborildi: %s", channel)
            continue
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
        return True
    except ValueError as exc:
        bot.reply_to(message, str(exc))
        return False


def forwarded_user(message):
    """Forward qilingan xabar egasi (eski forward_from va yangi forward_origin uchun)."""
    user = getattr(message, "forward_from", None)
    if user:
        return user
    origin = getattr(message, "forward_origin", None)
    if origin is not None and getattr(origin, "type", "") == "user":
        return getattr(origin, "sender_user", None)
    return None


def transfer_reply_user(message):
    replied = getattr(message, "reply_to_message", None)
    if replied is not None:
        target = getattr(replied, "from_user", None)
        if target and not getattr(target, "is_bot", False):
            return target
    target = forwarded_user(message)
    if target and not getattr(target, "is_bot", False):
        return target
    return None


def looks_like_transfer(message):
    text = (message.text or "").strip()
    if not text.startswith("+"):
        return False
    if re.fullmatch(r"\+\s*(\d+)", text) and transfer_reply_user(message):
        return True
    return bool(re.fullmatch(r"\+\s*(\d+)\s+@?([A-Za-z0-9_]{3,32})", text))


def request_transfer_confirmation(message, receiver_user, amount):
    sender_id = int(message.from_user.id)
    amount = int(amount)
    if amount < 1 or amount > 1_000_000_000_000:
        return bot.reply_to(message, "❌ O‘tkazma miqdori 1 dan 1 000 000 000 000 gacha bo‘lishi kerak.")
    if not receiver_user:
        return bot.reply_to(message, "❌ Qabul qiluvchi botda ro‘yxatdan o‘tmagan.")
    receiver_id = int(receiver_user["user_id"])
    if receiver_id == sender_id:
        return bot.reply_to(message, "❌ O‘zingizga balans o‘tkaza olmaysiz.")
    if get_user(receiver_id) is None:
        return bot.reply_to(message, "❌ Qabul qiluvchi botda /start yuborishi kerak.")
    with db() as c:
        cur = c.execute(
            "INSERT INTO pending_transfers(sender_id,receiver_id,chat_id,amount,status,expires_at,created_at) "
            "VALUES(?,?,?,?,'pending',?,?)",
            (sender_id, receiver_id, message.chat.id, amount, int(time.time()) + 180,
             datetime.now().isoformat(timespec="seconds")),
        )
        request_id = cur.lastrowid
    k = types.InlineKeyboardMarkup(row_width=2)
    k.row(
        inline_button("✅ Tasdiqlash", f"transferok:{request_id}", "success"),
        inline_button("❌ Kerakmas", f"transfercancel:{request_id}", "danger"),
    )
    bot.reply_to(
        message,
        f"💠 <b>BALANS O‘TKAZMASI</b>\nQabul qiluvchi: <b>{safe(receiver_user['first_name'])}</b>\n"
        f"Miqdor: <b>{fmt(amount)} {safe(bal_name())}</b>\n\nO‘tkazishni tasdiqlaysizmi? 3 daqiqada javob bering.",
        reply_markup=k,
    )


def handle_transfer_confirmation(call, request_id, approve):
    uid = int(call.from_user.id)
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        req = c.execute("SELECT * FROM pending_transfers WHERE request_id=?", (request_id,)).fetchone()
        if not req or req["status"] != "pending":
            return bot.answer_callback_query(call.id, "Bu so‘rov faol emas.", show_alert=True)
        if int(req["sender_id"]) != uid:
            return bot.answer_callback_query(call.id, "Faqat o‘tkazma yuboruvchisi tasdiqlashi mumkin.", show_alert=True)
        if int(req["expires_at"]) < now:
            c.execute("UPDATE pending_transfers SET status='expired' WHERE request_id=?", (request_id,))
            return bot.answer_callback_query(call.id, "Tasdiqlash vaqti tugagan.", show_alert=True)
        if not approve:
            c.execute("UPDATE pending_transfers SET status='cancelled' WHERE request_id=?", (request_id,))
            bot.answer_callback_query(call.id, "O‘tkazma bekor qilindi.")
            try:
                bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
            except Exception:
                pass
            return bot.send_message(call.message.chat.id, "❎ Balans o‘tkazmasi bekor qilindi.")
        c.execute("UPDATE pending_transfers SET status='processing' WHERE request_id=?", (request_id,))
    bot.answer_callback_query(call.id, "O‘tkazma tekshirilmoqda...")
    receiver = get_user(int(req["receiver_id"]))
    proxy_message = callback_actor_message(call)
    ok = transfer_balance(proxy_message, receiver, int(req["amount"]))
    with db() as c:
        c.execute(
            "UPDATE pending_transfers SET status=? WHERE request_id=? AND status='processing'",
            ("completed" if ok else "failed", request_id),
        )
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    return ok


def try_handle_transfer_message(message):
    """Create a confirmation request for `+amount` replies or `+amount @username`."""
    text = (message.text or "").strip()
    if not text.startswith("+"):
        return False
    match = re.fullmatch(r"\+\s*(\d+)(?:\s+@([A-Za-z0-9_]{3,32}))?", text)
    if not match:
        return False
    amount = int(match.group(1))
    username = match.group(2)
    target_user = None
    if username:
        target_user = get_user_by_username(username)
        if not target_user:
            bot.reply_to(message, f"❌ @{safe(username)} foydalanuvchisi bot bazasida topilmadi.")
            return True
    else:
        target = transfer_reply_user(message)
        if not target:
            bot.reply_to(message, "❌ Balans berish uchun foydalanuvchi xabariga reply qiling yoki <code>+500 @username</code> yozing.")
            return True
        if getattr(target, "is_bot", False):
            bot.reply_to(message, "❌ Botga balans o‘tkazib bo‘lmaydi.")
            return True
        ensure_user(target)
        target_user = get_user(target.id)
    request_transfer_confirmation(message, target_user, amount)
    return True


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
    clean = "".join(
        ch for ch in str(text or "")
        if (ord(ch) < 0x2000 or ch in "‘’ʻʼ") and ch.isprintable()
    ).strip()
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


PROFILE_PALETTES = {
    "winter": ((7, 22, 48), (30, 92, 130), (160, 225, 255)),
    "forest": ((4, 24, 35), (20, 85, 88), (160, 240, 220)),
    "lights": ((25, 12, 42), (55, 38, 100), (255, 210, 115)),
    "castle": ((8, 28, 65), (45, 92, 150), (190, 235, 255)),
    "dragon": ((5, 15, 48), (25, 65, 120), (115, 220, 255)),
    "fire": ((38, 10, 24), (115, 34, 42), (255, 175, 90)),
    "anime": ((24, 26, 68), (82, 92, 145), (255, 205, 230)),
    "neon": ((8, 14, 45), (18, 65, 104), (75, 245, 240)),
    "galaxy": ((12, 8, 40), (45, 25, 100), (205, 180, 255)),
    "aurora": ((6, 25, 47), (35, 95, 105), (150, 255, 220)),
    "gold": ((30, 19, 35), (105, 65, 55), (255, 215, 105)),
    "village": ((15, 27, 55), (65, 70, 115), (255, 220, 160)),
    "night": ((3, 10, 31), (23, 45, 83), (205, 220, 255)),
    "crystal": ((7, 27, 60), (35, 105, 145), (180, 245, 255)),
    "sakura": ((35, 19, 53), (95, 65, 112), (255, 190, 220)),
    "mountain": ((6, 24, 51), (43, 90, 130), (220, 245, 255)),
    "shadow": ((7, 8, 22), (45, 35, 80), (180, 165, 255)),
    "bluefire": ((4, 24, 52), (20, 80, 140), (100, 220, 255)),
    "stars": ((5, 11, 37), (30, 43, 90), (245, 240, 190)),
    "animecity": ((13, 15, 50), (52, 58, 112), (255, 190, 220)),
    "legenddragon": ((10, 12, 40), (48, 45, 105), (230, 190, 255)),
    "iceberg": ((5, 20, 45), (28, 78, 120), (150, 225, 255)),
    "snowman": ((14, 28, 58), (60, 85, 130), (255, 225, 170)),
    "lantern": ((22, 10, 38), (80, 36, 70), (255, 175, 90)),
    "volcano": ((16, 8, 22), (92, 30, 40), (255, 140, 60)),
}


def draw_profile_background(img, style="winter"):
    """Generate an original winter-themed profile background with Pillow shapes."""
    style = style if style in PROFILE_PALETTES else "winter"
    top, bottom, accent = PROFILE_PALETTES[style]
    w, h = img.size
    # Theme-specific scenes are isolated files; unknown styles use the same winter base,
    # never an unrelated item/banner collage.
    theme_file = {
        "winter": "winter.jpg", "forest": "village.jpg", "lights": "lights.jpg",
        "castle": "castle.jpg", "dragon": "dragon.jpg", "fire": "fire.jpg",
        "anime": "sakura.jpg", "neon": "aurora.jpg", "galaxy": "galaxy.jpg",
        "aurora": "aurora.jpg", "gold": "lights.jpg", "village": "village.jpg",
        "night": "night.jpg", "crystal": "castle.jpg", "sakura": "sakura.jpg",
        "mountain": "mountain.jpg", "shadow": "dragon.jpg", "bluefire": "aurora.jpg",
        "stars": "night.jpg", "animecity": "sakura.jpg", "legenddragon": "dragon.jpg",
        "iceberg": "mountain.jpg", "snowman": "village.jpg", "lantern": "lights.jpg",
        "volcano": "fire.jpg",
    }
    # Use the exact theme file whenever it exists; only then try a related theme and winter fallback.
    candidates = [f"{style}.jpg", theme_file.get(style, "winter.jpg"), "winter.jpg"]
    for filename in dict.fromkeys(candidates):
        full_path = os.path.join(ASSET_DIR, "backgrounds", filename)
        if os.path.isfile(full_path):
            try:
                photo = ImageOps.fit(Image.open(full_path).convert("RGB"), (w, h), method=Image.LANCZOS)
                img.paste(photo)
                shade = Image.new("RGBA", (w, h), (3, 8, 24, 62))
                _composite(img, shade)
                return ImageDraw.Draw(img)
            except Exception:
                log.exception("Profil foni assetini ochib bo'lmadi: %s", full_path)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        col = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        d.line((0, y, w, y), fill=col)
    seed = sum(ord(ch) for ch in style) + 202612
    rng = random.Random(seed)
    # Atmospheric lights and abstract themed silhouettes.
    for i in range(7):
        x = rng.randint(-80, w + 80)
        y = rng.randint(15, int(h * 0.7))
        r = rng.randint(18, 90)
        color = tuple(max(0, min(255, int(c * rng.uniform(0.45, 0.9)))) for c in accent)
        d.ellipse((x-r, y-r, x+r, y+r), outline=color, width=3)
    if style in ("forest", "village", "mountain", "castle"):
        for i in range(11):
            x = i * 105 - 15
            peak = rng.randint(300, 440)
            d.polygon([(x, h), (x+52, peak), (x+108, h)], fill=(7, 23, 48))
            d.polygon([(x+35, peak+55), (x+52, peak), (x+70, peak+55)], fill=(190, 225, 245))
    if style in ("dragon", "fire", "shadow", "legenddragon", "bluefire"):
        pts = []
        for x in range(-40, w + 60, 12):
            y = int(270 + 65 * math.sin(x / 90) + 20 * math.sin(x / 31))
            pts.append((x, y))
        d.line(pts, fill=accent, width=10, joint="curve")
        for x, y in pts[::8]:
            d.ellipse((x-8, y-8, x+8, y+8), fill=accent)
    if style in ("lights", "village", "animecity"):
        for x in range(25, w, 90):
            d.line((x, 0, x, 80), fill=(70, 65, 105), width=2)
            d.ellipse((x-9, 70, x+9, 88), fill=(255, 190, 100))
    if style in ("sakura", "anime", "animecity"):
        for _ in range(35):
            x, y = rng.randint(0, w), rng.randint(0, h)
            d.ellipse((x-4, y-2, x+4, y+4), fill=(255, 190, 220))
    draw_style_extras(img, style, accent, rng)
    d = ImageDraw.Draw(img)
    # Snow particles remain visible in every winter theme.
    for _ in range(125):
        x, y = rng.randint(0, w), rng.randint(0, h)
        r = rng.choice((1, 1, 2, 3))
        d.ellipse((x-r, y-r, x+r, y+r), fill=(225, 245, 255))
    return d


def _composite(img, overlay):
    """RGBA qatlamni asosiy rasmga joyida qo'shadi."""
    img.paste(Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB"))


def draw_asset_background(img, filename, fallback_style="winter", shade=118):
    """Use a generated UI background image when available, otherwise a profile theme."""
    draw_profile_background(img, fallback_style)
    path = asset_path("ui", filename)
    if not os.path.isfile(path):
        return
    try:
        photo = ImageOps.fit(Image.open(path).convert("RGB"), img.size, method=Image.LANCZOS)
        img.paste(photo)
        overlay = Image.new("RGBA", img.size, (3, 8, 24, max(0, min(220, int(shade)))))
        _composite(img, overlay)
    except Exception:
        log.exception("UI fonini ochishda xato: %s", path)


def _glow(img, cx, cy, r, color, alpha=120, blur=16):
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(overlay).ellipse((cx - r, cy - r, cx + r, cy + r), fill=tuple(color) + (alpha,))
    _composite(img, overlay.filter(ImageFilter.GaussianBlur(blur)))


def _sparkle(d, x, y, r, color):
    d.polygon([
        (x, y - r), (x + r * 0.28, y - r * 0.28), (x + r, y), (x + r * 0.28, y + r * 0.28),
        (x, y + r), (x - r * 0.28, y + r * 0.28), (x - r, y), (x - r * 0.28, y - r * 0.28),
    ], fill=color)


def _snowflake(d, x, y, r, color):
    for k in range(6):
        ang = k * math.pi / 3
        ex, ey = x + r * math.cos(ang), y + r * math.sin(ang)
        d.line((x, y, ex, ey), fill=color, width=2)
        mx, my = x + r * 0.6 * math.cos(ang), y + r * 0.6 * math.sin(ang)
        for side in (-1, 1):
            d.line((mx, my, mx + r * 0.28 * math.cos(ang + side * 0.9),
                    my + r * 0.28 * math.sin(ang + side * 0.9)), fill=color, width=1)


def draw_style_extras(img, style, accent, rng):
    """Har bir fon uchun o'ziga xos bezaklar: aurora, oy, qal'a, vulqon, fonuslar va h.k."""
    w, h = img.size
    accent = tuple(accent)
    if style in ("aurora", "lights", "forest", "neon", "galaxy", "crystal", "lantern", "iceberg", "legenddragon"):
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        for k in range(3):
            phase = rng.uniform(0, 6.28)
            base = 80 + k * 48
            pts = [(x, base + 26 * math.sin(x / 110 + phase) + 12 * math.sin(x / 47 + phase * 2))
                   for x in range(-20, w + 30, 10)]
            od.line(pts, fill=accent + (70,), width=34, joint="curve")
        _composite(img, overlay.filter(ImageFilter.GaussianBlur(12)))
    if style in ("fire", "bluefire", "volcano"):
        overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        for x in range(0, w, 48):
            ht = rng.randint(70, 170)
            od.polygon([(x, h), (x + 24, h - ht), (x + 48, h)], fill=accent + (95,))
        _composite(img, overlay.filter(ImageFilter.GaussianBlur(4)))
    if style in ("night", "stars", "crystal", "sakura", "animecity", "castle", "village", "iceberg", "mountain", "shadow"):
        _glow(img, 700, 80, 62, (230, 235, 255), 90, 22)
    d = ImageDraw.Draw(img)
    if style in ("night", "stars", "crystal", "sakura", "animecity", "castle", "village", "iceberg", "mountain", "shadow"):
        d.ellipse((672, 52, 728, 108), fill=(245, 245, 228))
        for cx, cy, cr in ((690, 70, 6), (710, 88, 8), (698, 96, 4)):
            d.ellipse((cx - cr, cy - cr, cx + cr, cy + cr), fill=(222, 224, 205))
    if style == "neon":
        dim = tuple(int(c * 0.7) for c in accent)
        for i in range(8):
            y = int(h * 0.6 + (i ** 2) * 6)
            if y < h:
                d.line((0, y, w, y), fill=dim, width=1)
        for xb in range(-w, 2 * w, 100):
            d.line((w / 2, h * 0.55, xb, h), fill=dim, width=1)
    if style in ("galaxy", "legenddragon"):
        for i in range(240):
            for arm in (0, math.pi):
                ang = i * 0.16 + arm
                r = i * 0.9
                x = int(740 + r * math.cos(ang))
                y = int(170 + r * math.sin(ang) * 0.55)
                shade = max(0.25, 1 - i / 300)
                col = tuple(int(c * shade) for c in accent)
                rr = 1 if i % 3 else 2
                d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=col)
    if style in ("castle", "legenddragon"):
        col = (5, 15, 36)
        d.rectangle((600, h - 140, 930, h), fill=col)
        for x0, x1, top in ((600, 650, h - 210), (880, 930, h - 210), (735, 795, h - 250)):
            d.rectangle((x0, top, x1, h), fill=col)
            d.polygon([(x0 - 6, top), (x1 + 6, top), ((x0 + x1) // 2, top - 50)], fill=col)
        for x in range(660, 880, 30):
            d.rectangle((x, h - 158, x + 16, h - 140), fill=col)
        for x, y in ((622, h - 170), (902, h - 170), (758, h - 205), (758, h - 150)):
            d.rectangle((x, y, x + 8, y + 14), fill=(255, 205, 110))
    if style == "volcano":
        d.polygon([(540, h), (760, h - 250), (980, h)], fill=(22, 12, 18))
        d.polygon([(735, h - 235), (785, h - 235), (775, h - 180), (755, h - 120), (745, h - 190)], fill=(255, 120, 45))
        _glow(img, 760, h - 250, 60, (255, 110, 40), 140, 20)
        d = ImageDraw.Draw(img)
    if style == "iceberg":
        d.polygon([(500, h), (610, h - 150), (690, h - 95), (780, h - 215), (890, h)], fill=(170, 215, 240))
        d.polygon([(780, h - 215), (890, h), (800, h)], fill=(120, 175, 215))
        d.polygon([(610, h - 150), (690, h - 95), (640, h)], fill=(130, 185, 225))
    if style == "snowman":
        for x in (560, 640, 930):
            d.polygon([(x, h), (x + 40, h - 130), (x + 80, h)], fill=(10, 45, 40))
            d.polygon([(x + 22, h - 80), (x + 40, h - 130), (x + 58, h - 80)], fill=(205, 230, 240))
        d.ellipse((765, h - 120, 865, h - 20), fill=(236, 246, 255))
        d.ellipse((782, h - 190, 848, h - 124), fill=(236, 246, 255))
        d.ellipse((796, h - 238, 834, h - 200), fill=(236, 246, 255))
        d.rectangle((798, h - 268, 832, h - 238), fill=(35, 35, 55))
        d.polygon([(815, h - 222), (845, h - 216), (815, h - 212)], fill=(255, 140, 50))
        for ex in (808, 824):
            d.ellipse((ex - 2, h - 228, ex + 2, h - 224), fill=(20, 20, 30))
    if style == "lantern":
        for _ in range(9):
            x, y = rng.randint(40, w - 40), rng.randint(40, int(h * 0.65))
            _glow(img, x, y, 26, (255, 170, 70), 120, 12)
            d = ImageDraw.Draw(img)
            d.line((x, y - 40, x, y - 14), fill=(120, 80, 60), width=1)
            d.rounded_rectangle((x - 11, y - 14, x + 11, y + 16), radius=6, fill=(255, 150, 60), outline=(255, 215, 130), width=2)
    if style in ("gold", "stars", "anime", "lights", "legenddragon", "aurora", "galaxy", "crystal"):
        for _ in range(16):
            _sparkle(d, rng.randint(10, w - 10), rng.randint(10, h - 10), rng.randint(5, 12),
                     rng.choice((accent, (255, 255, 255))))
    if style in ("winter", "crystal", "anime", "snowman", "iceberg", "forest", "animecity"):
        for _ in range(7):
            _snowflake(d, rng.randint(20, w - 20), rng.randint(20, h - 20), rng.randint(9, 20), (210, 238, 255))


def draw_cosmetic(img, name, ax, ay, size, layer="front"):
    """Profil aksessuari: real transparent PNG asset bo‘lsa, avval o‘sha ishlatiladi."""
    key = (name or "").casefold()
    asset_key = "wings" if ("qanot" in key or "wing" in key) else ("hat" if ("shlyapa" in key or "hat" in key) else ("crown" if ("toj" in key or "crown" in key) else ""))
    expected_layer = "back" if asset_key == "wings" else "front"
    if asset_key and layer == expected_layer:
        asset_path = os.path.join(ASSET_DIR, "cosmetics", asset_key + ".png")
        if os.path.isfile(asset_path):
            try:
                overlay = Image.open(asset_path).convert("RGBA")
                target = int(size * (2.0 if asset_key == "wings" else 1.65))
                overlay.thumbnail((target, target), Image.LANCZOS)
                x = ax + size // 2 - overlay.width // 2
                y = ay - int(size * (0.28 if asset_key in ("hat", "crown") else 0.12))
                img.paste(overlay, (x, y), overlay)
                return
            except Exception:
                log.exception("Kosmetik assetini ochib bo'lmadi: %s", asset_path)
    d = ImageDraw.Draw(img)
    cx = ax + size // 2
    gold, gold_dark = (255, 214, 102), (150, 100, 20)
    if "qanot" in key and layer == "back":
        for sign in (-1, 1):
            base_x = cx + sign * (size // 2 - 4)
            for k in range(4):
                tip = (base_x + sign * (40 + k * 10), ay + 8 + k * 24)
                d.polygon([(base_x, ay + size // 2 - 14 + k * 8), tip,
                           (base_x + sign * 8, ay + size // 2 + 20 + k * 8)],
                          fill=(238, 247, 255), outline=(150, 195, 240))
    if "toj" in key and layer == "front":
        y0 = ay - 34
        d.polygon([(cx - 38, ay + 6), (cx - 38, y0 + 8), (cx - 19, y0 + 26), (cx, y0),
                   (cx + 19, y0 + 26), (cx + 38, y0 + 8), (cx + 38, ay + 6)],
                  fill=gold, outline=gold_dark)
        for gx, gy, col in ((-38, y0 + 8, (240, 80, 90)), (0, y0, (90, 200, 255)), (38, y0 + 8, (240, 80, 90))):
            d.ellipse((cx + gx - 5, gy - 5, cx + gx + 5, gy + 5), fill=col, outline=(255, 255, 255))
    if "shlyapa" in key and layer == "front":
        d.rounded_rectangle((cx - 30, ay - 44, cx + 30, ay + 6), radius=12, fill=(150, 90, 40), outline=(90, 50, 20), width=2)
        d.rectangle((cx - 30, ay - 8, cx + 30, ay + 2), fill=(60, 30, 15))
        d.ellipse((cx - 56, ay - 4, cx + 56, ay + 20), fill=(125, 72, 32), outline=(90, 50, 20), width=2)


def render_profile_card(u, rank, item_count, clan_label, avatar_bytes, points, currency,
                        background_style="winter", background_label="", cosmetic_label=""):
    """Profil kartochkasi: fon, shisha panellar, avatar + bezak, statistika va balans grafigi (Pillow)."""
    W, H = 960, 560
    style = background_style if background_style in PROFILE_PALETTES else "winter"
    accent = tuple(PROFILE_PALETTES[style][2])
    img = Image.new("RGB", (W, H))
    draw_profile_background(img, style)

    stats = [("Reyting", f"#{rank}"), ("O'yinlar", str(u["games_played"])), ("Yutuqlar", str(u["wins"])),
             ("Buyumlar", str(item_count)), ("Klan", _plain(clan_label, 14))]
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rounded_rectangle((16, 16, W - 16, 304), radius=28, fill=(6, 14, 38, 120), outline=accent + (170,), width=2)
    od.rounded_rectangle((16, 318, W - 16, H - 16), radius=28, fill=(6, 14, 38, 120), outline=accent + (120,), width=2)
    sx = 36
    for _ in stats:
        od.rounded_rectangle((sx, 214, sx + 168, 284), radius=16, fill=(255, 255, 255, 26), outline=accent + (110,), width=1)
        sx += 180
    _composite(img, overlay)

    ax, ay, size = 70, 44, 150
    _glow(img, ax + size // 2, ay + size // 2, 105, accent, 120, 22)
    draw_cosmetic(img, cosmetic_label, ax, ay, size, "back")
    paste_circle_avatar(img, avatar_bytes, u["first_name"], ax, ay, size, accent)
    draw_cosmetic(img, cosmetic_label, ax, ay, size, "front")
    d = ImageDraw.Draw(img)

    tx = ax + size + 56
    d.text((tx, 46), _plain(u["first_name"], 16), font=_font(38, True), fill=(255, 255, 255))
    d.text((tx, 98), f"ID: {u['user_id']}", font=_font(20), fill=(170, 185, 225))
    d.text((tx, 130), f"{fmt(u['balance'])} {_plain(currency, 20)}", font=_font(40, True), fill=(255, 225, 150))
    theme_text = _plain(background_label or "Qishki fon", 22)
    cosmetic_text = _plain(cosmetic_label or "Bezak yo‘q", 24)
    d.text((tx, 184), f"Fon: {theme_text}   Bezak: {cosmetic_text}", font=_font(16), fill=(215, 235, 255))
    d.text((W - 40, 44), "HREKO CASIC", font=_font(18, True), fill=accent, anchor="ra")
    d.rounded_rectangle((W - 214, 74, W - 40, 118), radius=22, fill=accent)
    d.text((W - 127, 96), f"REYTING #{rank}", font=_font(18, True), fill=(10, 18, 40), anchor="mm")

    sx = 36
    for label, value in stats:
        d.text((sx + 14, 224), label, font=_font(16), fill=(165, 180, 225))
        d.text((sx + 14, 248), value, font=_font(24, True), fill=(255, 255, 255))
        sx += 180

    gx0, gy0, gx1, gy1 = 110, 384, 910, 520
    d.text((40, 336), "Balans grafigi (oxirgi amallar)", font=_font(20, True), fill=(215, 225, 250))
    lo, hi = min(points), max(points)
    if hi == lo:
        hi, lo = hi + 1, max(0, lo - 1)
    grid = tuple(int(c * 0.35) + 20 for c in accent)
    for i in range(5):
        y = gy0 + (gy1 - gy0) * i / 4
        d.line([(gx0, y), (gx1, y)], fill=grid, width=1)
        d.text((gx0 - 10, y), fmt_short(hi - (hi - lo) * i / 4), font=_font(13), fill=(150, 165, 210), anchor="rm")
    n = len(points)
    coords = [(gx0 + (gx1 - gx0) * (i / max(1, n - 1)), gy1 - (gy1 - gy0) * ((p - lo) / (hi - lo)))
              for i, p in enumerate(points)]
    if n == 1:
        coords = [(gx0, coords[0][1]), (gx1, coords[0][1])]
    fill_layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(fill_layer).polygon(coords + [(coords[-1][0], gy1), (coords[0][0], gy1)], fill=accent + (60,))
    _composite(img, fill_layer)
    d = ImageDraw.Draw(img)
    d.line(coords, fill=accent, width=4, joint="curve")
    lx, ly = coords[-1]
    d.ellipse((lx - 8, ly - 8, lx + 8, ly + 8), fill=(255, 208, 90), outline=(255, 255, 255), width=2)
    if n == 1:
        d.text(((gx0 + gx1) / 2, (gy0 + gy1) / 2 - 24), "Hali amallar yo'q", font=_font(20), fill=(150, 160, 205), anchor="mm")

    # 4K canvas export (3840x2240). High-resolution photo assets are loaded above when present.
    img = img.resize((3840, 2240), Image.LANCZOS)
    out = BytesIO()
    img.save(out, format="JPEG", quality=91, optimize=True, progressive=True)
    out.seek(0)
    out.name = "profile.jpg"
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
        profile_cfg = c.execute(
            "SELECT p.background_id,p.background_enabled,p.cosmetic_item_id,b.name AS bg_name,b.style,i.name AS cosmetic_name "
            "FROM profile_settings p LEFT JOIN backgrounds b ON b.background_id=p.background_id "
            "LEFT JOIN items i ON i.item_id=p.cosmetic_item_id WHERE p.user_id=?", (uid,)
        ).fetchone()
    background_style = "winter"
    background_label = "Qishki standart"
    cosmetic_label = "Yo‘q"
    if profile_cfg:
        if profile_cfg["background_enabled"] and profile_cfg["style"]:
            background_style = profile_cfg["style"]
            background_label = profile_cfg["bg_name"] or "Qishki fon"
        if profile_cfg["cosmetic_name"]:
            cosmetic_label = profile_cfg["cosmetic_name"]
    text = (
        "❄️ <b>WINTER SEASON · PROFIL</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🧑 Ism: <b>{safe(u['first_name'])}</b>\n"
        f"🆔 ID: <code>{uid}</code>\n"
        f"💠 Balans: <b>{fmt(u['balance'])} {safe(bal_name())}</b>\n"
        f"🛡 Klan: <b>{clan_label}</b>\n"
        f"🏆 Reyting: <b>#{rank}</b>\n"
        f"🎮 O‘yinlar: <b>{u['games_played']}</b>\n"
        f"🏅 Yutuqlar: <b>{u['wins']}</b>\n"
        f"🎒 Inventardagi buyumlar: <b>{item_count}</b>\n"
        f"🖼 Profil foni: <b>{safe(background_label)}</b>\n"
        f"✨ Bezak: <b>{safe(cosmetic_label)}</b>\n"
        f"🛒 Faol e’lonlar: <b>{listing_count}</b>\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    if PIL_OK and user_language(uid) == "uz":
        try:
            card = render_profile_card(
                u, rank, item_count, re.sub(r"\s*\(.*\)$", "", html.unescape(clan_label)),
                fetch_avatar(uid), balance_history(uid, u["balance"]), bal_name(),
                background_style, background_label, cosmetic_label,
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
    lines.append("\n🧤 Buyumni ishlatish: <code>/use ID</code> yoki <code>use nomi</code>")
    lines.append("🛒 Buyumni bozorga qo‘yish: <code>/sell ID MIQDOR NARX</code>")
    bot.send_message(chat_id, "\n".join(lines))


def show_item_shop(chat_id):
    """Buyumlar ro'yxati: rasm/GIF faqat buyum tugmasi bosilganda chiqadi."""
    with db() as c:
        rows = c.execute("SELECT * FROM items WHERE active=1 ORDER BY price LIMIT 50").fetchall()
    if not rows:
        return bot.send_message(chat_id, "🏪 Buyumlar bo‘limi hozircha bo‘sh.")
    k = types.InlineKeyboardMarkup(row_width=1)
    lines = [
        "🎁 <b>BUYUMLAR GURUHI</b>",
        "━━━━━━━━━━━━━━━━━━",
        "Ko‘rish va xarid qilish uchun kerakli buyumni tanlang:",
    ]
    for row in rows:
        lines.append(f"{row['emoji']} <b>{safe(row['name'])}</b> — <b>{fmt(row['price'])} {safe(bal_name())}</b>")
        k.add(inline_button(f"{row['emoji']} {row['name']} · {fmt(row['price'])}", f"shopitem:{row['item_id']}", "primary"))
    k.add(inline_button("⬅️ Do‘kon bo‘limlari", "shopcat:home"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k)


def show_single_shop_item(chat_id, item_id):
    """Tanlangan bitta buyumning GIF/rasmi va xarid tugmasini chiqaradi."""
    with db() as c:
        row = c.execute("SELECT * FROM items WHERE item_id=? AND active=1", (item_id,)).fetchone()
    if not row:
        return bot.send_message(chat_id, "❌ Buyum topilmadi.")
    caption = (
        f"{row['emoji']} <b>{safe(row['name'])}</b>\n"
        f"{safe(row['description'] or 'Qishki kolleksiya buyumi')}\n"
        f"💠 Narx: <b>{fmt(row['price'])} {safe(bal_name())}</b>"
    )
    markup = types.InlineKeyboardMarkup(row_width=1)
    markup.add(inline_button("🛒 Xarid qilish", f"shopbuy:{row['item_id']}", "success"))
    markup.add(inline_button("⬅️ Buyumlar ro‘yxati", "shopcat:items"))
    try:
        animation = item_animation_path(row["name"], row["item_id"])
        preview = item_asset_path(row["name"], row["item_id"])
        if animation:
            with open(animation, "rb") as media:
                bot.send_animation(chat_id, media, caption=caption, reply_markup=markup)
        elif preview:
            with open(preview, "rb") as photo:
                bot.send_photo(chat_id, photo, caption=caption, reply_markup=markup)
        elif row["image_file_id"]:
            bot.send_photo(chat_id, row["image_file_id"], caption=caption, reply_markup=markup)
        else:
            bot.send_message(chat_id, caption + "\n🖼 Rasm admin tomonidan hali biriktirilmagan.", reply_markup=markup)
    except Exception:
        log.exception("Do‘kon buyum kartasi yuborilmadi: %s", row["item_id"])
        bot.send_message(chat_id, caption, reply_markup=markup)


def show_shop(chat_id):
    k = types.InlineKeyboardMarkup(row_width=1)
    k.add(inline_button("🎁 Buyumlar", "shopcat:items", "success"))
    k.add(inline_button("🖼 Profil fonlari", "shopcat:backgrounds", "primary"))
    bot.send_message(
        chat_id,
        f"❄️ <b>HREKO CASIC · QISHKI DO‘KON</b>\nValyuta: {safe(bal_name())}\n\nBo‘limni tanlang:",
        reply_markup=k,
    )


def show_background_shop_for_user(chat_id, uid):
    with db() as c:
        rows = c.execute(
            "SELECT b.background_id,b.name,b.emoji,b.price,b.description,"
            "EXISTS(SELECT 1 FROM user_backgrounds ub WHERE ub.user_id=? AND ub.background_id=b.background_id) owned "
            "FROM backgrounds b WHERE b.active=1 ORDER BY b.price,b.background_id",
            (uid,),
        ).fetchall()
    k = types.InlineKeyboardMarkup(row_width=2)
    lines = ["🖼 <b>QISHKI PROFIL FONLARI</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        status = "✅ Sotib olingan" if row["owned"] else f"{fmt(row['price'])} {safe(bal_name())}"
        lines.append(f"{row['emoji']} <b>{safe(row['name'])}</b> — {status}")
        if not row["owned"]:
            k.add(inline_button(f"{row['emoji']} {row['name']} · {fmt(row['price'])}", f"bg:buy:{row['background_id']}", "success"))
    k.add(inline_button("👤 Fonlarim", "bg:mine", "primary"))
    k.add(inline_button("⬅️ Do‘kon bo‘limlari", "shopcat:home"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k)


def show_my_backgrounds(chat_id, uid):
    with db() as c:
        rows = c.execute(
            "SELECT b.background_id,b.name,b.emoji,b.style,p.background_id active_bg,p.background_enabled "
            "FROM user_backgrounds ub JOIN backgrounds b ON b.background_id=ub.background_id "
            "LEFT JOIN profile_settings p ON p.user_id=ub.user_id "
            "WHERE ub.user_id=? ORDER BY b.name", (uid,)
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🖼 Sizda hali fon yo‘q. Do‘kon → Profil fonlari bo‘limidan xarid qiling.")
    k = types.InlineKeyboardMarkup(row_width=2)
    lines = ["🖼 <b>MENING FONLARIM</b>", "━━━━━━━━━━━━━━━━━━"]
    for row in rows:
        active = row["background_enabled"] and row["active_bg"] == row["background_id"]
        lines.append(f"{row['emoji']} {safe(row['name'])} {'🟢 O‘rnatilgan' if active else '⚪️ O‘rnatilmagan'}")
        k.row(
            inline_button("✅ Yoqish", f"bg:equip:{row['background_id']}", "success"),
            inline_button("🗑 O‘chirish", f"bg:delete:{row['background_id']}", "danger"),
        )
    k.add(inline_button("🔕 Fonlarni o‘chirish", "bg:off", "primary"))
    k.add(inline_button("🛍 Yangi fon olish", "shopcat:backgrounds", "success"))
    bot.send_message(chat_id, "\n".join(lines), reply_markup=k)


def buy_background(call, background_id):
    uid = call.from_user.id
    error = None
    bg = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        bg = c.execute("SELECT * FROM backgrounds WHERE background_id=? AND active=1", (background_id,)).fetchone()
        if not bg:
            error = "Fon topilmadi yoki vaqtincha o‘chirilgan."
        elif c.execute("SELECT 1 FROM user_backgrounds WHERE user_id=? AND background_id=?", (uid, background_id)).fetchone():
            error = "Bu fon sizda allaqachon bor."
        else:
            cur = c.execute(
                "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                (bg["price"], uid, bg["price"]),
            )
            if not cur.rowcount:
                error = f"Balans yetarli emas. Kerak: {fmt(bg['price'])} {safe(bal_name())}."
            else:
                c.execute(
                    "INSERT INTO user_backgrounds(user_id,background_id,purchased_at) VALUES(?,?,?)",
                    (uid, background_id, datetime.now().isoformat(timespec="seconds")),
                )
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (uid, -int(bg["price"]), "Profil foni: " + bg["name"], datetime.now().isoformat(timespec="seconds")),
                )
    if error:
        return bot.answer_callback_query(call.id, error, show_alert=True)
    bot.answer_callback_query(call.id, "Fon xarid qilindi!")
    bot.send_message(call.message.chat.id, f"✅ {bg['emoji']} <b>{safe(bg['name'])}</b> fonini xarid qildingiz. Uni /fonlarim orqali profilingizga o‘rnating.")


def change_background(call, action, background_id=None):
    uid = call.from_user.id
    with db() as c:
        if action in ("equip", "delete"):
            owned = c.execute(
                "SELECT 1 FROM user_backgrounds WHERE user_id=? AND background_id=?",
                (uid, background_id),
            ).fetchone()
            if not owned:
                return bot.answer_callback_query(call.id, "Bu fon sizning kolleksiyangizda yo‘q.", show_alert=True)
        if action == "equip":
            c.execute(
                "INSERT INTO profile_settings(user_id,background_id,background_enabled) VALUES(?,?,1) "
                "ON CONFLICT(user_id) DO UPDATE SET background_id=excluded.background_id,background_enabled=1",
                (uid, background_id),
            )
            bg = c.execute("SELECT name FROM backgrounds WHERE background_id=?", (background_id,)).fetchone()
            message = f"✅ {safe(bg['name'])} profilingizga o‘rnatildi."
        elif action == "off":
            c.execute(
                "INSERT INTO profile_settings(user_id,background_enabled) VALUES(?,0) "
                "ON CONFLICT(user_id) DO UPDATE SET background_enabled=0",
                (uid,),
            )
            message = "🔕 Profil foningiz o‘chirildi. Standart qishki fon ishlatiladi."
        elif action == "delete":
            c.execute("DELETE FROM user_backgrounds WHERE user_id=? AND background_id=?", (uid, background_id))
            c.execute(
                "UPDATE profile_settings SET background_id=NULL,background_enabled=0 "
                "WHERE user_id=? AND background_id=?", (uid, background_id),
            )
            message = "🗑 Fon kolleksiyangizdan o‘chirildi. Xarid uchun balans qaytarilmaydi."
        else:
            return bot.answer_callback_query(call.id, "Noma’lum amal.", show_alert=True)
    bot.answer_callback_query(call.id, "Saqlandi!")
    bot.send_message(call.message.chat.id, message)
    if action in ("equip", "off", "delete"):
        show_my_backgrounds(call.message.chat.id, uid)


def item_duel_power(item_name):
    name = (item_name or "").casefold()
    if "kristall" in name:
        return 3
    if "omad" in name:
        return 2
    if "chipta" in name:
        return 2
    if "suyak" in name:
        return 1
    if "toj" in name or "qanot" in name or "shlyapa" in name:
        return 1
    return 1


def use_inventory_item(message, item_query):
    uid = message.from_user.id
    query = (item_query or "").strip()
    if not query:
        return bot.reply_to(message, "Format: <code>/use ITEM_ID</code> yoki <code>use buyum nomi</code>")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if query.isdigit():
            item = c.execute(
                "SELECT it.item_id,it.name,it.emoji,inv.quantity FROM inventory inv "
                "JOIN items it ON it.item_id=inv.item_id WHERE inv.user_id=? AND it.item_id=? AND inv.quantity>0",
                (uid, int(query)),
            ).fetchone()
        else:
            item = c.execute(
                "SELECT it.item_id,it.name,it.emoji,inv.quantity FROM inventory inv "
                "JOIN items it ON it.item_id=inv.item_id WHERE inv.user_id=? AND lower(it.name)=lower(?) AND inv.quantity>0",
                (uid, query),
            ).fetchone()
            if not item:
                matches = c.execute(
                    "SELECT it.item_id,it.name,it.emoji,inv.quantity FROM inventory inv "
                    "JOIN items it ON it.item_id=inv.item_id WHERE inv.user_id=? AND lower(it.name) LIKE lower(?) AND inv.quantity>0 LIMIT 2",
                    (uid, "%" + query + "%"),
                ).fetchall()
                if len(matches) == 1:
                    item = matches[0]
                elif len(matches) > 1:
                    return bot.reply_to(message, "Bir nechta buyum topildi. Aniq ID raqamini yozing.")
        if not item:
            return bot.reply_to(message, "❌ Bu buyum inventaringizda yo‘q.")
        name = item["name"]
        if name == GLOVE_ITEM_NAME:
            return bot.reply_to(message, "🧤 Perchatka kunlik 10 000 balans limitidan oshgan o‘tkazmada avtomatik ishlatiladi.")
        cosmetic = any(word in name.casefold() for word in ("shlyapa", "toj", "qanot"))
        if cosmetic:
            c.execute(
                "INSERT INTO profile_settings(user_id,cosmetic_item_id) VALUES(?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET cosmetic_item_id=excluded.cosmetic_item_id",
                (uid, item["item_id"]),
            )
            return bot.reply_to(message, f"✨ {item['emoji']} <b>{safe(name)}</b> profilingizga bezak sifatida o‘rnatildi. Buyum inventarda qoladi.")
        power = item_duel_power(name)
        c.execute(
            "UPDATE inventory SET quantity=quantity-1 WHERE user_id=? AND item_id=? AND quantity>0",
            (uid, item["item_id"]),
        )
        c.execute("DELETE FROM inventory WHERE user_id=? AND item_id=? AND quantity<=0", (uid, item["item_id"]))
        c.execute(
            "INSERT INTO user_effects(user_id,effect,power) VALUES(?,'duel_power',?) "
            "ON CONFLICT(user_id,effect) DO UPDATE SET power=power+excluded.power",
            (uid, power),
        )
    return bot.reply_to(message, f"✅ {item['emoji']} <b>{safe(name)}</b> ishlatildi. Keyingi PvP duelingizga <b>+{power} kuch</b> qo‘shildi.")


# ---------------------------------------------------------------------------
# PvP DUEL — garovli, 1–3 soatlik, rasmli panel
# ---------------------------------------------------------------------------
DUEL_CHOICES = {
    "attack": "⚔️ Hujum",
    "defense": "🛡 Himoya",
    "magic": "✨ Maxsus",
}
DUEL_BEATS = {"attack": "magic", "magic": "defense", "defense": "attack"}
PVP_MIN_SECONDS = 3600            # duel kamida 1 soat davom etadi
PVP_MAX_SECONDS = 3 * 3600        # va hech qachon 3 soatdan oshmaydi
PVP_EXTEND_SECONDS = 900          # har bir garov qo'shilishi vaqtni +15 daqiqaga uzaytiradi
DUEL_DEPOSITS = (1_000, 10_000, 100_000, 1_000_000)
DUEL_MAX_STAKE = 1_000_000_000
DUEL_PANEL_REFRESH = 300

_panel_locks = {}
_panel_locks_guard = threading.Lock()
_avatar_cache = {}
_avatar_lock = threading.Lock()
_duel_last_refresh = {}


def panel_lock(key):
    """Bir xabarni bir vaqtda ikki oqim tahrirlamasligi uchun qulf."""
    with _panel_locks_guard:
        lock = _panel_locks.get(key)
        if lock is None:
            lock = _panel_locks[key] = threading.Lock()
        return lock


def fmt_short(value):
    value = int(value)
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if value >= limit:
            return f"{value / limit:.1f}".rstrip("0").rstrip(".") + suffix
    return str(value)


def clock_text(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def minute_clock(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


def cached_avatar(uid):
    now = time.monotonic()
    with _avatar_lock:
        hit = _avatar_cache.get(uid)
        if hit and now - hit[0] < 3600:
            return hit[1]
    data = fetch_avatar(uid)
    with _avatar_lock:
        if len(_avatar_cache) > 500:
            _avatar_cache.clear()
        _avatar_cache[uid] = (now, data)
    return data


def paste_circle_avatar(img, avatar_bytes, name, x, y, size, ring):
    """Doira ichidagi avatar + rangli halqa (rasm bo'lmasa bosh harf)."""
    av = None
    if avatar_bytes:
        try:
            av = ImageOps.fit(Image.open(BytesIO(avatar_bytes)).convert("RGB"), (size, size))
        except Exception:
            av = None
    if av is None:
        av = Image.new("RGB", (size, size), (70, 82, 170))
        ImageDraw.Draw(av).text(
            (size // 2, size // 2), _plain(name, 1).upper(),
            font=_font(int(size * 0.5), True), fill=(255, 255, 255), anchor="mm",
        )
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    d = ImageDraw.Draw(img)
    d.ellipse((x - 6, y - 6, x + size + 5, y + size + 5), outline=ring, width=5)
    img.paste(av, (x, y), mask)


def user_in_duel(con, user_id):
    return con.execute(
        "SELECT 1 FROM duels WHERE (challenger_id=? OR opponent_id=?) "
        "AND status IN ('pending','active') LIMIT 1",
        (user_id, user_id),
    ).fetchone() is not None


def duel_scores(duel):
    c_eff = int(duel["challenger_score"]) + int(duel["challenger_power"])
    o_eff = int(duel["opponent_score"]) + int(duel["opponent_power"])
    leader = 1 if c_eff > o_eff else 2 if o_eff > c_eff else 0
    return c_eff, o_eff, leader


def duel_names(duel):
    names = {}
    for uid in (int(duel["challenger_id"]), int(duel["opponent_id"])):
        row = get_user(uid)
        names[uid] = (row["first_name"] if row else None) or "O‘yinchi"
    return names


def create_duel(message, target_text=""):
    sender = message.from_user
    target_user = None
    query = (target_text or "").strip()
    if getattr(message, "reply_to_message", None) and not query:
        target_user = getattr(message.reply_to_message, "from_user", None)
        if target_user and not getattr(target_user, "is_bot", False):
            ensure_user(target_user)
    if target_user is None and query:
        if query.startswith("@"):
            row = get_user_by_username(query[1:])
        elif query.isdigit():
            row = get_user(int(query))
        else:
            row = get_user_by_username(query)
        if row:
            target_user = SimpleNamespace(id=int(row["user_id"]), first_name=row["first_name"], username=row["username"])
    if not target_user:
        return bot.reply_to(message, "Duel uchun foydalanuvchining xabariga javob qilib <code>/duel</code> yozing yoki <code>/duel @username</code> yuboring.")
    if int(target_user.id) == int(sender.id):
        return bot.reply_to(message, "O‘zingiz bilan duel o‘ynay olmaysiz.")
    if get_user(target_user.id) is None:
        return bot.reply_to(message, "Bu foydalanuvchi avval botga /start yuborishi kerak.")
    now = int(time.time())
    error = None
    duel_id = None
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("UPDATE duels SET status='expired' WHERE status='pending' AND expires_at<?", (now,))
        if user_in_duel(c, sender.id):
            error = "⚔️ Siz allaqachon PvP duelidasiz. Avval uni tugating."
        elif user_in_duel(c, target_user.id):
            error = "⚔️ Bu o‘yinchi hozir boshqa duelda."
        else:
            cur = c.execute(
                "INSERT INTO duels(chat_id,challenger_id,opponent_id,status,expires_at,created_at) VALUES(?,?,?,'pending',?,?)",
                (message.chat.id, sender.id, target_user.id, now + 180, datetime.now().isoformat(timespec="seconds")),
            )
            duel_id = cur.lastrowid
    if error:
        return bot.reply_to(message, error)
    k = types.InlineKeyboardMarkup(row_width=2)
    k.row(inline_button("✅ Qabul qilish", f"duelaccept:{duel_id}", "success"),
          inline_button("❌ Rad etish", f"duelreject:{duel_id}", "danger"))
    display = f"@{target_user.username}" if getattr(target_user, "username", "") else safe(target_user.first_name or "O‘yinchi")
    bot.reply_to(
        message,
        f"❄️ <b>PvP DUEL TAKLIFI</b>\n{safe(sender.first_name or 'O‘yinchi')} {display} ni 1v1 duelga chaqirdi.\n"
        "⏳ 3 daqiqa ichida javob bering.\n"
        "⏱ Duel kamida 1 soat, ko‘pi bilan 3 soat davom etadi.\n"
        "💰 Duel davomida garov qo‘shish mumkin: g‘olib bankni oladi, yutqazgan garovi qaytarilmaydi. "
        "Garov duel vaqtida balansdan olib qo‘yiladi.",
        reply_markup=k,
    )


def duel_power_for_user(con, user_id):
    effect = con.execute(
        "SELECT power FROM user_effects WHERE user_id=? AND effect='duel_power'", (user_id,)
    ).fetchone()
    power = int(effect["power"]) if effect else 0
    con.execute("DELETE FROM user_effects WHERE user_id=? AND effect='duel_power'", (user_id,))
    cosmetic = con.execute(
        "SELECT i.name FROM profile_settings p JOIN items i ON i.item_id=p.cosmetic_item_id WHERE p.user_id=?",
        (user_id,),
    ).fetchone()
    if cosmetic:
        power += item_duel_power(cosmetic["name"])
    return min(power, 20)


def duel_markup(duel_id):
    k = types.InlineKeyboardMarkup(row_width=3)
    k.row(
        inline_button("⚔️ Hujum", f"duelmove:{duel_id}:attack", "danger"),
        inline_button("🛡 Himoya", f"duelmove:{duel_id}:defense", "success"),
        inline_button("✨ Maxsus", f"duelmove:{duel_id}:magic", "primary"),
    )
    k.row(*[
        inline_button(f"💰 {fmt_short(amount)}", f"duelpot:{duel_id}:{amount}", "success")
        for amount in DUEL_DEPOSITS
    ])
    return k


def duel_caption(duel, names, note=""):
    cid, oid = int(duel["challenger_id"]), int(duel["opponent_id"])
    c_eff, o_eff, leader = duel_scores(duel)
    c_name, o_name = safe(names[cid]), safe(names[oid])
    cstake, ostake = int(duel["challenger_stake"]), int(duel["opponent_stake"])
    pot = cstake + ostake
    active = duel["status"] == "active"
    if active:
        head = f"⚔️ <b>PvP DUEL · {int(duel['round_no'])}-raund</b>"
        if leader == 1:
            state = f"🟢 {c_name} yutyapti · 🔴 {o_name} yutqazyapti"
        elif leader == 2:
            state = f"🟢 {o_name} yutyapti · 🔴 {c_name} yutqazyapti"
        else:
            state = "⚪ Hozircha durang"
    else:
        head = "🏁 <b>PvP DUEL YAKUNLANDI</b>"
        if leader == 1:
            state = f"🏆 G‘olib: <b>{c_name}</b>"
        elif leader == 2:
            state = f"🏆 G‘olib: <b>{o_name}</b>"
        else:
            state = "🤝 Durang — garovlar qaytarildi"
    lines = [
        head, "━━━━━━━━━━━━━━━━━━",
        f"🔵 {c_name}: <b>{c_eff}</b> ochko · garov <b>{fmt(cstake)}</b>",
        f"🟠 {o_name}: <b>{o_eff}</b> ochko · garov <b>{fmt(ostake)}</b>",
        f"🏦 Bank: <b>{fmt(pot)} {safe(bal_name())}</b>",
        state,
    ]
    if active:
        remaining = int(duel["ends_at"]) - int(time.time())
        lines.append(f"⏳ Qolgan vaqt: <b>{clock_text(remaining)}</b> (min 1 soat, max 3 soat)")
        lines.append("💰 Garov qo‘shsangiz vaqt +15 daqiqa uzayadi. Garov duel vaqtida balansdan olib qo‘yiladi.")
    elif leader and pot:
        winner = c_name if leader == 1 else o_name
        lines.append(f"💰 Bank <b>{winner}</b> ga o‘tdi. Yutqazganning garovi qaytarilmadi.")
    note_text = note or (duel["last_result"] or "")
    if note_text:
        lines.append(note_text)
    return "\n".join(lines)


def render_duel_card(duel, names, avatars, now_ts):
    """PvP rasmi: ikki o'yinchi, ochkolar, kim yutyapti/yutqazyapti, bank va vaqt."""
    W, H = 960, 540
    finished = duel["status"] != "active"
    img = Image.new("RGB", (W, H))
    draw_asset_background(img, "pvp_banner.jpg", "night" if finished else "castle", shade=142)
    cid, oid = int(duel["challenger_id"]), int(duel["opponent_id"])
    c_eff, o_eff, leader = duel_scores(duel)
    side_colors = {1: (80, 170, 255), 2: (255, 150, 90)}
    green, red, gray, gold = (70, 215, 130), (240, 85, 95), (150, 160, 190), (255, 214, 102)
    panels = {1: 40, 2: 560}
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for side, x0 in panels.items():
        od.rounded_rectangle((x0, 100, x0 + 360, 350), radius=22, fill=(8, 16, 42, 165),
                             outline=side_colors[side] + (220,), width=3)
    od.rounded_rectangle((60, 366, 900, 444), radius=18, fill=(8, 16, 42, 150))
    _composite(img, overlay)
    d = ImageDraw.Draw(img)
    title = "PvP DUEL" + ("  ·  YAKUN" if finished else f"  ·  {int(duel['round_no'])}-RAUND")
    d.text((W // 2, 36), title, font=_font(32, True), fill=(255, 255, 255), anchor="mm")
    sub = "Duel yakunlandi" if finished else "Qolgan vaqt  " + clock_text(int(duel["ends_at"]) - now_ts)
    d.text((W // 2, 74), sub, font=_font(20), fill=(190, 225, 255), anchor="mm")

    sides = (
        (1, cid, c_eff, "challenger_score", "challenger_power", "challenger_stake"),
        (2, oid, o_eff, "opponent_score", "opponent_power", "opponent_stake"),
    )
    for side, uid, eff, score_key, power_key, stake_key in sides:
        x0 = panels[side]
        if leader == 0:
            status, col = "DURANG", gray
        elif leader == side:
            status, col = ("YUTDI" if finished else "YUTYAPTI"), green
        else:
            status, col = ("YUTQAZDI" if finished else "YUTQAZYAPTI"), red
        ax, ay, size = x0 + 24, 134, 112
        paste_circle_avatar(img, avatars.get(uid), names[uid], ax, ay, size, col)
        d = ImageDraw.Draw(img)
        if leader == side:
            cx = ax + size // 2
            d.polygon([(cx - 26, ay + 4), (cx - 26, ay - 24), (cx - 13, ay - 12), (cx, ay - 34),
                       (cx + 13, ay - 12), (cx + 26, ay - 24), (cx + 26, ay + 4)],
                      fill=gold, outline=(150, 100, 20))
        d.text((x0 + 156, 136), _plain(names[uid], 13), font=_font(26, True), fill=(255, 255, 255))
        d.text((x0 + 156, 172), str(eff), font=_font(56, True), fill=col)
        d.text((x0 + 156, 242), f"{int(duel[score_key])} ochko + {int(duel[power_key])} kuch",
               font=_font(15), fill=(185, 200, 235))
        d.text((x0 + 24, 268), "Garov: " + fmt_short(int(duel[stake_key])), font=_font(24, True), fill=gold)
        d.rounded_rectangle((x0 + 24, 306, x0 + 336, 340), radius=12, fill=col)
        d.text((x0 + 180, 323), status, font=_font(20, True), fill=(10, 20, 40), anchor="mm")

    pot = int(duel["challenger_stake"]) + int(duel["opponent_stake"])
    d.ellipse((440, 150, 520, 230), fill=(20, 30, 70), outline=(255, 255, 255), width=3)
    d.text((480, 190), "VS", font=_font(30, True), fill=(255, 255, 255), anchor="mm")
    d.text((480, 266), "BANK", font=_font(16), fill=(190, 200, 235), anchor="mm")
    d.text((480, 302), fmt_short(pot), font=_font(36, True), fill=gold, anchor="mm")

    total = c_eff + o_eff
    frac = c_eff / total if total else 0.5
    bx0, bx1, by0, by1 = 80, 880, 396, 420
    d.text((W // 2, 382), f"{_plain(names[cid], 12)}  {c_eff} : {o_eff}  {_plain(names[oid], 12)}",
           font=_font(17, True), fill=(220, 232, 255), anchor="mm")
    d.rounded_rectangle((bx0, by0, bx1, by1), radius=12, fill=side_colors[2])
    split = int(bx0 + (bx1 - bx0) * frac)
    if split > bx0 + 8:
        d.rounded_rectangle((bx0, by0, split, by1), radius=12, fill=side_colors[1])
    d.line((split, by0 - 5, split, by1 + 5), fill=(255, 255, 255), width=3)

    if finished:
        footer = "Garovlar hisoblab bo‘lindi"
    else:
        left = max(0, min(1.0, (int(duel["ends_at"]) - now_ts) / PVP_MAX_SECONDS))
        d.rounded_rectangle((60, 470, 900, 484), radius=7, fill=(30, 45, 95))
        if left > 0.01:
            d.rounded_rectangle((60, 470, 60 + int(840 * left), 484), radius=7, fill=gold)
        footer = "Minimum 1 soat · maksimum 3 soat · garov qo‘shilsa vaqt uzayadi"
    d.text((W // 2, 512), footer, font=_font(16), fill=(170, 190, 230), anchor="mm")

    # 4K output for PvP panels. Detail quality depends on source background/avatar assets.
    img = img.resize((3840, 2160), Image.LANCZOS)
    out = BytesIO()
    img.save(out, format="JPEG", quality=90, optimize=True, progressive=True)
    out.seek(0)
    out.name = "duel.jpg"
    return out


def update_duel_panel(duel_id, note="", new_message=False):
    """Duel panelini (rasm + matn + tugmalar) yangilaydi; bir vaqtda faqat bitta oqim."""
    with panel_lock(("duel", duel_id)):
        with db() as c:
            duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
        if not duel:
            return
        names = duel_names(duel)
        active = duel["status"] == "active"
        caption = duel_caption(duel, names, note)
        markup = duel_markup(duel_id) if active else None
        card = None
        if PIL_OK:
            try:
                avatars = {uid: cached_avatar(uid) for uid in names}
                card = render_duel_card(duel, names, avatars, int(time.time()))
            except Exception:
                log.exception("Duel rasmi yaratilmadi")
        chat_id = int(duel["chat_id"])
        panel_id = int(duel["panel_message_id"] or 0)
        _duel_last_refresh[duel_id] = time.monotonic()
        if panel_id and not new_message:
            try:
                if card is not None:
                    bot.edit_message_media(
                        types.InputMediaPhoto(card, caption=caption, parse_mode="HTML"),
                        chat_id, panel_id, reply_markup=markup,
                    )
                else:
                    bot.edit_message_text(caption, chat_id, panel_id, reply_markup=markup)
                return
            except apihelper.ApiTelegramException as exc:
                if "not modified" in str(exc).lower():
                    return
                log.warning("Duel panelini tahrirlab bo‘lmadi, yangisi yuboriladi: %s", exc)
            except Exception:
                log.exception("Duel panelini tahrirlashda xato")
        try:
            if card is not None:
                card.seek(0)
                sent = bot.send_photo(chat_id, card, caption=caption, reply_markup=markup)
            else:
                sent = bot.send_message(chat_id, caption, reply_markup=markup)
            with db() as c:
                c.execute("UPDATE duels SET panel_message_id=? WHERE duel_id=?", (sent.message_id, duel_id))
        except Exception:
            log.exception("Duel paneli yuborilmadi")


def update_duel_dm_panels(duel_id, note="", new_message=False):
    """Mirror the PvP menu into both players' bot chats; failures never break group play."""
    with db() as c:
        duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
    if not duel:
        return
    names = duel_names(duel)
    caption = duel_caption(duel, names, note)
    markup = duel_markup(duel_id) if duel["status"] == "active" else None
    participants = (
        (int(duel["challenger_id"]), "challenger_dm_message_id"),
        (int(duel["opponent_id"]), "opponent_dm_message_id"),
    )
    for user_id, column in participants:
        message_id = int(duel[column] or 0)
        try:
            if message_id and not new_message:
                try:
                    bot.edit_message_text(caption, user_id, message_id, parse_mode="HTML", reply_markup=markup)
                    continue
                except apihelper.ApiTelegramException as exc:
                    if "not modified" in str(exc).lower():
                        continue
            sent = bot.send_message(user_id, caption, reply_markup=markup)
            with db() as c:
                c.execute(f"UPDATE duels SET {column}=? WHERE duel_id=?", (sent.message_id, duel_id))
        except Exception:
            log.info("PvP DM panel yuborilmadi: duel=%s user=%s", duel_id, user_id)


def accept_duel(call, duel_id, accept=True):
    uid = call.from_user.id
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
        if not duel or duel["status"] != "pending":
            return bot.answer_callback_query(call.id, "Bu duel faol emas yoki allaqachon javob berilgan.", show_alert=True)
        if uid != int(duel["opponent_id"]):
            return bot.answer_callback_query(call.id, "Bu taklif sizga yuborilmagan.", show_alert=True)
        if int(duel["expires_at"]) < now:
            c.execute("UPDATE duels SET status='expired' WHERE duel_id=?", (duel_id,))
            return bot.answer_callback_query(call.id, "Duel taklifi muddati tugagan.", show_alert=True)
        if not accept:
            c.execute("UPDATE duels SET status='rejected' WHERE duel_id=?", (duel_id,))
        else:
            challenger_power = duel_power_for_user(c, int(duel["challenger_id"]))
            opponent_power = duel_power_for_user(c, int(duel["opponent_id"]))
            c.execute(
                "UPDATE duels SET status='active',challenger_power=?,opponent_power=?,started_at=?,ends_at=?,max_end=? "
                "WHERE duel_id=?",
                (challenger_power, opponent_power, now, now + PVP_MIN_SECONDS, now + PVP_MAX_SECONDS, duel_id),
            )
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    if not accept:
        bot.answer_callback_query(call.id, "Duel rad etildi.")
        return bot.send_message(call.message.chat.id, "❎ Duel taklifi rad etildi.")
    bot.answer_callback_query(call.id, "Duel boshlandi!")
    start_note = "❄️ Duel boshlandi! Birinchi o‘yinchi yurish qiladi, keyin navbat raqibiga o‘tadi."
    update_duel_panel(duel_id, note=start_note, new_message=True)
    update_duel_dm_panels(duel_id, note=start_note, new_message=True)


def submit_duel_move(call, duel_id, choice):
    uid = call.from_user.id
    now = int(time.time())
    if choice not in DUEL_CHOICES:
        return bot.answer_callback_query(call.id, "Tanlov noto‘g‘ri.", show_alert=True)
    waiting = False
    note = ""
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
        if not duel or duel["status"] != "active":
            return bot.answer_callback_query(call.id, "Duel faol emas.", show_alert=True)
        if now >= int(duel["ends_at"]):
            return bot.answer_callback_query(call.id, "Duel vaqti tugadi, natija e’lon qilinmoqda.", show_alert=True)
        if uid == int(duel["challenger_id"]):
            col = "challenger_choice"
        elif uid == int(duel["opponent_id"]):
            col = "opponent_choice"
        else:
            return bot.answer_callback_query(call.id, "Siz bu duel ishtirokchisi emassiz.", show_alert=True)
        if duel[col]:
            return bot.answer_callback_query(call.id, "Bu raunddagi tanlovingiz saqlangan. Raqibingizni kuting.", show_alert=True)
        c.execute(f"UPDATE duels SET {col}=? WHERE duel_id=?", (choice, duel_id))
        duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
        if not duel["challenger_choice"] or not duel["opponent_choice"]:
            waiting = True
        else:
            cs, os_ = int(duel["challenger_score"]), int(duel["opponent_score"])
            a, b = duel["challenger_choice"], duel["opponent_choice"]
            rows = c.execute(
                "SELECT user_id,first_name FROM users WHERE user_id IN (?,?)",
                (duel["challenger_id"], duel["opponent_id"]),
            ).fetchall()
            nm = {int(r["user_id"]): safe(r["first_name"] or "O‘yinchi") for r in rows}
            c_name = nm.get(int(duel["challenger_id"]), "O‘yinchi")
            o_name = nm.get(int(duel["opponent_id"]), "O‘yinchi")
            if a == b:
                note = f"🤝 Raund durang: {DUEL_CHOICES[a]} — {DUEL_CHOICES[b]}"
            elif DUEL_BEATS[a] == b:
                cs += 1
                note = f"🔵 {c_name} raundni oldi: {DUEL_CHOICES[a]} > {DUEL_CHOICES[b]}"
            else:
                os_ += 1
                note = f"🟠 {o_name} raundni oldi: {DUEL_CHOICES[b]} > {DUEL_CHOICES[a]}"
            c.execute(
                "UPDATE duels SET round_no=round_no+1,challenger_score=?,opponent_score=?,"
                "challenger_choice='',opponent_choice='',last_result=? WHERE duel_id=?",
                (cs, os_, note, duel_id),
            )
    if waiting:
        waiting_note = f"⌛ {safe(call.from_user.first_name or 'O‘yinchi')} yurish qildi. Endi raqib navbati."
        bot.answer_callback_query(call.id, "Tanlov qabul qilindi. Navbat raqibingizda.")
        update_duel_panel(duel_id, note=waiting_note)
        update_duel_dm_panels(duel_id, note=waiting_note)
        return
    bot.answer_callback_query(call.id, "Raund yakunlandi!")
    update_duel_panel(duel_id, note=note)
    update_duel_dm_panels(duel_id, note=note)


def duel_deposit(call, duel_id, amount):
    """Garov qo'shish: pul balansdan darhol olib qo'yiladi (balansdan kamayadi, duel davomida boshqa o'yinlar ham o'ynaladi), vaqt uzayadi."""
    uid = call.from_user.id
    now = int(time.time())
    if amount not in DUEL_DEPOSITS:
        return bot.answer_callback_query(call.id, "Noto‘g‘ri miqdor.", show_alert=True)
    error = None
    extended_to = 0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        duel = c.execute("SELECT * FROM duels WHERE duel_id=?", (duel_id,)).fetchone()
        if not duel or duel["status"] != "active":
            error = "Duel faol emas."
        elif now >= int(duel["ends_at"]):
            error = "Duel vaqti tugadi, garov qabul qilinmaydi."
        elif uid == int(duel["challenger_id"]):
            col = "challenger_stake"
        elif uid == int(duel["opponent_id"]):
            col = "opponent_stake"
        else:
            error = "Garovni faqat duel ishtirokchilari qo‘sha oladi."
        if not error and int(duel[col]) + amount > DUEL_MAX_STAKE:
            error = f"Bir o‘yinchining garovi {fmt(DUEL_MAX_STAKE)} dan oshmasin."
        if not error:
            cur = c.execute(
                "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?", (amount, uid, amount)
            )
            if not cur.rowcount:
                error = f"{bal_name()} yetarli emas."
        if not error:
            extended_to = min(int(duel["max_end"]), int(duel["ends_at"]) + PVP_EXTEND_SECONDS)
            c.execute(
                f"UPDATE duels SET {col}={col}+?, ends_at=? WHERE duel_id=?", (amount, extended_to, duel_id)
            )
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (uid, -amount, f"PvP garov #{duel_id}", datetime.now().isoformat(timespec="seconds")),
            )
    if error:
        return bot.answer_callback_query(call.id, error, show_alert=True)
    deposit_note = f"💰 {safe(call.from_user.first_name or 'O‘yinchi')} {fmt(amount)} garov qo‘shdi."
    bot.answer_callback_query(call.id, f"💰 {fmt(amount)} garov qo‘shildi. Vaqt uzaydi.")
    update_duel_panel(duel_id, note=deposit_note)
    update_duel_dm_panels(duel_id, note=deposit_note)


def finalize_duel(duel_id):
    """Vaqti tugagan duelni yakunlaydi: g'olib bankni oladi, yutqazgan garovi qaytarilmaydi."""
    now = int(time.time())
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        duel = c.execute("SELECT * FROM duels WHERE duel_id=? AND status='active'", (duel_id,)).fetchone()
        if not duel or int(duel["ends_at"]) > now:
            return None
        c_eff, o_eff, leader = duel_scores(duel)
        cid, oid = int(duel["challenger_id"]), int(duel["opponent_id"])
        cstake, ostake = int(duel["challenger_stake"]), int(duel["opponent_stake"])
        pot = cstake + ostake
        winner_id = cid if leader == 1 else oid if leader == 2 else 0
        stamp = datetime.now().isoformat(timespec="seconds")

        def credit(user_id, amount, reason):
            c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
            c.execute(
                "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                (user_id, amount, reason, stamp),
            )

        if winner_id:
            if pot > 0:
                credit(winner_id, pot, f"PvP yutuq #{duel_id}")
        else:
            for user_id, stake in ((cid, cstake), (oid, ostake)):
                if stake > 0:
                    credit(user_id, stake, f"PvP durang, garov qaytdi #{duel_id}")
        c.execute("UPDATE duels SET status='completed' WHERE duel_id=?", (duel_id,))
        c.execute("UPDATE users SET games_played=games_played+1 WHERE user_id IN (?,?)", (cid, oid))
        if winner_id:
            c.execute("UPDATE users SET wins=wins+1 WHERE user_id=?", (winner_id,))
    return {
        "duel_id": duel_id, "chat_id": int(duel["chat_id"]), "winner_id": winner_id, "pot": pot,
        "c_eff": c_eff, "o_eff": o_eff, "cid": cid, "oid": oid, "cstake": cstake, "ostake": ostake,
    }


def announce_duel_end(info):
    update_duel_panel(info["duel_id"])
    update_duel_dm_panels(info["duel_id"])
    with db() as c:
        rows = c.execute(
            "SELECT user_id,first_name FROM users WHERE user_id IN (?,?)", (info["cid"], info["oid"])
        ).fetchall()
    nm = {int(r["user_id"]): safe(r["first_name"] or "O‘yinchi") for r in rows}
    if info["winner_id"]:
        loser_id = info["oid"] if info["winner_id"] == info["cid"] else info["cid"]
        text = (
            f"🏆 <b>{nm.get(info['winner_id'], 'G‘olib')}</b> duelda g‘olib bo‘ldi! "
            f"({info['c_eff']} : {info['o_eff']})\n"
        )
        if info["pot"]:
            text += f"💰 Bank <b>{fmt(info['pot'])} {safe(bal_name())}</b> g‘olibga o‘tdi.\n"
            text += f"💔 {nm.get(loser_id, 'Yutqazgan')} ning garovi qaytarilmadi."
        else:
            text += "Garov qo‘yilmagani uchun balans o‘zgarmadi."
    else:
        text = "🤝 Duel durang bilan yakunlandi."
        if info["pot"]:
            text += " Qo‘yilgan garovlar egalariga qaytarildi."
    bot.send_message(info["chat_id"], text)


def duel_maintenance():
    now = int(time.time())
    with db() as c:
        c.execute("UPDATE duels SET status='expired' WHERE status='pending' AND expires_at<?", (now,))
        due = [int(r["duel_id"]) for r in c.execute(
            "SELECT duel_id FROM duels WHERE status='active' AND ends_at>0 AND ends_at<=?", (now,)
        ).fetchall()]
        live = [int(r["duel_id"]) for r in c.execute(
            "SELECT duel_id FROM duels WHERE status='active' AND ends_at>?", (now,)
        ).fetchall()]
    for duel_id in due:
        try:
            info = finalize_duel(duel_id)
            if info:
                announce_duel_end(info)
        except Exception:
            log.exception("Duelni yakunlashda xato: %s", duel_id)
    for duel_id in live:
        # Qolgan vaqt rasmda yangilanib tursin
        if time.monotonic() - _duel_last_refresh.get(duel_id, 0) >= DUEL_PANEL_REFRESH:
            try:
                update_duel_panel(duel_id)
            except Exception:
                log.exception("Duel panelini yangilashda xato: %s", duel_id)


# ---------------------------------------------------------------------------
# GURUH EVENTLARI — har 2 soatda 4 ta sandiq
# ---------------------------------------------------------------------------
EVENT_INTERVAL = 2 * 3600
EVENT_DURATION = 5 * 60
EVENT_BOX_COUNT = 4
CHEST_COOLDOWN_MS = 6000
EVENT_REWARDS = (100, 150, 200, 250, 300, 400, 500, 750, 1000)   # kichik mukofotlar
CHEST_COLORS = ((205, 120, 60), (90, 160, 230), (170, 100, 220), (90, 200, 140))
_known_event_chats = set()
_chest_last_tick = {}


def register_event_chat(chat, enabled=None):
    """Guruhni event ro'yxatiga qo'shadi (private chatlar e'tiborga olinmaydi)."""
    try:
        if getattr(chat, "type", "") not in ("group", "supergroup"):
            return
        cid = int(chat.id)
        if enabled is None and cid in _known_event_chats:
            return
        now = int(time.time())
        title = (getattr(chat, "title", "") or "")[:100]
        first_due = now - EVENT_INTERVAL
        with db() as c:
            c.execute(
                "INSERT OR IGNORE INTO event_chats(chat_id,title,enabled,last_event_at) VALUES(?,?,1,?)",
                (cid, title, first_due),
            )
            if enabled is not None:
                # /event_on and bot-added events do not need a separate admin approval.
                c.execute(
                    "UPDATE event_chats SET enabled=?,title=?,last_event_at=? WHERE chat_id=?",
                    (1 if enabled else 0, title, first_due if enabled else now, cid),
                )
        _known_event_chats.add(cid)
    except Exception:
        log.exception("Event guruhini ro‘yxatga olishda xato")


@bot.my_chat_member_handler()
def my_chat_member_update(update):
    _LOCALIZATION_CONTEXT.user_id = None
    try:
        chat = update.chat
        if chat.type not in ("group", "supergroup"):
            return
        status = getattr(update.new_chat_member, "status", "")
        if status in ("member", "administrator"):
            register_event_chat(chat, enabled=True)
        elif status in ("left", "kicked"):
            register_event_chat(chat, enabled=False)
    except Exception:
        log.exception("my_chat_member xatosi")


def draw_chest(img, cx, base_y, w, color, opened=False):
    """Sandiqni Pillow shakllari bilan chizadi (yopiq yoki tillalar bilan ochiq)."""
    d = ImageDraw.Draw(img)
    h = int(w * 0.55)
    top = base_y - h
    left, right = cx - w // 2, cx + w // 2
    dark = tuple(int(v * 0.55) for v in color)
    light = tuple(min(255, int(v * 1.25)) for v in color)
    gold, gold_dark = (255, 214, 102), (170, 115, 25)
    d.ellipse((left - 8, base_y - 8, right + 8, base_y + 14), fill=(6, 10, 26))
    if opened:
        _glow(img, cx, top - 10, int(w * 0.55), gold, 130, 18)
        d = ImageDraw.Draw(img)
        d.polygon([(left + 6, top + 2), (right - 6, top + 2),
                   (right - 22, top - int(h * 0.62)), (left + 22, top - int(h * 0.62))],
                  fill=dark, outline=light)
    d.rounded_rectangle((left, top, right, base_y), radius=10, fill=color, outline=dark, width=4)
    d.line((left + 6, top + h // 2, right - 6, top + h // 2), fill=dark, width=3)
    for bx in (left + int(w * 0.2), right - int(w * 0.2)):
        d.rectangle((bx - 7, top, bx + 7, base_y), fill=gold, outline=gold_dark)
    if opened:
        for dx, dy, rr in ((-34, -6, 11), (-12, -14, 12), (14, -8, 12), (36, -4, 10),
                           (0, 2, 11), (-22, 4, 10), (24, 5, 10)):
            d.ellipse((cx + dx - rr, top + dy - rr // 2 - 4, cx + dx + rr, top + dy + rr // 2 - 4),
                      fill=gold, outline=gold_dark)
    else:
        lid = int(h * 0.62)
        d.pieslice((left, top - lid, right, top + lid), 180, 360, fill=light, outline=dark, width=4)
        for bx in (left + int(w * 0.2), right - int(w * 0.2)):
            d.rectangle((bx - 7, top - int(lid * 0.7), bx + 7, top), fill=gold)
        d.rounded_rectangle((cx - 14, top - 8, cx + 14, top + 26), radius=6, fill=gold, outline=gold_dark, width=2)
        d.ellipse((cx - 4, top + 3, cx + 4, top + 11), fill=(70, 45, 10))


def render_chest_card(ev, boxes, now_ts):
    W, H = 960, 440
    img = Image.new("RGB", (W, H))
    draw_asset_background(img, "chest_banner.jpg", "lights", shade=132)
    d = ImageDraw.Draw(img)
    active = ev["status"] == "active"
    d.text((W // 2, 42), "QISHKI SANDIQ EVENTI", font=_font(36, True), fill=(255, 235, 170), anchor="mm")
    sub = ("Qolgan vaqt  " + minute_clock(int(ev["ends_at"]) - now_ts)) if active else "Event tugadi"
    d.text((W // 2, 84), sub, font=_font(22), fill=(200, 225, 255), anchor="mm")
    for i, b in enumerate(boxes):
        cx = 150 + i * 220
        opened = bool(b["opened_by"])
        draw_chest(img, cx, 280, 150, CHEST_COLORS[i % len(CHEST_COLORS)], opened)
        d = ImageDraw.Draw(img)
        d.text((cx, 314), f"{b['box_no']}-sandiq", font=_font(20, True), fill=(255, 255, 255), anchor="mm")
        if opened:
            d.text((cx, 346), "+" + fmt_short(b["reward"]), font=_font(28, True), fill=(255, 214, 102), anchor="mm")
            d.text((cx, 376), _plain(b["opener_name"], 12), font=_font(17), fill=(200, 225, 255), anchor="mm")
        elif active:
            d.text((cx, 346), "?", font=_font(28, True), fill=(200, 210, 240), anchor="mm")
        else:
            d.text((cx, 346), "ochilmadi", font=_font(18), fill=(150, 160, 190), anchor="mm")
    if active:
        left = max(0.0, min(1.0, (int(ev["ends_at"]) - now_ts) / EVENT_DURATION))
        d.rounded_rectangle((60, 412, 900, 424), radius=6, fill=(40, 40, 90))
        if left > 0.01:
            d.rounded_rectangle((60, 412, 60 + int(840 * left), 424), radius=6, fill=(255, 214, 102))
    img = img.resize((3840, 1760), Image.LANCZOS)
    out = BytesIO()
    img.save(out, format="JPEG", quality=91, optimize=True, progressive=True)
    out.seek(0)
    out.name = "event.jpg"
    return out


def chest_caption(ev, boxes):
    now = int(time.time())
    active = ev["status"] == "active"
    opened = [b for b in boxes if b["opened_by"]]
    lines = ["🎁 <b>QISHKI SANDIQ EVENTI</b>", "━━━━━━━━━━━━━━━━━━"]
    if active:
        lines.append(f"⏳ Qolgan vaqt: <b>{minute_clock(int(ev['ends_at']) - now)}</b>")
    else:
        lines.append("🏁 <b>Event tugadi!</b>")
    lines.append(f"📦 Ochilgan sandiqlar: <b>{len(opened)}/{len(boxes)}</b>")
    for b in boxes:
        if b["opened_by"]:
            lines.append(f"✅ {b['box_no']}-sandiq: {safe(b['opener_name'])} — <b>+{fmt(b['reward'])} {safe(bal_name())}</b>")
        elif active:
            lines.append(f"🔒 {b['box_no']}-sandiq: yopiq")
        else:
            lines.append(f"❌ {b['box_no']}-sandiq: ochilmay qoldi")
    if active:
        lines.append("ℹ️ Har sandiqni faqat bitta o‘yinchi ocha oladi. Keyingi sandiqni ochish uchun 6 soniya kuting.")
    return "\n".join(lines)


def chest_markup(ev, boxes):
    k = types.InlineKeyboardMarkup(row_width=2)
    buttons = []
    for b in boxes:
        if b["opened_by"]:
            buttons.append(inline_button(f"✅ {b['box_no']} · {(b['opener_name'] or '')[:10]}", "chest:noop", "success"))
        else:
            buttons.append(inline_button(f"🎁 {b['box_no']}-sandiq", f"chest:{ev['event_id']}:{b['box_no']}", "primary"))
    k.add(*buttons, row_width=2)
    return k


def _load_chest(event_id):
    with db() as c:
        ev = c.execute("SELECT * FROM chest_events WHERE event_id=?", (event_id,)).fetchone()
        boxes = c.execute("SELECT * FROM chest_boxes WHERE event_id=? ORDER BY box_no", (event_id,)).fetchall()
    return ev, boxes


def update_chest_panel(event_id, caption_only=False):
    with panel_lock(("chest", event_id)):
        ev, boxes = _load_chest(event_id)
        if not ev or not int(ev["message_id"] or 0):
            return
        active = ev["status"] == "active"
        caption = chest_caption(ev, boxes)
        markup = chest_markup(ev, boxes) if active else None
        chat_id, message_id = int(ev["chat_id"]), int(ev["message_id"])
        _chest_last_tick[event_id] = time.monotonic()
        try:
            if caption_only:
                bot.edit_message_caption(caption, chat_id, message_id, parse_mode="HTML", reply_markup=markup)
                return
            if PIL_OK:
                card = render_chest_card(ev, boxes, int(time.time()))
                bot.edit_message_media(
                    types.InputMediaPhoto(card, caption=caption, parse_mode="HTML"),
                    chat_id, message_id, reply_markup=markup,
                )
            else:
                bot.edit_message_text(caption, chat_id, message_id, reply_markup=markup)
        except apihelper.ApiTelegramException as exc:
            if "not modified" not in str(exc).lower():
                log.warning("Event panelini tahrirlab bo‘lmadi: %s", exc)
        except Exception:
            log.exception("Event panelini yangilashda xato")


def start_chest_event(chat_id):
    now = int(time.time())
    rewards = [secrets.choice(EVENT_REWARDS) for _ in range(EVENT_BOX_COUNT)]
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        if c.execute("SELECT 1 FROM chest_events WHERE chat_id=? AND status='active'", (chat_id,)).fetchone():
            return False
        cur = c.execute(
            "INSERT INTO chest_events(chat_id,created_at,ends_at,status) VALUES(?,?,?,'active')",
            (chat_id, now, now + EVENT_DURATION),
        )
        event_id = cur.lastrowid
        for number, reward in enumerate(rewards, 1):
            c.execute("INSERT INTO chest_boxes(event_id,box_no,reward) VALUES(?,?,?)", (event_id, number, reward))
    with panel_lock(("chest", event_id)):
        ev, boxes = _load_chest(event_id)
        try:
            caption = chest_caption(ev, boxes)
            markup = chest_markup(ev, boxes)
            if PIL_OK:
                sent = bot.send_photo(chat_id, render_chest_card(ev, boxes, now), caption=caption, reply_markup=markup)
            else:
                sent = bot.send_message(chat_id, caption, reply_markup=markup)
        except apihelper.ApiTelegramException as exc:
            log.warning("Event yuborilmadi (%s): %s", chat_id, exc)
            with db() as c:
                c.execute("UPDATE chest_events SET status='finished' WHERE event_id=?", (event_id,))
                if getattr(exc, "error_code", None) in (400, 403):
                    c.execute("UPDATE event_chats SET enabled=0 WHERE chat_id=?", (chat_id,))
            return False
        except Exception:
            log.exception("Event yuborishda xato")
            with db() as c:
                c.execute("UPDATE chest_events SET status='finished' WHERE event_id=?", (event_id,))
            return False
        with db() as c:
            c.execute("UPDATE chest_events SET message_id=? WHERE event_id=?", (sent.message_id, event_id))
        _chest_last_tick[event_id] = time.monotonic()
    return True


def open_chest(call, event_id, box_no):
    user = call.from_user
    ensure_user(user)
    allowed, reason = check_user_access(user.id)
    if not allowed:
        return bot.answer_callback_query(call.id, reason, show_alert=True)
    now = int(time.time())
    now_ms = int(time.time() * 1000)
    stamp = datetime.now().isoformat(timespec="seconds")
    name = (user.first_name or "O‘yinchi")[:20]
    error = None
    reward = 0
    all_opened = False
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        ev = c.execute("SELECT * FROM chest_events WHERE event_id=? AND status='active'", (event_id,)).fetchone()
        box = c.execute(
            "SELECT * FROM chest_boxes WHERE event_id=? AND box_no=?", (event_id, box_no)
        ).fetchone()
        if not ev or int(ev["ends_at"]) <= now:
            error = "⌛ Bu event tugagan."
        elif not box:
            error = "Sandiq topilmadi."
        elif box["opened_by"]:
            error = "❌ Bu sandiqni boshqa o‘yinchi allaqachon ochgan."
        else:
            cd = c.execute(
                "SELECT last_open_ms FROM chest_cooldowns WHERE user_id=?", (user.id,)
            ).fetchone()
            wait_ms = CHEST_COOLDOWN_MS - (now_ms - int(cd["last_open_ms"])) if cd else 0
            if wait_ms > 0:
                error = f"⏳ Keyingi sandiqni ochish uchun {math.ceil(wait_ms / 1000)} soniya kuting."
            else:
                reward = int(box["reward"])
                c.execute(
                    "UPDATE chest_boxes SET opened_by=?,opener_name=?,opened_at=? "
                    "WHERE event_id=? AND box_no=? AND opened_by IS NULL",
                    (user.id, name, now, event_id, box_no),
                )
                c.execute(
                    "INSERT INTO chest_cooldowns(user_id,last_open_ms) VALUES(?,?) "
                    "ON CONFLICT(user_id) DO UPDATE SET last_open_ms=excluded.last_open_ms",
                    (user.id, now_ms),
                )
                c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (reward, user.id))
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (user.id, reward, f"Event sandig‘i #{event_id}", stamp),
                )
                left = c.execute(
                    "SELECT COUNT(*) n FROM chest_boxes WHERE event_id=? AND opened_by IS NULL", (event_id,)
                ).fetchone()["n"]
                all_opened = left == 0
    if error:
        return bot.answer_callback_query(call.id, error, show_alert=True)
    bot.answer_callback_query(call.id, f"🎉 +{fmt(reward)} {bal_name()}!")
    if all_opened:
        finish_chest_event(event_id)
    else:
        update_chest_panel(event_id)


def finish_chest_event(event_id):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        ev = c.execute("SELECT 1 FROM chest_events WHERE event_id=? AND status='active'", (event_id,)).fetchone()
        if not ev:
            return
        c.execute("UPDATE chest_events SET status='finished' WHERE event_id=?", (event_id,))
    _chest_last_tick.pop(event_id, None)
    update_chest_panel(event_id)


def chest_maintenance():
    now = int(time.time())
    with db() as c:
        rows = c.execute(
            "SELECT event_id,ends_at FROM chest_events WHERE status='active'"
        ).fetchall()
    for row in rows:
        event_id = int(row["event_id"])
        try:
            if int(row["ends_at"]) <= now:
                finish_chest_event(event_id)
            elif time.monotonic() - _chest_last_tick.get(event_id, 0) >= 30:
                update_chest_panel(event_id, caption_only=True)
        except Exception:
            log.exception("Event holatini yangilashda xato: %s", event_id)


def schedule_chest_events():
    now = int(time.time())
    with db() as c:
        rows = c.execute(
            "SELECT chat_id FROM event_chats WHERE enabled=1 AND last_event_at<=? "
            "AND NOT EXISTS (SELECT 1 FROM chest_events e WHERE e.chat_id=event_chats.chat_id AND e.status='active')",
            (now - EVENT_INTERVAL,),
        ).fetchall()
    for row in rows:
        chat_id = int(row["chat_id"])
        try:
            if start_chest_event(chat_id):
                with db() as c:
                    c.execute("UPDATE event_chats SET last_event_at=? WHERE chat_id=?", (now, chat_id))
        except Exception:
            log.exception("Eventni boshlashda xato: %s", chat_id)


def event_command(message, command):
    chat = message.chat
    if chat.type not in ("group", "supergroup"):
        return bot.reply_to(message, "🎁 Eventlar faqat Telegram guruhlarida ishlaydi.")
    uid = message.from_user.id
    if command == "/event_now":
        if not is_admin(uid):
            return bot.reply_to(message, "⛔ Bu buyruq faqat bot adminlari uchun.")
    else:
        allowed = is_admin(uid)
        if not allowed:
            try:
                allowed = bot.get_chat_member(chat.id, uid).status in ("creator", "administrator")
            except Exception:
                allowed = False
        if not allowed:
            return bot.reply_to(message, "⛔ Eventlarni faqat guruh adminlari yoqib/o‘chira oladi.")
    register_event_chat(chat)
    if command == "/event_on":
        register_event_chat(chat, enabled=True)
        return bot.reply_to(message, "✅ Guruhda eventlar yoqildi. Har 2 soatda sandiq eventi chiqadi.")
    if command == "/event_off":
        register_event_chat(chat, enabled=False)
        return bot.reply_to(message, "🔕 Guruhda eventlar o‘chirildi.")
    if not start_chest_event(chat.id):
        bot.reply_to(message, "ℹ️ Bu guruhda event allaqachon davom etmoqda yoki yuborib bo‘lmadi.")


def background_loop():
    """PvP yakuni, sandiq eventlari va ularning taymerlari uchun fon oqimi."""
    while True:
        try:
            duel_maintenance()
            chest_maintenance()
            schedule_chest_events()
        except Exception:
            log.exception("Fon vazifasida xato")
        time.sleep(5)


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


def group_game_guard(key_builder):
    """A single instance of each minigame may run in a group/channel at a time."""
    def decorate(func):
        @wraps(func)
        def wrapped(message, *args, **kwargs):
            chat = getattr(message, "chat", None)
            chat_type = getattr(chat, "type", "")
            if chat is None or chat_type not in ("group", "supergroup", "channel"):
                return func(message, *args, **kwargs)
            user = getattr(message, "from_user", None)
            if user is None:
                return bot.send_message(chat.id, "Anonim o‘yinchi profilini aniqlab bo‘lmadi.")
            chat_id, user_id = int(chat.id), int(user.id)
            game_key = str(key_builder(message, *args, **kwargs))[:64]
            now = int(time.time())
            active = None
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                # A crashed process must not permanently lock a group's game.
                c.execute("DELETE FROM group_game_locks WHERE started_at<?", (now - 300,))
                active = c.execute(
                    "SELECT user_id,started_at FROM group_game_locks WHERE chat_id=? AND game_key=?",
                    (chat_id, game_key),
                ).fetchone()
                if active is None:
                    c.execute(
                        "INSERT INTO group_game_locks(chat_id,game_key,user_id,started_at) VALUES(?,?,?,?)",
                        (chat_id, game_key, user_id, now),
                    )
            if active is not None:
                label = "Siz" if int(active["user_id"]) == user_id else "Boshqa o‘yinchi"
                return bot.send_message(
                    chat_id,
                    f"⏳ {label} shu o‘yinni tugatmaguncha guruhda <b>{safe(game_key)}</b> qayta boshlanmaydi.\n"
                    "Shaxsiy bot chatida esa bemalol o‘ynash mumkin.",
                )
            try:
                return func(message, *args, **kwargs)
            finally:
                with db() as c:
                    c.execute(
                        "DELETE FROM group_game_locks WHERE chat_id=? AND game_key=? AND user_id=?",
                        (chat_id, game_key, user_id),
                    )
        return wrapped
    return decorate


def _pick_bandit_final_symbols(symbols_pool):
    """Yutish ehtimolini ~12.5% (har 8 o'yindan 1 tasida) qilib yakuniy belgilarni tanlaydi."""
    # Har 8 o'yindan 1 tasida yutuq kombinatsiya (masalan 2 ta 💎 yoki 2 ta 🍒)
    if secrets.randbelow(8) == 0:
        win_sym = secrets.choice(["💎", "🍒"])
        others = [s for s in symbols_pool if s != win_sym] or [win_sym]
        return [win_sym, win_sym, secrets.choice(others)]

    # Qolgan ~87.5% (~75% oddiy yutqazish, ~12.5% suyak): yutqazish kombinatsiyasi
    losing_sets = [
        ["🍒", "🌙", "💎"],
        ["🌙", "🍒", "☀️"],
        ["💎", "🌙", "🍒"],
        ["🍒", "☀️", "🌙"],
        ["🌙", "💎", "🍒"],
        ["🦴", "🍒", "🌙"],
    ]
    return list(secrets.choice(losing_sets))


@group_game_guard(lambda message, *args, **kwargs: "bandit")
def play_bandit(message, base=100):
    if not ENABLE_BALANCE_WAGER_GAMES:
        return bot.reply_to(message, '🎮 Balans tikiladigan tasodifiy o‘yinlar o‘chirilgan. ')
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
    non_bone_pool = [s for s in animation_pool if s != "🦴"] or ["🍒", "🌙", "💎"]

    final_symbols = _pick_bandit_final_symbols(symbols_pool)
    seconds = animation_seconds()
    status = bot.send_message(
        message.chat.id,
        "🎰 <b>HREKO CASIC · BANDIT</b>\n\n┃  🎰  │  🎰  │  🎰  ┃",
    )

    for tick in range(seconds):
        if tick == seconds - 1:
            current = list(final_symbols)
        else:
            # Tezlik bilan aylanishda suyak chiqsa ayrilmaydi; boshqa belgi o'rniga suyak qo'yiladi
            current = [secrets.choice(animation_pool) for _ in range(3)]
            if "🦴" not in current:
                bone_slot = secrets.randbelow(3)
                current[bone_slot] = "🦴"
            # Animatsiya paytida yutuq kombinatsiyasi bo'lmasligi uchun barcha belgilar farqli qilinadi
            if len(set(current)) < 3:
                used = set()
                fast_roll = []
                for s in current:
                    if s == "🦴" and "🦴" not in used:
                        fast_roll.append("🦴")
                        used.add("🦴")
                    else:
                        candidates = [x for x in non_bone_pool if x not in used]
                        pick = secrets.choice(candidates if candidates else non_bone_pool)
                        fast_roll.append(pick)
                        used.add(pick)
                current = fast_roll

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
    if not ENABLE_BALANCE_WAGER_GAMES:
        return bot.reply_to(message, '🎮 Balans tikiladigan tasodifiy o‘yinlar o‘chirilgan. ')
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


@group_game_guard(lambda message, game_name, *args, **kwargs: str(game_name))
def play_dice_game(message, game_name, base=100):
    if not ENABLE_BALANCE_WAGER_GAMES:
        return bot.reply_to(message, '🎮 Balans tikiladigan tasodifiy o‘yinlar o‘chirilgan. ')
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


@group_game_guard(lambda message, slug, *args, **kwargs: "custom:" + str(slug))
def play_custom_game(message, slug, base=100):
    if not ENABLE_BALANCE_WAGER_GAMES:
        return bot.reply_to(message, '🎮 Balans tikiladigan tasodifiy o‘yinlar o‘chirilgan. ')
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
            "SELECT l.listing_id,l.seller_id,l.quantity,l.price,it.emoji,it.name,it.image_file_id,u.first_name "
            "FROM market_listings l JOIN items it ON it.item_id=l.item_id "
            "JOIN users u ON u.user_id=l.seller_id WHERE l.status='open' "
            "ORDER BY l.listing_id DESC LIMIT 20"
        ).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🛒 <b>O‘YINCHILAR BOZORI</b>\nHozircha sotuvda buyum yo‘q. Inventardan /sell orqali e’lon qo‘ying.")
    bot.send_message(chat_id, "🛒 <b>HREKO BOZORI · WINTER 1.3</b>\nHar bir e’lon faqat o‘z buyumining rasmini ko‘rsatadi.")
    for row in rows:
        caption = (
            f"{row['emoji']} <b>{safe(row['name'])}</b> ×{row['quantity']}\n"
            f"👤 Sotuvchi: {safe(row['first_name'])}\n"
            f"💠 Narx: <b>{fmt(row['price'])} {safe(bal_name())}</b>\n"
            f"🆔 E’lon: <code>#{row['listing_id']}</code>"
        )
        markup = types.InlineKeyboardMarkup(row_width=1)
        markup.add(inline_button("🛍 Sotib olish", f"marketbuy:{row['listing_id']}", "success"))
        try:
            animation = item_animation_path(row["name"], row["item_id"])
            preview = item_asset_path(row["name"], row["item_id"])
            if animation:
                with open(animation, "rb") as media:
                    bot.send_animation(chat_id, media, caption=caption, reply_markup=markup)
            elif preview:
                with open(preview, "rb") as photo:
                    bot.send_photo(chat_id, photo, caption=caption, reply_markup=markup)
            elif row["image_file_id"]:
                bot.send_photo(chat_id, row["image_file_id"], caption=caption, reply_markup=markup)
            else:
                bot.send_message(chat_id, caption + "\n🖼 Bu buyum uchun rasm biriktirilmagan.", reply_markup=markup)
        except Exception:
            log.exception("Bozor kartasi yuborilmadi: %s", row["listing_id"])
            bot.send_message(chat_id, caption, reply_markup=markup)


def create_listing(message, item_id, quantity, price):
    uid = message.from_user.id
    item_id, quantity, price = int(item_id), int(quantity), int(price)
    if quantity < 1 or price < 1 or quantity > 10000 or price > 1_000_000_000_000:
        return bot.reply_to(message, "❌ Miqdor 1–10 000, narx 1–1 000 000 000 000 oralig‘ida bo‘lsin.")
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
    _LOCALIZATION_CONTEXT.user_id = int(call.from_user.id)
    _CALLBACK_USER_IDS[str(call.id)] = int(call.from_user.id)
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
    _LOCALIZATION_CONTEXT.user_id = int(query.from_user.id)
    _PRECHECKOUT_USER_IDS[str(query.id)] = int(query.from_user.id)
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
    _LOCALIZATION_CONTEXT.user_id = int(message.from_user.id)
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
        "item": f"Format: <code>EMOJI|NOMI|NARX|TAVSIF</code>. Minimal narx {fmt(MIN_ITEM_PRICE)}.",
        "itemphoto": "Avval buyum ID raqamini yuboring. Keyin o‘sha buyum uchun rasm yuborasiz.",
        "referral": "Har bir yangi referal uchun mukofot miqdorini yuboring. 0 — referal bonusini o‘chirish.",
        "bg": "Format: <code>EMOJI|NOMI|NARX|STYLE|TAVSIF</code>. STYLE: aurora, dragon, anime, forest, lights, castle, neon, galaxy, gold, sakura, mountain, stars, night, fire, crystal, village.",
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
    bot.register_next_step_handler(sent, lambda reply: admin_step_handler(reply, action))


def _save_item_photo_file(item_id, file_id):
    """Save a copy of an admin-uploaded item photo under assets/items/custom_<id>.jpg."""
    try:
        info = bot.get_file(file_id)
        data = bot.download_file(info.file_path)
        if not data:
            return
        os.makedirs(asset_path("items"), exist_ok=True)
        dest = asset_path("items", f"custom_{int(item_id)}.jpg")
        if PIL_OK:
            img = ImageOps.fit(Image.open(BytesIO(data)).convert("RGB"), (512, 512), method=Image.LANCZOS)
            img.save(dest, format="JPEG", quality=92)
        else:
            with open(dest, "wb") as handle:
                handle.write(data)
    except Exception:
        log.exception("Buyum rasmini faylga saqlashda xato: item_id=%s", item_id)


def admin_photo_step(message, item_id):
    if not is_admin(message.from_user.id):
        return
    if not message.photo:
        bot.reply_to(message, "❌ Rasm yuborilmadi. Buyum uchun rasm yuboring.")
        return
    file_id = message.photo[-1].file_id
    with db() as c:
        row = c.execute("SELECT name FROM items WHERE item_id=?", (item_id,)).fetchone()
        if not row:
            bot.reply_to(message, "❌ Buyum topilmadi.")
            return
        c.execute("UPDATE items SET image_file_id=? WHERE item_id=?", (file_id, item_id))
    _save_item_photo_file(item_id, file_id)
    admin_log(message.from_user.id, f"Buyum #{item_id} rasmi yangilandi")
    bot.reply_to(message, f"✅ <b>{safe(row['name'])}</b> (ID: <code>{item_id}</code>) uchun rasm saqlandi!")


def admin_step_handler(message, action):
    admin_id = message.from_user.id
    if not is_admin(admin_id):
        return
    text = (message.text or "").strip()
    if not text:
        return bot.reply_to(message, "❌ Bo‘sh qiymat yuborildi.")
    try:
        if action in ("add", "take"):
            parts = text.split()
            if len(parts) != 2 or not parts[0].isdigit():
                return bot.reply_to(message, "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>")
            target_id, amount = int(parts[0]), int(parts[1])
            if amount < 1 or amount > 1_000_000_000_000:
                return bot.reply_to(message, "Miqdor 1 dan 1 000 000 000 000 gacha bo‘lsin.")
            delta = amount if action == "add" else -amount
            actual_delta, new_bal = change_balance(
                target_id, delta, f"Admin {admin_id}", allow_partial_deduct_to_zero=(action == "take")
            )
            admin_log(admin_id, f"{action.upper()} {amount} -> {target_id}")
            verb = "qo‘shildi" if action == "add" else "ayirildi"
            bot.reply_to(message, f"✅ {target_id} hisobidan/hisobiga <b>{fmt(abs(actual_delta))}</b> {verb}. Balans: <b>{fmt(new_bal)}</b>.")
            try:
                bot.send_message(target_id, f"💠 Admin hisobingizni o‘zgartirdi: <b>{actual_delta:+} {safe(bal_name())}</b>")
            except Exception:
                pass
        elif action == "promo":
            parts = text.split()
            if len(parts) != 3:
                return bot.reply_to(message, "Format: <code>KOD BALANS FOYDALANISH_SONI</code>")
            code = parts[0].upper()
            if not re.fullmatch(r"[A-Z0-9_-]{3,32}", code):
                return bot.reply_to(message, "Kod faqat lotin harflari va raqamlardan iborat bo‘lsin (3–32).")
            amount, uses = int(parts[1]), int(parts[2])
            if amount < 1 or uses < 1 or uses > 1_000_000:
                return bot.reply_to(message, "Miqdor va foydalanish soni 1 dan katta bo‘lsin.")
            with db() as c:
                c.execute(
                    "INSERT INTO promos(code,amount,uses_left,active) VALUES(?,?,?,1) "
                    "ON CONFLICT(code) DO UPDATE SET amount=excluded.amount,uses_left=excluded.uses_left,active=1",
                    (code, amount, uses),
                )
            admin_log(admin_id, f"Promo {code}: {amount} x {uses}")
            bot.reply_to(message, f"✅ Promo yaratildi: <code>{code}</code> · +{fmt(amount)} · {uses} ta.")
        elif action == "channels":
            val = "" if text.lower() in ("off", "none", "0", "-") else ", ".join(_normalize_channel_list(text))
            set_setting("channel_list", val)
            with _sub_lock:
                _sub_cache.clear()
            admin_log(admin_id, "Majburiy kanallar: " + (val or "o‘chirildi"))
            bot.reply_to(message, "✅ Majburiy obuna kanallari yangilandi: " + (safe(val) or "o‘chirildi"))
        elif action == "bonuschannel":
            val = "" if text.lower() in ("off", "none", "0", "-") else ", ".join(_normalize_channel_list(text))
            set_setting("bonus_channel", val)
            with _sub_lock:
                _sub_cache.clear()
            admin_log(admin_id, "Bonus kanali: " + (val or "o‘chirildi"))
            bot.reply_to(message, "✅ Kunlik bonus kanali yangilandi: " + (safe(val) or "o‘chirildi"))
        elif action == "bonus":
            reward = int(text)
            if reward < 0 or reward > 1_000_000:
                return bot.reply_to(message, "Bonus 0 dan 1 000 000 gacha bo‘lsin.")
            set_setting("daily_reward", str(reward))
            admin_log(admin_id, f"Kunlik bonus: {reward}")
            bot.reply_to(message, f"✅ Kunlik bonus <b>{fmt(reward)} {safe(bal_name())}</b> qilib belgilandi.")
        elif action == "cooldown":
            parts = text.split()
            if len(parts) != 2 or not all(p.isdigit() for p in parts):
                return bot.reply_to(message, "Format: <code>UMUMIY_COOLDOWN BANDIT_COOLDOWN</code>")
            gen_cd, ban_cd = int(parts[0]), int(parts[1])
            if not (0 <= gen_cd <= 3600 and 0 <= ban_cd <= 3600):
                return bot.reply_to(message, "Cooldown 0–3600 soniya oralig‘ida bo‘lsin.")
            set_setting("general_cooldown", str(gen_cd))
            set_setting("bandit_cooldown", str(ban_cd))
            admin_log(admin_id, f"Cooldown: general={gen_cd}s, bandit={ban_cd}s")
            bot.reply_to(message, f"✅ Cooldown yangilandi: umumiy <b>{gen_cd}s</b>, bandit <b>{ban_cd}s</b>.")
            send_technical_panel(message.chat.id)
        elif action == "animation":
            if not text.isdigit() or not (1 <= int(text) <= 15):
                return bot.reply_to(message, "❌ Animatsiya vaqti 1 dan 15 soniyagacha bo‘lsin.")
            sec = int(text)
            set_setting("animation_seconds", str(sec))
            admin_log(admin_id, f"Animatsiya vaqti: {sec}s")
            bot.reply_to(message, f"✅ Natija animatsiyasi <b>{sec} soniya</b> qilib sozlandi.")
            send_technical_panel(message.chat.id)
        elif action == "limit":
            if not text.isdigit() or not (0 <= int(text) <= 10000):
                return bot.reply_to(message, "❌ Kunlik limit 0 dan 10000 gacha bo‘lsin (0 — cheksiz).")
            lim = int(text)
            set_setting("game_daily_limit", str(lim))
            admin_log(admin_id, f"Kunlik limit: {lim}")
            label = "Cheksiz" if lim == 0 else f"Kuniga {lim} marta"
            bot.reply_to(message, f"✅ Kunlik o‘yin limiti: <b>{label}</b>.")
            send_technical_panel(message.chat.id)
        elif action == "disablegame":
            slug = re.sub(r"[^a-z0-9_]", "", text.lower())
            if not slug:
                return bot.reply_to(message, "❌ Slug noto‘g‘ri.")
            with db() as c:
                cur = c.execute("UPDATE custom_games SET active=0 WHERE slug=?", (slug,))
            if not cur.rowcount:
                return bot.reply_to(message, "❌ Bunday o‘yin topilmadi.")
            admin_log(admin_id, f"O‘yin o‘chirildi: {slug}")
            bot.reply_to(message, f"🗑 <code>{safe(slug)}</code> o‘yini o‘chirildi.")
            send_technical_panel(message.chat.id)
        elif action == "banditsymboladd":
            parts = [p.strip() for p in text.split("|")]
            if len(parts) < 2 or not parts[0] or not parts[1]:
                return bot.reply_to(message, "Format: <code>EMOJI|NOMI|IZOH</code>")
            emoji, title = parts[0][:8], parts[1][:40]
            desc = parts[2][:120] if len(parts) > 2 else ""
            with db() as c:
                cur = c.execute(
                    "INSERT INTO bandit_symbols(emoji,title,description,active,created_by,created_at) "
                    "VALUES(?,?,?,1,?,?)",
                    (emoji, title, desc, admin_id, datetime.now().isoformat(timespec="seconds")),
                )
                sym_id = cur.lastrowid
            admin_log(admin_id, f"Bandit belgisi qo‘shildi #{sym_id}: {emoji} {title}")
            bot.reply_to(message, f"✅ Yangi Bandit belgisi qo‘shildi (ID: <code>{sym_id}</code>): {safe(emoji)} <b>{safe(title)}</b>")
            send_technical_panel(message.chat.id)
        elif action == "banditsymbolremove":
            if not text.isdigit():
                return bot.reply_to(message, "❌ Belgilar ID raqamini yuboring.")
            sym_id = int(text)
            with db() as c:
                cur = c.execute("UPDATE bandit_symbols SET active=0 WHERE symbol_id=? AND active=1", (sym_id,))
            if not cur.rowcount:
                return bot.reply_to(message, "❌ Faol Bandit belgisi topilmadi.")
            admin_log(admin_id, f"Bandit belgisi o‘chirildi #{sym_id}")
            bot.reply_to(message, f"➖ Bandit belgisi <code>#{sym_id}</code> o‘chirildi.")
            send_technical_panel(message.chat.id)
        elif action == "item":
            parts = [p.strip() for p in text.split("|")]
            if len(parts) < 3:
                return bot.reply_to(message, f"Format: <code>EMOJI|NOMI|NARX|TAVSIF</code>. Minimal narx {fmt(MIN_ITEM_PRICE)}.")
            emoji, name = parts[0][:8] or "🎁", parts[1][:40]
            price = int(parts[2])
            desc = parts[3][:140] if len(parts) > 3 else ""
            if len(name) < 2 or price < MIN_ITEM_PRICE or price > 1_000_000_000_000:
                return bot.reply_to(message, f"❌ Buyum narxi kamida <b>{fmt(MIN_ITEM_PRICE)}</b> bo‘lishi kerak.")
            with db() as c:
                c.execute(
                    "INSERT INTO items(emoji,name,price,description,active) VALUES(?,?,?,?,1) "
                    "ON CONFLICT(name) DO UPDATE SET emoji=excluded.emoji,price=excluded.price,description=excluded.description,active=1",
                    (emoji, name, price, desc),
                )
            admin_log(admin_id, f"Buyum qo‘shildi: {name} ({price})")
            bot.reply_to(message, f"✅ Buyum qo‘shildi: {safe(emoji)} <b>{safe(name)}</b> — <b>{fmt(price)} {safe(bal_name())}</b>")
        elif action == "itemphoto":
            if not text.isdigit():
                return bot.reply_to(message, "❌ Buyum ID raqamini kiriting.")
            item_id = int(text)
            with db() as c:
                row = c.execute("SELECT name FROM items WHERE item_id=?", (item_id,)).fetchone()
            if not row:
                return bot.reply_to(message, "❌ Bunday ID li buyum topilmadi.")
            sent = bot.send_message(
                message.chat.id,
                f"🖼 Endi <b>{safe(row['name'])}</b> (ID: <code>{item_id}</code>) uchun rasm yuboring:",
                reply_markup=types.ForceReply(selective=True),
            )
            bot.register_next_step_handler(sent, lambda photo_msg: admin_photo_step(photo_msg, item_id))
        elif action == "referral":
            reward = int(text)
            if reward < 0 or reward > 1_000_000_000:
                return bot.reply_to(message, "Referal mukofoti 0 dan 1 000 000 000 gacha bo‘lsin.")
            set_setting("referral_reward", str(reward))
            admin_log(admin_id, f"Referal mukofoti: {reward}")
            bot.reply_to(message, f"✅ Referal mukofoti <b>{fmt(reward)} {safe(bal_name())}</b> qilib belgilandi.")
        elif action == "bg":
            parts = [p.strip() for p in text.split("|")]
            if len(parts) < 4:
                return bot.reply_to(message, "Format: <code>EMOJI|NOMI|NARX|STYLE|TAVSIF</code>")
            emoji, name = parts[0][:8] or "🖼️", parts[1][:40]
            price = int(parts[2])
            style = parts[3].lower()
            desc = parts[4][:140] if len(parts) > 4 else ""
            if len(name) < 2 or price < 1 or price > 1_000_000_000_000 or style not in BACKGROUND_STYLES:
                return bot.reply_to(message, "❌ Noto‘g‘ri ma’lumot. STYLE ni tekshiring.")
            with db() as c:
                c.execute(
                    "INSERT INTO backgrounds(name,emoji,price,style,description,active,created_by,created_at) "
                    "VALUES(?,?,?,?,?,1,?,?) ON CONFLICT(name) DO UPDATE SET "
                    "emoji=excluded.emoji,price=excluded.price,style=excluded.style,description=excluded.description,active=1",
                    (name, emoji, price, style, desc, admin_id, datetime.now().isoformat(timespec="seconds")),
                )
            admin_log(admin_id, f"Fon qo‘shildi: {name} ({price}, {style})")
            bot.reply_to(message, f"✅ Profil foni qo‘shildi: {safe(emoji)} <b>{safe(name)}</b> ({fmt(price)} {safe(bal_name())}, {safe(style)})")
        elif action == "game":
            parts = [p.strip() for p in text.split("|")]
            if len(parts) < 7:
                return bot.reply_to(message, "Format: <code>slug|Nomi|Emoji|Bonus|Cooldown|KunlikLimit|Rang|Tavsif</code>")
            slug = re.sub(r"[^a-z0-9_]", "", parts[0].lower())
            title, emoji = parts[1][:40], parts[2][:8] or "🎮"
            reward, cd, limit = int(parts[3]), int(parts[4]), int(parts[5])
            style = parts[6].lower() if parts[6].lower() in BUTTON_STYLES else "primary"
            desc = parts[7][:140] if len(parts) > 7 else ""
            if not slug or not title or reward < 0 or cd < 0 or limit < 0:
                return bot.reply_to(message, "❌ Parametrlar noto‘g‘ri.")
            with db() as c:
                c.execute(
                    "INSERT INTO custom_games(slug,title,emoji,reward,cooldown,daily_limit,style,description,active) "
                    "VALUES(?,?,?,?,?,?,?,?,1) ON CONFLICT(slug) DO UPDATE SET title=excluded.title,"
                    "emoji=excluded.emoji,reward=excluded.reward,cooldown=excluded.cooldown,"
                    "daily_limit=excluded.daily_limit,style=excluded.style,description=excluded.description,active=1",
                    (slug, title, emoji, reward, cd, limit, style, desc),
                )
            admin_log(admin_id, f"Custom o‘yin qo‘shildi: {slug}")
            bot.reply_to(message, f"✅ Maxsus o‘yin qo‘shildi: <code>{safe(slug)}</code> — {safe(title)}")
        elif action == "broadcast":
            with db() as c:
                user_ids = [r["user_id"] for r in c.execute("SELECT user_id FROM users WHERE is_banned=0")]
            sent_count = 0
            for uid in user_ids:
                try:
                    bot.send_message(uid, "📢 <b>XABARNOMA</b>\n\n" + text)
                    sent_count += 1
                    if sent_count % 25 == 0:
                        time.sleep(0.05)
                except Exception:
                    pass
            admin_log(admin_id, f"Broadcast: {sent_count}/{len(user_ids)}")
            bot.reply_to(message, f"✅ Xabar <b>{sent_count}</b> ta foydalanuvchiga yuborildi.")
        elif action in ("ban", "unban"):
            if not text.isdigit():
                return bot.reply_to(message, "❌ Telegram ID raqamini kiriting.")
            target_id = int(text)
            if action == "ban" and is_admin(target_id):
                return bot.reply_to(message, "❌ Adminni bloklab bo‘lmaydi.")
            val = 1 if action == "ban" else 0
            with db() as c:
                cur = c.execute("UPDATE users SET is_banned=? WHERE user_id=?", (val, target_id))
            if not cur.rowcount:
                return bot.reply_to(message, "❌ Foydalanuvchi topilmadi.")
            admin_log(admin_id, f"{action.upper()} user {target_id}")
            bot.reply_to(message, f"✅ {target_id} " + ("bloklandi." if val else "blokdan chiqarildi."))
        elif action == "welcome":
            if len(text) > 1500:
                return bot.reply_to(message, "❌ Salomlashuv matni 1500 belgidan oshmasin.")
            set_setting("welcome", text)
            admin_log(admin_id, "Salomlashuv matni yangilandi")
            bot.reply_to(message, "✅ Salomlashuv matni saqlandi.")
        elif action == "startbonus":
            if not text.isdigit() or not (0 <= int(text) <= 1_000_000_000):
                return bot.reply_to(message, "❌ Boshlang‘ich sovg‘a 0 dan 1 000 000 000 gacha bo‘lsin.")
            bonus = int(text)
            set_setting("start_bonus", str(bonus))
            admin_log(admin_id, f"Boshlang‘ich sovg‘a: {bonus}")
            bot.reply_to(message, f"✅ Boshlang‘ich sovg‘a <b>{fmt(bonus)} {safe(bal_name())}</b> qilib belgilandi.")
        elif action == "currency":
            clean_name = " ".join(text.split())
            if not (2 <= len(clean_name) <= 24) or any(ch in clean_name for ch in "<>\n\r"):
                return bot.reply_to(message, "❌ Valyuta nomi 2–24 belgidan iborat bo‘lsin.")
            set_setting("currency_name", clean_name)
            admin_log(admin_id, f"Valyuta nomi: {clean_name}")
            bot.reply_to(message, f"✅ Valyuta nomi <b>{safe(clean_name)}</b> qilib o‘zgartirildi.")
        elif action == "grantitem":
            parts = text.split()
            if len(parts) != 3 or not all(p.isdigit() for p in parts):
                return bot.reply_to(message, "Format: <code>USER_ID ITEM_ID MIQDOR</code>")
            target_id, item_id, qty = int(parts[0]), int(parts[1]), int(parts[2])
            if qty < 1 or qty > 10000:
                return bot.reply_to(message, "❌ Miqdor 1 dan 10 000 gacha bo‘lsin.")
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                if not c.execute("SELECT 1 FROM users WHERE user_id=?", (target_id,)).fetchone():
                    return bot.reply_to(message, "❌ Foydalanuvchi topilmadi.")
                item = c.execute("SELECT name,emoji FROM items WHERE item_id=?", (item_id,)).fetchone()
                if not item:
                    return bot.reply_to(message, "❌ Buyum topilmadi.")
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                    (target_id, item_id, qty),
                )
            admin_log(admin_id, f"Grant item #{item_id} x{qty} -> {target_id}")
            bot.reply_to(message, f"✅ {target_id} ga {item['emoji']} <b>{safe(item['name'])}</b> ×{qty} berildi.")
        elif action == "lookup":
            if not text.isdigit():
                return bot.reply_to(message, "❌ Telegram ID raqamini kiriting.")
            u = get_user(int(text))
            if not u:
                return bot.reply_to(message, "❌ Foydalanuvchi topilmadi.")
            bot.reply_to(
                message,
                f"🔎 <b>FOYDALANUVCHI</b>\nID: <code>{u['user_id']}</code>\nIsm: <b>{safe(u['first_name'])}</b>\n"
                f"Username: @{safe(u['username'] or 'yo‘q')}\nBalans: <b>{fmt(u['balance'])} {safe(bal_name())}</b>\n"
                f"O‘yinlar: {u['games_played']} | Yutuqlar: {u['wins']}\nBloklangan: {'Ha' if u['is_banned'] else 'Yo‘q'}",
            )
        elif action == "cancelmarket":
            if not text.isdigit():
                return bot.reply_to(message, "❌ E’lon ID raqamini kiriting.")
            listing_id = int(text)
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                row = c.execute(
                    "SELECT * FROM market_listings WHERE listing_id=? AND status='open'", (listing_id,)
                ).fetchone()
                if not row:
                    return bot.reply_to(message, "❌ Faol e’lon topilmadi.")
                c.execute("UPDATE market_listings SET status='cancelled' WHERE listing_id=?", (listing_id,))
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity",
                    (row["seller_id"], row["item_id"], row["quantity"]),
                )
            admin_log(admin_id, f"Market cancelled #{listing_id}")
            bot.reply_to(message, f"✅ #{listing_id} e’lon bekor qilindi va buyum sotuvchiga qaytarildi.")
    except ValueError as exc:
        bot.reply_to(message, "❌ " + safe(exc))
    except Exception:
        log.exception("Admin step error: %s", action)
        bot.reply_to(message, "❌ Buyruqni bajarishda xato yuz berdi.")


def admin_callback(call):
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Ruxsat yo‘q.", show_alert=True)
    data = call.data
    bot.answer_callback_query(call.id)
    if data == "adm:home":
        return send_admin_panel(call.message.chat.id)
    if data == "adm:tech":
        return send_technical_panel(call.message.chat.id)
    if data == "adm:maintenance":
        current = "0" if get_setting("maintenance", "0") == "1" else "1"
        set_setting("maintenance", current)
        admin_log(call.from_user.id, f"Texnik rejim -> {current}")
        return send_admin_panel(call.message.chat.id)
    if data == "adm:loot":
        current = "0" if get_setting("loot_enabled", "1") == "1" else "1"
        set_setting("loot_enabled", current)
        admin_log(call.from_user.id, f"Bepul quti -> {current}")
        return bot.send_message(call.message.chat.id, "🎁 Bepul sovg‘a qutisi: " + ("YOQILDI" if current == "1" else "O‘CHIRILDI"))
    if data == "adm:stats":
        with db() as c:
            users_cnt = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            total_bal = c.execute("SELECT COALESCE(SUM(balance),0) s FROM users").fetchone()["s"]
            tx_cnt = c.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
            pay_sum = c.execute("SELECT COALESCE(SUM(stars),0) s FROM payments").fetchone()["s"]
        return bot.send_message(
            call.message.chat.id,
            f"📊 <b>STATISTIKA</b>\nFoydalanuvchilar: <b>{users_cnt}</b>\nJami {safe(bal_name())}: <b>{fmt(total_bal)}</b>\n"
            f"Tranzaksiyalar: <b>{tx_cnt}</b>\nStars to‘lovlari: <b>{pay_sum} ⭐</b>",
        )
    if data == "adm:users":
        with db() as c:
            rows = c.execute("SELECT user_id,first_name,balance FROM users ORDER BY balance DESC LIMIT 15").fetchall()
        lines = ["👥 <b>FOYDALANUVCHILAR (TOP-15)</b>"] + [
            f"<code>{r['user_id']}</code> · {safe(r['first_name'])} — <b>{fmt(r['balance'])}</b>" for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines))
    if data == "adm:items":
        with db() as c:
            rows = c.execute("SELECT * FROM items ORDER BY item_id").fetchall()
        lines = ["📦 <b>BUYUMLAR</b>"] + [
            f"<code>{r['item_id']}</code> {r['emoji']} <b>{safe(r['name'])}</b> — {fmt(r['price'])} {'✅' if r['active'] else '⛔'}"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines))
    if data == "adm:backgrounds":
        with db() as c:
            rows = c.execute("SELECT background_id,name,emoji,price,style,active FROM backgrounds ORDER BY background_id").fetchall()
        lines = ["🖼 <b>FONLAR RO‘YXATI</b>"] + [
            f"<code>{r['background_id']}</code> {r['emoji']} <b>{safe(r['name'])}</b> — {fmt(r['price'])} ({safe(r['style'])}) {'✅' if r['active'] else '⛔'}"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines))
    if data == "adm:promos":
        with db() as c:
            rows = c.execute("SELECT * FROM promos ORDER BY code").fetchall()
        lines = ["🎟 <b>PROMO-KODLAR</b>"] + [
            f"<code>{safe(r['code'])}</code> — +{fmt(r['amount'])} · qoldi: {r['uses_left']}" for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines) if len(lines) > 1 else "Promo-kodlar yo‘q.")
    if data == "adm:market":
        with db() as c:
            rows = c.execute(
                "SELECT l.listing_id,l.seller_id,l.quantity,l.price,it.name FROM market_listings l "
                "JOIN items it ON it.item_id=l.item_id WHERE l.status='open' ORDER BY l.listing_id DESC LIMIT 20"
            ).fetchall()
        lines = ["🛒 <b>OCHIQ BOZOR E’LONLARI</b>"] + [
            f"<code>#{r['listing_id']}</code> · {safe(r['name'])} ×{r['quantity']} — {fmt(r['price'])} (sotuvchi <code>{r['seller_id']}</code>)"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines) if len(lines) > 1 else "Ochiq e’lonlar yo‘q.")
    if data == "adm:payments":
        with db() as c:
            rows = c.execute("SELECT * FROM payments ORDER BY id DESC LIMIT 15").fetchall()
        lines = ["💳 <b>STARS TO‘LOVLARI</b>"] + [
            f"<code>{r['user_id']}</code> · {r['stars']} ⭐ -> +{fmt(r['points'])} ({safe(r['created_at'])})" for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines) if len(lines) > 1 else "To‘lovlar yo‘q.")
    if data == "adm:games":
        with db() as c:
            rows = c.execute("SELECT * FROM custom_games ORDER BY slug").fetchall()
        lines = ["🧩 <b>MAXSUS O‘YINLAR</b>"] + [
            f"<code>{safe(r['slug'])}</code> · {safe(r['title'])} — +{fmt(r['reward'])} ({'faol' if r['active'] else 'o‘chiq'})"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines) if len(lines) > 1 else "Maxsus o‘yinlar yo‘q.")
    if data == "adm:logs":
        with db() as c:
            rows = c.execute("SELECT * FROM admin_logs ORDER BY id DESC LIMIT 15").fetchall()
        lines = ["📜 <b>ADMIN LOGLARI</b>"] + [
            f"<code>{r['admin_id']}</code>: {safe(r['action'])} ({safe(r['created_at'])})" for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines) if len(lines) > 1 else "Loglar bo‘sh.")
    if data.startswith("adm:"):
        admin_prompt(call.message, data.split(":", 1)[1])


def technical_callback(call):
    if not is_admin(call.from_user.id):
        return bot.answer_callback_query(call.id, "Ruxsat yo‘q.", show_alert=True)
    action = call.data.split(":", 1)[1]
    bot.answer_callback_query(call.id)
    if action == "home":
        return send_admin_panel(call.message.chat.id)
    if action == "colors":
        next_val = "0" if get_setting("button_colors", "0") == "1" else "1"
        set_setting("button_colors", next_val)
        admin_log(call.from_user.id, f"Tugma ranglari -> {next_val}")
        return send_technical_panel(call.message.chat.id)
    if action == "banditadd":
        return admin_prompt(call.message, "banditsymboladd")
    if action == "banditremove":
        return admin_prompt(call.message, "banditsymbolremove")
    if action == "banditlist":
        with db() as c:
            rows = c.execute("SELECT * FROM bandit_symbols WHERE active=1 ORDER BY symbol_id").fetchall()
        if not rows:
            return bot.send_message(call.message.chat.id, "🎰 Qo‘shimcha Bandit belgilari hali qo‘shilmagan.")
        lines = ["🎰 <b>QO‘SHIMCHA BANDIT BELGILARI</b>"] + [
            f"<code>{r['symbol_id']}</code> {safe(r['emoji'])} <b>{safe(r['title'])}</b> — {safe(r['description'] or 'izohsiz')}"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines))
    if action == "gamelist":
        with db() as c:
            rows = c.execute("SELECT * FROM custom_games ORDER BY slug").fetchall()
        if not rows:
            return bot.send_message(call.message.chat.id, "🧩 Qo‘shimcha o‘yinlar hali qo‘shilmagan.")
        lines = ["🧩 <b>O‘YINLAR RO‘YXATI</b>"] + [
            f"<code>{safe(r['slug'])}</code> · {safe(r['emoji'])} <b>{safe(r['title'])}</b> — +{fmt(r['reward'])} ({'faol' if r['active'] else 'o‘chiq'})"
            for r in rows
        ]
        return bot.send_message(call.message.chat.id, "\n".join(lines))
    if action in ("game", "disablegame", "cooldown", "animation", "limit"):
        return admin_prompt(call.message, action)


# ---------------------------------------------------------------------------
# BOT COMMANDS & ROUTING
# ---------------------------------------------------------------------------
def help_text():
    currency = safe(bal_name())
    return (
        "❄️ <b>HREKO CASIC · WINTER SEASON 1.3</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>ASOSIY BUYRUQLAR:</b>\n"
        "• /start — menyu va qishki profil\n"
        "• /profile yoki <code>❄️ Profil</code> — profil va balans grafigi\n"
        f"• /balance — {currency} hisobi\n"
        "• /daily — kunlik bonus (bonus kanal majburiy bo‘lsa obuna tekshiriladi)\n"
        "• /loot — kunlik bepul sovg‘a qutisi\n"
        "• /top — top-10 reyting\n"
        "• /promo KOD — promo-kodni faollashtirish\n"
        "• /stars — Telegram Stars orqali loyihani qo‘llab-quvvatlash\n"
        "• /ref — referal havolasi va mukofotlar\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>DO‘KON, FONLAR, INVENTAR, KLAN VA BOZOR:</b>\n"
        "• /shop — qishki do‘kon (buyumlar va profil fonlari)\n"
        "• /fonlarim — xarid qilingan profil fonlarini yoqish/o‘chirish\n"
        "• /inventory — inventardagi buyumlar\n"
        "• /use ID_YOKI_NOMI — buyumni ishlatish yoki profilga o‘rnatish\n"
        "• /sell ID MIQDOR NARX — bozorga buyum qo‘yish\n"
        "• /market — bozordagi e’lonlar\n"
        "• /buy ID — bozordan buyum sotib olish\n"
        "• /klan — klan/do‘st jamoasi menyusi (<code>/klan_yarat</code>, <code>/klan_kir</code>, <code>/klan_daraja</code>, <code>/klan_chiq</code>)\n"
        f"• <code>+MIQDOR @username</code> yoki xabarga javob <code>+MIQDOR</code> — {currency} o‘tkazish (kunlik limit {fmt(DAILY_TRANSFER_LIMIT)}, undan keyin 🧤 {safe(GLOVE_ITEM_NAME)})\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "<b>O‘YINLAR VA PvP DUEL:</b>\n"
        "• <code>bandit 1000</code> · <code>ruletka 1000</code> · <code>futbol 1000</code> · <code>basketbol 1000</code> · <code>dart 1000</code> · <code>bouling 1000</code>\n"
        "• <code>/duel @username</code> (yoki javob qilib <code>/duel</code>) — garovli PvP duel (1–3 soat)\n"
        "• <code>/event_on</code> · <code>/event_off</code> — guruhda har 2 soatda sandiq eventi\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "⚙️ Admin: /admin"
    )


def dispatch_command(message, cmd, args):
    uid = message.from_user.id
    chat_id = message.chat.id
    if cmd in ("start", "menu", "home"):
        payload = args.strip() if cmd == "start" else ""
        created = ensure_user(message.from_user)
        if created and payload:
            apply_start_referral(uid, payload)
        current = get_user(uid)
        if not current or not current["language"]:
            return show_language_picker(chat_id, uid)
        if not is_subscribed(uid):
            return subscription_prompt(chat_id)
        return send_home(chat_id, message.from_user.first_name, uid)

    ensure_user(message.from_user)
    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.reply_to(message, reason)
    if cmd != "admin" and not is_subscribed(uid):
        return subscription_prompt(chat_id)

    if cmd in ("language", "languages", "til", "tillar"):
        return show_language_picker(chat_id, uid)
    if cmd in ("profile", "me"):
        return show_profile(chat_id, uid)
    if cmd in ("balance", "bal"):
        return bot.reply_to(message, tr(uid, "balance_line", amount=fmt(get_balance(uid)), currency=safe(bal_name())))
    if cmd == "daily":
        return daily_bonus(message)
    if cmd == "loot":
        return open_free_loot(message)
    if cmd == "shop":
        return show_shop(chat_id)
    if cmd in ("fonlarim", "backgrounds", "mybg"):
        return show_my_backgrounds(chat_id, uid)
    if cmd in ("inventory", "inv"):
        return show_inventory(chat_id, uid)
    if cmd == "use":
        return use_inventory_item(message, args)
    if cmd == "sell":
        parts = args.split()
        if len(parts) != 3 or not all(p.isdigit() for p in parts):
            return bot.reply_to(message, "Format: <code>/sell ITEM_ID MIQDOR NARX</code>")
        return create_listing(message, int(parts[0]), int(parts[1]), int(parts[2]))
    if cmd == "market":
        return show_market(chat_id)
    if cmd == "buy":
        if not args.strip().isdigit():
            return bot.reply_to(message, "Format: <code>/buy LISTING_ID</code>")
        return buy_listing(message, int(args.strip()), from_callback=False)
    if cmd in ("klan", "clan"):
        return show_clan_info(chat_id, uid)
    if cmd == "klan_yarat":
        return create_clan(message, args)
    if cmd == "klan_kir":
        return join_clan(message, args)
    if cmd == "klan_daraja":
        return upgrade_clan(chat_id, uid)
    if cmd == "klan_chiq":
        return leave_clan(message)
    if cmd in ("top", "rating", "reyting"):
        return show_leaderboard(chat_id)
    if cmd == "promo":
        if not args.strip():
            return bot.reply_to(message, "Format: <code>/promo KOD</code>")
        fake = SimpleNamespace(from_user=message.from_user, chat=message.chat, text=args.strip())
        return redeem_promo(fake)
    if cmd == "stars":
        return show_star_packages(chat_id)
    if cmd in ("ref", "referral"):
        return show_referral(chat_id, uid)
    if cmd == "games":
        return bot.send_message(chat_id, tr(uid, "games_title") if user_language(uid) != "uz" else games_menu_text(), reply_markup=games_keyboard())
    if cmd in ("duel", "pvp"):
        return create_duel(message, args)
    if cmd in ("event_on", "event_off", "event_now"):
        return event_command(message, "/" + cmd)
    if cmd in ("help", "yordam"):
        return bot.reply_to(message, tr(uid, "help_title") if user_language(uid) != "uz" else help_text())
    if cmd == "admin":
        if not is_admin(uid):
            return bot.reply_to(message, "⛔ Bu bo‘lim faqat adminlar uchun.")
        return send_admin_panel(chat_id)


def callback_actor_message(call):
    """Build a lightweight message-like object representing the button clicker."""
    return SimpleNamespace(
        from_user=call.from_user,
        chat=call.message.chat,
        message_id=call.message.message_id,
    )


@bot.callback_query_handler(func=lambda call: True)
def on_callback(call):
    _LOCALIZATION_CONTEXT.user_id = int(call.from_user.id)
    _CALLBACK_USER_IDS[str(call.id)] = int(call.from_user.id)
    actor = message_with_profile_owner(call)
    if actor is None:
        return bot.answer_callback_query(call.id, "Guruh egasi profilini aniqlab bo‘lmadi.", show_alert=True)
    call = actor
    uid = call.from_user.id
    data = call.data or ""
    if data.startswith("lang:set:"):
        code = data.split(":", 2)[2]
        if code not in LANGUAGES:
            return bot.answer_callback_query(call.id, "Noto‘g‘ri til tanlandi.", show_alert=True)
        save_user_language(uid, code)
        bot.answer_callback_query(call.id, tr(uid, "saved", language=LANGUAGES[code]))
        try:
            bot.edit_message_text(
                tr(uid, "saved", language=LANGUAGES[code]),
                call.message.chat.id, call.message.message_id,
            )
        except Exception:
            pass
        if is_subscribed(uid):
            send_home(call.message.chat.id, call.from_user.first_name, uid)
        else:
            subscription_prompt(call.message.chat.id)
        return
    if data.startswith("admtech:"):
        return technical_callback(call)
    if data.startswith("adm:"):
        return admin_callback(call)

    ensure_user(call.from_user)
    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.answer_callback_query(call.id, reason, show_alert=True)

    if data == "checksub":
        forget_subscription(uid)
        if is_subscribed(uid):
            bot.answer_callback_query(call.id, "Obuna tasdiqlandi!")
            send_home(call.message.chat.id, call.from_user.first_name, uid)
        else:
            bot.answer_callback_query(call.id, "Hali barcha kanallarga obuna bo‘lmagansiz.", show_alert=True)
        return

    if not is_subscribed(uid):
        return bot.answer_callback_query(call.id, "Avval majburiy kanalga obuna bo‘ling.", show_alert=True)

    if data == "shopcat:home":
        bot.answer_callback_query(call.id)
        return show_shop(call.message.chat.id)
    if data == "shopcat:items":
        bot.answer_callback_query(call.id)
        return show_item_shop(call.message.chat.id)
    if data.startswith("shopitem:"):
        bot.answer_callback_query(call.id)
        return show_single_shop_item(call.message.chat.id, int(data.split(":", 1)[1]))
    if data == "shopcat:backgrounds":
        bot.answer_callback_query(call.id)
        return show_background_shop_for_user(call.message.chat.id, uid)
    if data.startswith("bg:"):
        parts = data.split(":")
        action = parts[1] if len(parts) > 1 else ""
        if action == "mine":
            bot.answer_callback_query(call.id)
            return show_my_backgrounds(call.message.chat.id, uid)
        if action == "off":
            return change_background(call, "off")
        if action in ("buy", "equip", "delete") and len(parts) > 2 and parts[2].isdigit():
            bg_id = int(parts[2])
            return buy_background(call, bg_id) if action == "buy" else change_background(call, action, bg_id)
        return bot.answer_callback_query(call.id, "Noto‘g‘ri amal.", show_alert=True)
    if data.startswith("clan:"):
        action = data.split(":", 1)[1]
        bot.answer_callback_query(call.id)
        if action == "upgrade":
            return upgrade_clan(call.message.chat.id, uid)
        if action == "leave":
            return leave_clan(callback_actor_message(call))
        return
    if data.startswith("transferok:") or data.startswith("transfercancel:"):
        approve = data.startswith("transferok:")
        req_id = int(data.split(":", 1)[1])
        return handle_transfer_confirmation(call, req_id, approve)
    if data.startswith("duelaccept:") or data.startswith("duelreject:"):
        accept = data.startswith("duelaccept:")
        duel_id = int(data.split(":", 1)[1])
        return accept_duel(call, duel_id, accept=accept)
    if data.startswith("duelmove:"):
        _, duel_id_s, choice = data.split(":", 2)
        return submit_duel_move(call, int(duel_id_s), choice)
    if data.startswith("duelpot:"):
        _, duel_id_s, amount_s = data.split(":", 2)
        return duel_deposit(call, int(duel_id_s), int(amount_s))
    if data == "chest:noop":
        return bot.answer_callback_query(call.id, "Bu sandiq allaqachon ochilgan.")
    if data.startswith("chest:"):
        _, event_id_s, box_no_s = data.split(":", 2)
        return open_chest(call, int(event_id_s), int(box_no_s))

    if data.startswith("shopbuy:"):
        item_id = int(data.split(":", 1)[1])
        now = datetime.now().isoformat(timespec="seconds")
        try:
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                item = c.execute(
                    "SELECT * FROM items WHERE item_id=? AND active=1", (item_id,)
                ).fetchone()
                if not item:
                    raise ValueError("Buyum topilmadi.")
                cur = c.execute(
                    "UPDATE users SET balance=balance-? WHERE user_id=? AND balance>=?",
                    (item["price"], uid, item["price"]),
                )
                if not cur.rowcount:
                    raise ValueError(f"{bal_name()} yetarli emas.")
                c.execute(
                    "INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) "
                    "ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1",
                    (uid, item_id),
                )
                c.execute(
                    "INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                    (uid, -item["price"], "Do‘kon: " + item["name"], now),
                )
            bot.answer_callback_query(call.id, "Xarid qilindi!")
            bot.send_message(call.message.chat.id, f"✅ {item['emoji']} <b>{safe(item['name'])}</b> inventaringizga qo‘shildi!")
        except ValueError as exc:
            bot.answer_callback_query(call.id, str(exc), show_alert=True)
        return

    if data.startswith("marketbuy:"):
        listing_id = int(data.split(":", 1)[1])
        return buy_listing(call, listing_id, from_callback=True)


def try_game_text(message):
    raw = (message.text or "").strip()
    if not raw:
        return False
    parts = raw.lower().split()
    head = parts[0]
    if len(parts) >= 2 and f"{parts[0]} {parts[1]}" in GAME_ALIASES:
        game = GAME_ALIASES[f"{parts[0]} {parts[1]}"]
        amount_token = parts[2] if len(parts) >= 3 else "100"
    elif head in GAME_ALIASES:
        game = GAME_ALIASES[head]
        amount_token = parts[1] if len(parts) >= 2 else "100"
    else:
        with db() as c:
            custom = c.execute(
                "SELECT slug FROM custom_games WHERE active=1 AND (slug=? OR lower(title)=?)",
                (head, raw.lower()),
            ).fetchone()
        if not custom:
            return False
        amount_token = parts[1] if len(parts) >= 2 else "100"
        if not amount_token.isdigit():
            bot.reply_to(message, f"Miqdorni kiriting: <code>{safe(custom['slug'])} 100</code>")
            return True
        play_custom_game(message, custom["slug"], int(amount_token))
        return True

    if not amount_token.isdigit():
        bot.reply_to(message, f"Miqdorni kiriting: <code>{safe(head)} 100</code>")
        return True
    amount = int(amount_token)
    if game == "bandit":
        play_bandit(message, amount)
    else:
        play_dice_game(message, game, amount)
    return True


@bot.message_handler(func=lambda message: True, content_types=["text"])
def on_text(message):
    _LOCALIZATION_CONTEXT.user_id = None
    owner_msg = message_with_profile_owner(message)
    if owner_msg is None:
        return bot.send_message(message.chat.id, "Guruh egasi profilini aniqlab bo‘lmadi.")
    message = owner_msg
    register_event_chat(message.chat)
    uid = message.from_user.id
    _LOCALIZATION_CONTEXT.user_id = int(uid)
    chat_id = message.chat.id
    text = (message.text or "").strip()

    if text.startswith("/"):
        match = re.match(r"^/([A-Za-z0-9_]+)(?:@[A-Za-z0-9_]+)?(?:\s+(.*))?$", text, re.DOTALL)
        if match:
            return dispatch_command(message, match.group(1).lower(), (match.group(2) or "").strip())
        return

    ensure_user(message.from_user)
    allowed, reason = check_user_access(uid)
    if not allowed:
        return bot.reply_to(message, reason)

    if looks_like_transfer(message):
        if not is_subscribed(uid):
            return subscription_prompt(chat_id)
        if try_handle_transfer_message(message):
            return

    button_commands = {
        "❄️ profil": ("profile", ""), "👤 profil": ("profile", ""),
        "💠 balans": ("balance", ""), "🎮 o‘yinlar": ("games", ""),
        "⚔️ pvp duel": ("duel", ""), "🎁 kunlik bonus": ("daily", ""),
        "🎁 kunlik sovg‘a": ("loot", ""), "🎒 inventar": ("inventory", ""),
        "🏪 do‘kon": ("shop", ""), "🖼 fonlarim": ("fonlarim", ""),
        "🛒 bozor": ("market", ""), "🏆 reyting": ("top", ""),
        "⭐ stars": ("stars", ""), "👥 referal": ("ref", ""),
        "🎟 promo-kod": ("promo", ""), "ℹ️ yordam": ("help", ""),
    }
    for code, words in I18N.items():
        for key, command in {
            "profile":"profile", "balance":"balance", "games":"games", "duel":"duel",
            "daily":"daily", "loot":"loot", "inventory":"inventory", "shop":"shop",
            "backgrounds":"fonlarim", "market":"market", "top":"top", "stars":"stars",
            "ref":"ref", "promo":"promo", "help":"help", "language_menu":"language",
        }.items():
            button_commands[words[key].lower()] = (command, "")
    low = text.lower()
    if low in button_commands:
        cmd, arg = button_commands[low]
        if cmd == "language":
            return show_language_picker(chat_id, uid)
        if cmd == "promo":
            if not is_subscribed(uid):
                return subscription_prompt(chat_id)
            sent = bot.reply_to(message, "🎟 Promo-kodni kiriting:", reply_markup=types.ForceReply(selective=True))
            return bot.register_next_step_handler(sent, redeem_promo)
        return dispatch_command(message, cmd, arg)

    if not is_subscribed(uid):
        return subscription_prompt(chat_id)

    if try_game_text(message):
        return

    if re.fullmatch(r"[A-Z0-9_-]{4,24}", text.upper()) and any(ch.isdigit() for ch in text):
        redeem_promo(message)


def main():
    init_db()
    threading.Thread(target=background_loop, name="hreko-bg", daemon=True).start()
    log.info("HREKO CASIC ishga tushdi. Bazadagi fayl: %s", DB_PATH)
    while True:
        try:
            bot.infinity_polling(
                skip_pending=True,
                timeout=25,
                long_polling_timeout=25,
                allowed_updates=["message", "callback_query", "pre_checkout_query", "my_chat_member"],
            )
        except Exception:
            log.exception("Polling xatosi; 3 soniyadan keyin qayta ulaniladi")
            time.sleep(3)


if __name__ == "__main__":
    main()