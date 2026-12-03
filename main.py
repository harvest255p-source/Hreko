#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
O'zbekcha virtual ball bot.
Ishga tushirish:
  1) pip install -r requirements.txt
  2) BOT_TOKEN va ADMIN_IDS muhit o'zgaruvchilarini kiriting
  3) python main.py

Ma'lumotlar saver.db faylida saqlanadi. main.py yangilansa ham DB o'chirilmaydi.
"""

import os
import html
import logging
import sqlite3
import threading
from datetime import date, datetime
from contextlib import contextmanager

import telebot
from telebot import types

TOKEN = os.getenv("8970305421:AAHInUzrLsE4qbxM5tP7yJxvwH0dGruOZu8", "").strip()
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("8681116778", "").split(",")
    if x.strip().isdigit()
}
DB_PATH = os.getenv("DB_PATH", "saver.db")

if not TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi. Tokenni muhit o'zgaruvchisiga kiriting.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)
bot = telebot.TeleBot(TOKEN, parse_mode="HTML", threaded=True)
db_lock = threading.RLock()

DEFAULT_SETTINGS = {
    "welcome": "🌟 <b>Virtual olamga xush kelibsiz!</b>\\nBu yerda ball yig'ing, topshiriqlar bajaring va reytingda yuqorilang.",
    "daily_reward": "100",
    "quiz_reward": "25",
    "chat_url": "",
    "channel_url": "",
    "currency_name": "ball",
}
DEFAULT_ITEMS = [
    ("🎩", "Kovboy shlyapasi", 500, "Profilingiz uchun bezak."),
    ("🧿", "Omad tumor", 300, "Inventaringizdagi kolleksiya buyumi."),
    ("💎", "Kristall", 1000, "Noyob kolleksiya buyumi."),
    ("🎟️", "Maxsus chipta", 750, "Profilingizda ko'rsatiladigan buyum."),
]
QUIZZES = [
    ("O'zbekiston poytaxti qaysi shahar?", ["Samarqand", "Toshkent", "Buxoro"], 1),
    ("Bir haftada necha kun bor?", ["5", "6", "7"], 2),
    ("Suvning kimyoviy formulasi qaysi?", ["H2O", "CO2", "O2"], 0),
    ("Minecraft o'yinida asosiy qahramonning nomi qaysi?", ["Steve", "Alexandr", "Herobrine"], 0),
    ("12 × 5 nechaga teng?", ["50", "60", "65"], 1),
]

@contextmanager
def connect():
    with db_lock:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            balance INTEGER NOT NULL DEFAULT 0, joined_at TEXT,
            last_daily TEXT, games_played INTEGER NOT NULL DEFAULT 0,
            quiz_correct INTEGER NOT NULL DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS shop_items(
            item_id INTEGER PRIMARY KEY AUTOINCREMENT, emoji TEXT NOT NULL,
            name TEXT NOT NULL, price INTEGER NOT NULL, description TEXT DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS inventory(
            user_id INTEGER NOT NULL, item_id INTEGER NOT NULL, quantity INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(user_id,item_id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS transactions(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
        )""")
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (k, v))
        count = c.execute("SELECT COUNT(*) n FROM shop_items").fetchone()["n"]
        if count == 0:
            c.executemany(
                "INSERT INTO shop_items(emoji,name,price,description) VALUES(?,?,?,?)",
                DEFAULT_ITEMS
            )

def setting(key, fallback=""):
    with connect() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else fallback

def set_setting(key, value):
    with connect() as c:
        c.execute("""INSERT INTO settings(key,value) VALUES(?,?)
                     ON CONFLICT(key) DO UPDATE SET value=excluded.value""", (key, str(value)))

def ensure_user(u):
    with connect() as c:
        c.execute("""INSERT OR IGNORE INTO users(user_id,username,first_name,joined_at)
                     VALUES(?,?,?,?)""",
                  (u.id, u.username or "", u.first_name or "Foydalanuvchi",
                   datetime.now().isoformat(timespec="seconds")))
        c.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?",
                  (u.username or "", u.first_name or "Foydalanuvchi", u.id))

def user_row(user_id):
    with connect() as c:
        return c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()

def change_balance(user_id, amount, reason):
    with connect() as c:
        c.execute("UPDATE users SET balance=balance+? WHERE user_id=?", (amount, user_id))
        c.execute("INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                  (user_id, amount, reason, datetime.now().isoformat(timespec="seconds")))

def is_admin(user_id):
    return user_id in ADMIN_IDS

def main_keyboard():
    k = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    k.add("👤 Profil", "🏪 Do'kon")
    k.add("🎁 Kunlik bonus", "🎮 Mini-o'yin")
    k.add("🎒 Inventar", "🏆 Reyting")
    k.add("📊 Statistika", "ℹ️ Yordam")
    return k

def admin_keyboard():
    k = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    k.add("📝 Matnlarni sozlash", "💲 Bonusni sozlash")
    k.add("🛍️ Do'kon narxlari", "➕ Ball berish")
    k.add("📣 Havolalarni sozlash", "📈 Bot statistikasi")
    k.add("⬅️ Asosiy menyu")
    return k

def send_home(chat_id, first_name):
    msg = setting("welcome", DEFAULT_SETTINGS["welcome"])
    bot.send_message(chat_id, msg.replace("{name}", html.escape(first_name)), reply_markup=main_keyboard())

def format_num(n):
    return f"{int(n):,}".replace(",", " ")

@bot.message_handler(commands=["start", "menu"])
def start(message):
    ensure_user(message.from_user)
    send_home(message.chat.id, message.from_user.first_name or "do'stim")

@bot.message_handler(commands=["help"])
def help_cmd(message):
    ensure_user(message.from_user)
    bot.send_message(message.chat.id,
        "🤖 <b>Bot qo'llanmasi</b>\\n"
        "• Kunlik bonus orqali ball oling.\\n"
        "• Mini-o'yinda savollarga javob bering.\\n"
        "• Do'kondan buyum xarid qiling.\\n"
        "• Profil va reyting orqali natijalarni ko'ring.\\n\\n"
        "Admin: /admin", reply_markup=main_keyboard())

@bot.message_handler(commands=["admin"])
def admin_cmd(message):
    ensure_user(message.from_user)
    if not is_admin(message.from_user.id):
        return bot.reply_to(message, "⛔ Sizda admin ruxsati yo'q.")
    bot.send_message(message.chat.id, "⚙️ <b>Admin boshqaruv paneli</b>", reply_markup=admin_keyboard())

@bot.message_handler(func=lambda m: bool(m.text))
def handle_text(message):
    ensure_user(message.from_user)
    uid, text = message.from_user.id, message.text.strip()

    if text == "👤 Profil":
        show_profile(message.chat.id, uid)
    elif text == "🏪 Do'kon":
        show_shop(message.chat.id)
    elif text == "🎁 Kunlik bonus":
        daily_bonus(message.chat.id, uid)
    elif text == "🎮 Mini-o'yin":
        show_quiz(message.chat.id, uid)
    elif text == "🎒 Inventar":
        show_inventory(message.chat.id, uid)
    elif text == "🏆 Reyting":
        show_leaderboard(message.chat.id)
    elif text == "📊 Statistika":
        show_stats(message.chat.id, uid)
    elif text == "ℹ️ Yordam":
        help_cmd(message)
    elif text == "⬅️ Asosiy menyu":
        if is_admin(uid):
            send_home(message.chat.id, message.from_user.first_name or "")
        else:
            send_home(message.chat.id, message.from_user.first_name or "")
    elif is_admin(uid) and text == "📝 Matnlarni sozlash":
        bot.send_message(message.chat.id,
            "Quyidagi ko'rinishda yuboring:\\n<code>welcome|Yangi salomlashuv matni</code>\\n"
            "HTML teglari ishlaydi. {name} foydalanuvchi ismi bilan almashadi.")
        bot.register_next_step_handler(message, admin_set_welcome)
    elif is_admin(uid) and text == "💲 Bonusni sozlash":
        bot.send_message(message.chat.id, "Yangi kunlik bonus miqdorini butun son bilan yuboring:")
        bot.register_next_step_handler(message, admin_set_daily)
    elif is_admin(uid) and text == "🛍️ Do'kon narxlari":
        show_admin_items(message.chat.id)
    elif is_admin(uid) and text == "➕ Ball berish":
        bot.send_message(message.chat.id, "Format: <code>FOYDALANUVCHI_ID MIQDOR</code>\\nMasalan: <code>123456789 500</code>")
        bot.register_next_step_handler(message, admin_add_points)
    elif is_admin(uid) and text == "📣 Havolalarni sozlash":
        bot.send_message(message.chat.id,
            "Format: <code>chat|https://t.me/...</code> yoki <code>channel|https://t.me/...</code>")
        bot.register_next_step_handler(message, admin_set_link)
    elif is_admin(uid) and text == "📈 Bot statistikasi":
        with connect() as c:
            users = c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            points = c.execute("SELECT COALESCE(SUM(balance),0) n FROM users").fetchone()["n"]
        bot.send_message(message.chat.id, f"📈 Foydalanuvchilar: <b>{users}</b>\\n💰 Jami ball: <b>{format_num(points)}</b>")
    elif is_admin(uid) and text == "⬅️ Admin panel":
        bot.send_message(message.chat.id, "⚙️ Admin panel", reply_markup=admin_keyboard())
    else:
        # Do'kon mahsulotini tugma nomi orqali xarid qilish
        with connect() as c:
            item = c.execute("SELECT * FROM shop_items WHERE name=? AND active=1", (text,)).fetchone()
        if item:
            buy_item(message.chat.id, uid, item["item_id"])
        elif text.startswith("/"):
            bot.send_message(message.chat.id, "Buyruq topilmadi. /help")
        else:
            bot.send_message(message.chat.id, "Menyudagi tugmalardan foydalaning.", reply_markup=main_keyboard())

def show_profile(chat_id, uid):
    u = user_row(uid)
    rank = 1
    with connect() as c:
        rank += c.execute("SELECT COUNT(*) n FROM users WHERE balance>?", (u["balance"],)).fetchone()["n"]
        items = c.execute("SELECT COALESCE(SUM(quantity),0) n FROM inventory WHERE user_id=?", (uid,)).fetchone()["n"]
    name = html.escape(u["first_name"] or "Foydalanuvchi")
    bot.send_message(chat_id,
        f"👤 <b>Profil</b>\\n\\n"
        f"🧑 Ism: <b>{name}</b>\\n"
        f"🆔 ID: <code>{uid}</code>\\n"
        f"💰 Balans: <b>{format_num(u['balance'])}</b> ball\\n"
        f"🏅 Reytingdagi o'rni: <b>#{rank}</b>\\n"
        f"🎮 Javob berilgan savollar: <b>{u['games_played']}</b>\\n"
        f"✅ To'g'ri javoblar: <b>{u['quiz_correct']}</b>\\n"
        f"🎒 Buyumlar soni: <b>{items}</b>")

def show_stats(chat_id, uid):
    u = user_row(uid)
    accuracy = round((u["quiz_correct"] / u["games_played"]) * 100) if u["games_played"] else 0
    bot.send_message(chat_id,
        f"📊 <b>Shaxsiy statistika</b>\\n"
        f"Jami savollar: {u['games_played']}\\n"
        f"To'g'ri javoblar: {u['quiz_correct']}\\n"
        f"Aniqlik: {accuracy}%\\n"
        f"Joriy balans: {format_num(u['balance'])} ball")

def daily_bonus(chat_id, uid):
    today = date.today().isoformat()
    reward = max(0, int(setting("daily_reward", "100")))
    with connect() as c:
        row = c.execute("SELECT last_daily FROM users WHERE user_id=?", (uid,)).fetchone()
        if row["last_daily"] == today:
            return bot.send_message(chat_id, "⏳ Bugungi bonusni oldingiz. Ertaga yana urinib ko'ring.")
        c.execute("UPDATE users SET balance=balance+?, last_daily=? WHERE user_id=?", (reward, today, uid))
        c.execute("INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                  (uid, reward, "Kunlik bonus", datetime.now().isoformat(timespec="seconds")))
    bot.send_message(chat_id, f"🎁 Tabriklaymiz! Hisobingizga <b>+{format_num(reward)}</b> ball qo'shildi.")

def show_quiz(chat_id, uid):
    import random
    q = random.choice(QUIZZES)
    markup = types.InlineKeyboardMarkup(row_width=1)
    for i, answer in enumerate(q[1]):
        markup.add(types.InlineKeyboardButton(answer, callback_data=f"quiz:{uid}:{i}:{q[2]}"))
    bot.send_message(chat_id, f"🧠 <b>Bilim sinovi</b>\\n\\n{q[0]}", reply_markup=markup)

@bot.callback_query_handler(func=lambda call: call.data.startswith("quiz:"))
def quiz_callback(call):
    try:
        _, owner, answer, correct = call.data.split(":")
        owner, answer, correct = int(owner), int(answer), int(correct)
    except Exception:
        return bot.answer_callback_query(call.id, "Xatolik yuz berdi.")
    if call.from_user.id != owner:
        return bot.answer_callback_query(call.id, "Bu savol boshqa foydalanuvchi uchun.")
    reward = max(0, int(setting("quiz_reward", "25")))
    is_correct = answer == correct
    with connect() as c:
        c.execute("UPDATE users SET games_played=games_played+1 WHERE user_id=?", (owner,))
        if is_correct:
            c.execute("UPDATE users SET balance=balance+?, quiz_correct=quiz_correct+1 WHERE user_id=?", (reward, owner))
            c.execute("INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                      (owner, reward, "Bilim sinovi", datetime.now().isoformat(timespec="seconds")))
    bot.answer_callback_query(call.id, "To'g'ri!" if is_correct else "Bu safar xato.")
    try:
        bot.edit_message_reply_markup(call.message.chat.id, call.message.message_id, reply_markup=None)
    except Exception:
        pass
    bot.send_message(call.message.chat.id,
        f"✅ To'g'ri javob! +{reward} ball." if is_correct else "🙂 Bu safar to'g'ri kelmadi. Yana urinib ko'ring.")

def show_shop(chat_id):
    with connect() as c:
        items = c.execute("SELECT * FROM shop_items WHERE active=1 ORDER BY price").fetchall()
    if not items:
        return bot.send_message(chat_id, "Do'kon hozircha bo'sh.")
    markup = types.ReplyKeyboardMarkup(resize_keyboard=True, row_width=2)
    lines = ["🏪 <b>Do'kon</b>", "Kerakli buyum tugmasini bosing:\n"]
    for item in items:
        lines.append(f"{item['emoji']} <b>{html.escape(item['name'])}</b> — {format_num(item['price'])} ball")
        markup.add(f"{item['name']}")
    markup.add("⬅️ Asosiy menyu")
    bot.send_message(chat_id, "\n".join(lines), reply_markup=markup)

def buy_item(chat_id, uid, item_id):
    with connect() as c:
        item = c.execute("SELECT * FROM shop_items WHERE item_id=? AND active=1", (item_id,)).fetchone()
        user = c.execute("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()
        if not item or not user:
            return bot.send_message(chat_id, "Buyum topilmadi.")
        if user["balance"] < item["price"]:
            return bot.send_message(chat_id, f"❌ Ball yetarli emas. Kerak: {format_num(item['price'])}.")
        c.execute("UPDATE users SET balance=balance-? WHERE user_id=?", (item["price"], uid))
        c.execute("""INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1)
                     ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1""", (uid, item_id))
        c.execute("INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                  (uid, -item["price"], f"Do'kon: {item['name']}", datetime.now().isoformat(timespec="seconds")))
    bot.send_message(chat_id, f"🎉 Xarid muvaffaqiyatli! {item['emoji']} <b>{html.escape(item['name'])}</b> inventaringizga qo'shildi.")

def show_inventory(chat_id, uid):
    with connect() as c:
        rows = c.execute("""SELECT s.emoji,s.name,i.quantity FROM inventory i
                            JOIN shop_items s ON s.item_id=i.item_id
                            WHERE i.user_id=? AND i.quantity>0 ORDER BY s.name""", (uid,)).fetchall()
    if not rows:
        return bot.send_message(chat_id, "🎒 Inventaringiz hozircha bo'sh. Do'konga tashrif buyuring!")
    lines = ["🎒 <b>Inventar</b>"]
    for r in rows:
        lines.append(f"{r['emoji']} {html.escape(r['name'])} × {r['quantity']}")
    bot.send_message(chat_id, "\n".join(lines))

def show_leaderboard(chat_id):
    with connect() as c:
        rows = c.execute("SELECT first_name,balance FROM users ORDER BY balance DESC LIMIT 10").fetchall()
    if not rows:
        return bot.send_message(chat_id, "Reyting hozircha bo'sh.")
    medals = ["🥇", "🥈", "🥉"]
    lines = ["🏆 <b>TOP-10 foydalanuvchi</b>"]
    for i, r in enumerate(rows):
        medal = medals[i] if i < 3 else f"{i+1}."
        lines.append(f"{medal} {html.escape(r['first_name'])} — {format_num(r['balance'])} ball")
    bot.send_message(chat_id, "\n".join(lines))

def show_admin_items(chat_id):
    with connect() as c:
        rows = c.execute("SELECT item_id,emoji,name,price FROM shop_items WHERE active=1").fetchall()
    lines = ["🛍️ <b>Do'kon narxlari</b>"]
    for r in rows:
        lines.append(f"<code>{r['item_id']}</code> {r['emoji']} {html.escape(r['name'])}: {format_num(r['price'])}")
    lines.append("\nNarxni o'zgartirish: <code>ID YANGI_NARX</code>")
    bot.send_message(chat_id, "\n".join(lines))
    bot.register_next_step_handler_by_chat_id(chat_id, admin_set_price)

def admin_set_price(message):
    if not is_admin(message.from_user.id): return
    try:
        item_id, price = map(int, message.text.split())
        if price < 0: raise ValueError()
        with connect() as c:
            cur = c.execute("UPDATE shop_items SET price=? WHERE item_id=? AND active=1", (price, item_id))
        bot.send_message(message.chat.id, "✅ Narx yangilandi." if cur.rowcount else "Buyum ID topilmadi.", reply_markup=admin_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "Format noto'g'ri. Masalan: <code>1 750</code>", reply_markup=admin_keyboard())

def admin_set_welcome(message):
    if not is_admin(message.from_user.id): return
    try:
        key, value = message.text.split("|", 1)
        if key.strip() != "welcome": raise ValueError()
        set_setting("welcome", value.strip())
        bot.send_message(message.chat.id, "✅ Bosh sahifa matni saqlandi.", reply_markup=admin_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "Format: <code>welcome|Yangi matn</code>", reply_markup=admin_keyboard())

def admin_set_daily(message):
    if not is_admin(message.from_user.id): return
    try:
        value = int(message.text.strip())
        if value < 0: raise ValueError()
        set_setting("daily_reward", value)
        bot.send_message(message.chat.id, f"✅ Kunlik bonus {value} ball qilindi.", reply_markup=admin_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "Faqat 0 yoki undan katta butun son yuboring.", reply_markup=admin_keyboard())

def admin_add_points(message):
    if not is_admin(message.from_user.id): return
    try:
        uid, amount = map(int, message.text.split())
        if amount == 0: raise ValueError()
        ensure_target = user_row(uid)
        if not ensure_target: raise ValueError()
        change_balance(uid, amount, "Admin tomonidan o'zgartirildi")
        bot.send_message(message.chat.id, "✅ Ball muvaffaqiyatli o'zgartirildi.", reply_markup=admin_keyboard())
        try: bot.send_message(uid, f"ℹ️ Admin hisobingizga {amount:+} ball kiritdi.")
        except Exception: pass
    except Exception:
        bot.send_message(message.chat.id, "Format noto'g'ri yoki foydalanuvchi topilmadi.", reply_markup=admin_keyboard())

def admin_set_link(message):
    if not is_admin(message.from_user.id): return
    try:
        key, value = message.text.split("|", 1)
        key = key.strip().lower()
        if key not in ("chat", "channel"): raise ValueError()
        set_setting("chat_url" if key == "chat" else "channel_url", value.strip())
        bot.send_message(message.chat.id, "✅ Havola saqlandi.", reply_markup=admin_keyboard())
    except Exception:
        bot.send_message(message.chat.id, "Format: <code>chat|https://t.me/...</code>", reply_markup=admin_keyboard())

@bot.message_handler(commands=["setquizreward"])
def set_quiz_reward(message):
    if not is_admin(message.from_user.id): return
    try:
        value = int(message.text.split(maxsplit=1)[1])
        if value < 0: raise ValueError()
        set_setting("quiz_reward", value)
        bot.reply_to(message, f"✅ To'g'ri javob mukofoti: {value} ball.")
    except Exception:
        bot.reply_to(message, "Foydalanish: <code>/setquizreward 25</code>")

if __name__ == "__main__":
    init_db()
    logging.info("Bot ishga tushdi. DB: %s", DB_PATH)
    bot.infinity_polling(skip_pending=True, timeout=30, long_polling_timeout=30)
