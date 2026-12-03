#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Hreko Casic — Uzbek virtual-points arcade bot. No cash betting or cash-out."""
import os, html, random, sqlite3, logging, time
from datetime import datetime, date
from contextlib import contextmanager
from dotenv import load_dotenv
import telebot
from telebot import types

load_dotenv()
TOKEN = os.getenv('BOT_TOKEN', '').strip()
ADMIN_IDS = {int(x) for x in os.getenv('ADMIN_IDS', '').replace(' ', '').split(',') if x.isdigit()}
DB_PATH = os.getenv('DB_PATH', 'saver.db')
if not TOKEN:
    raise SystemExit('BOT_TOKEN .env faylida ko\'rsatilmagan.')
logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
bot = telebot.TeleBot(TOKEN, parse_mode='HTML', threaded=True)

@contextmanager
def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA foreign_keys=ON')
        yield con
        con.commit()
    except Exception:
        con.rollback(); raise
    finally: con.close()

def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', first_name TEXT DEFAULT '', balance INTEGER NOT NULL DEFAULT 0, joined_at TEXT, last_daily TEXT, last_bandit INTEGER DEFAULT 0, games_played INTEGER DEFAULT 0, wins INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS items(item_id INTEGER PRIMARY KEY AUTOINCREMENT, emoji TEXT, name TEXT UNIQUE, price INTEGER, description TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS inventory(user_id INTEGER, item_id INTEGER, quantity INTEGER DEFAULT 0, PRIMARY KEY(user_id,item_id));
        CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,amount INTEGER,reason TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS promos(code TEXT PRIMARY KEY, amount INTEGER, uses_left INTEGER, active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS promo_uses(code TEXT,user_id INTEGER,PRIMARY KEY(code,user_id));
        CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER,stars INTEGER,points INTEGER,payload TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS game_limits(user_id INTEGER, game TEXT, day TEXT, plays INTEGER DEFAULT 0, PRIMARY KEY(user_id,game,day));
        ''')
        defaults={'welcome':'🌟 <b>Hreko Casic olamiga xush kelibsiz!</b>\nMini-o‘yinlar o‘ynang, ball yig‘ing va inventaringizni boyiting.','daily_reward':'100','channel_list':'','currency_name':'ball','bandit_cooldown':'600'}
        for k,v in defaults.items():
            c.execute('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)',(k,v))

        # Eski shop_items jadvalidagi item ID va nomlarni saqlab, inventarni moslaymiz.
        migrated=c.execute("SELECT value FROM settings WHERE key='legacy_shop_migrated'").fetchone()
        has_old=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shop_items'").fetchone()
        if has_old and not migrated:
            old_items=c.execute('SELECT item_id,emoji,name,price,description FROM shop_items ORDER BY item_id').fetchall()
            id_map={}
            for old in old_items:
                found=c.execute('SELECT item_id FROM items WHERE name=?',(old['name'],)).fetchone()
                if found:
                    new_id=found['item_id']
                else:
                    id_taken=c.execute('SELECT 1 FROM items WHERE item_id=?',(old['item_id'],)).fetchone()
                    if not id_taken:
                        c.execute('INSERT INTO items(item_id,emoji,name,price,description) VALUES(?,?,?,?,?)',(old['item_id'],old['emoji'],old['name'],old['price'],old['description'] or ''))
                        new_id=old['item_id']
                    else:
                        cur=c.execute('INSERT INTO items(emoji,name,price,description) VALUES(?,?,?,?)',(old['emoji'],old['name'],old['price'],old['description'] or ''))
                        new_id=cur.lastrowid
                id_map[old['item_id']]=new_id
            moved=[]
            changed_ids=[old_id for old_id,new_id in id_map.items() if old_id != new_id]
            for old_id in changed_ids:
                moved.extend((inv['user_id'],id_map[old_id],inv['quantity']) for inv in c.execute('SELECT user_id,quantity FROM inventory WHERE item_id=?',(old_id,)).fetchall())
            for old_id in changed_ids:
                c.execute('DELETE FROM inventory WHERE item_id=?',(old_id,))
            for uid,target_id,quantity in moved:
                c.execute('INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity',(uid,target_id,quantity))
            c.execute("INSERT INTO settings(key,value) VALUES('legacy_shop_migrated','1')")

        for emoji,name,price,desc in [('🦴','Suyak',250,'Banditdagi maxsus kolleksiya buyumi.'),('🎩','Kovboy shlyapasi',500,'Profil bezagi.'),('🧿','Omad tumor',300,'Inventardagi kolleksiya buyumi.'),('💎','Kristall',1000,'Noyob kolleksiya buyumi.'),('🎟️','Maxsus chipta',750,'Kolleksiya buyumi.')]:
            c.execute('INSERT OR IGNORE INTO items(emoji,name,price,description) VALUES(?,?,?,?)',(emoji,name,price,desc))

        # Eski va yangi baza sxemalarini moslashtirish.
        cols={r['name'] for r in c.execute('PRAGMA table_info(users)')}
        for col,decl in [('last_bandit','INTEGER DEFAULT 0'),('wins','INTEGER DEFAULT 0')]:
            if col not in cols:
                c.execute(f'ALTER TABLE users ADD COLUMN {col} {decl}')
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_payments_charge ON payments(payload) WHERE payload IS NOT NULL AND payload != ''")

def setting(k, default=''):
    with db() as c:
        r=c.execute('SELECT value FROM settings WHERE key=?',(k,)).fetchone(); return r['value'] if r else default

def set_setting(k,v):
    with db() as c: c.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(k,str(v)))

def fmt(n): return f'{int(n):,}'.replace(',',' ')
def admin(uid): return uid in ADMIN_IDS

def ensure_user(u):
    with db() as c:
        c.execute('INSERT OR IGNORE INTO users(user_id,username,first_name,joined_at) VALUES(?,?,?,?)',(u.id,u.username or '',u.first_name or 'Foydalanuvchi',datetime.now().isoformat(timespec='seconds')))
        c.execute('UPDATE users SET username=?,first_name=? WHERE user_id=?',(u.username or '',u.first_name or 'Foydalanuvchi',u.id))

def balance(uid):
    with db() as c:
        r=c.execute('SELECT balance FROM users WHERE user_id=?',(uid,)).fetchone(); return r['balance'] if r else 0

def change(uid,amount,reason):
    amount=int(amount)
    with db() as c:
        if amount < 0:
            cur=c.execute('UPDATE users SET balance=balance+? WHERE user_id=? AND balance>=?',(amount,uid,-amount))
        else:
            cur=c.execute('UPDATE users SET balance=balance+? WHERE user_id=?',(amount,uid))
        if not cur.rowcount:
            exists=c.execute('SELECT 1 FROM users WHERE user_id=?',(uid,)).fetchone()
            if not exists: raise ValueError('Foydalanuvchi topilmadi')
            raise ValueError('Balansda yetarli ball yo‘q')
        c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,amount,reason,datetime.now().isoformat(timespec='seconds')))

def main_kb():
    k=types.ReplyKeyboardMarkup(resize_keyboard=True,row_width=2)
    k.add('👤 Profil','🎮 O‘yinlar'); k.add('🎁 Kunlik bonus','🎒 Inventar'); k.add('🏪 Do‘kon','🏆 Reyting'); k.add('⭐ Stars orqali qo‘llab-quvvatlash','🎟 Promo-kod'); k.add('ℹ️ Yordam')
    return k

def games_kb():
    k=types.InlineKeyboardMarkup(row_width=2)
    for label,data in [('🎰 Bandit','game:bandit'),('⚽ Futbol','game:football'),('🏀 Basketbol','game:basket'),('🎯 Dart','game:dart'),('🎳 Bouling','game:bowling'),('🎡 Ruletka','game:wheel')]: k.add(types.InlineKeyboardButton(label,callback_data=data))
    return k

def admin_kb():
    k=types.InlineKeyboardMarkup(row_width=2)
    for label,data in [('➕ Ball qo‘shish','adm:add'),('➖ Ball ayirish','adm:take'),('🎟 Promo yaratish','adm:promo'),('📣 Obuna kanallari','adm:channels'),('🎁 Bonus miqdori','adm:bonus'),('📊 Statistika','adm:stats'),('📦 To‘lovlar','adm:payments')]: k.add(types.InlineKeyboardButton(label,callback_data=data))
    return k

def subscribed(uid):
    if admin(uid):
        return True
    channels=[x.strip() for x in setting('channel_list').split(',') if x.strip()]
    for ch in channels:
        try:
            m=bot.get_chat_member(ch,uid)
            if m.status in ('left','kicked'): return False
        except Exception: return False
    return True

def sub_prompt(chat_id):
    channels=[x.strip() for x in setting('channel_list').split(',') if x.strip()]
    k=types.InlineKeyboardMarkup()
    for ch in channels:
        url=ch if ch.startswith('https://') else 'https://t.me/'+ch.lstrip('@')
        k.add(types.InlineKeyboardButton('📢 Kanalga obuna bo‘lish',url=url))
    k.add(types.InlineKeyboardButton('🔄 Tekshirish',callback_data='checksub'))
    bot.send_message(chat_id,'🔒 Botdan foydalanish uchun quyidagi kanal(lar)ga obuna bo‘ling:',reply_markup=k)

@bot.message_handler(commands=['start','menu'])
def start(m):
    ensure_user(m.from_user)
    if not subscribed(m.from_user.id): return sub_prompt(m.chat.id)
    bot.send_message(m.chat.id,setting('welcome').replace('{name}',html.escape(m.from_user.first_name or '')),reply_markup=main_kb())

@bot.message_handler(commands=['admin'])
def admin_cmd(m):
    if not admin(m.from_user.id): return bot.reply_to(m,'⛔ Ruxsat yo‘q.')
    bot.send_message(m.chat.id,'⚙️ <b>HREKO CASIC — ADMIN PANEL</b>',reply_markup=admin_kb())

@bot.callback_query_handler(func=lambda q:q.data=='checksub')
def check_sub(q):
    if subscribed(q.from_user.id):
        bot.answer_callback_query(q.id,'Obuna tasdiqlandi!'); bot.send_message(q.message.chat.id,'✅ Xush kelibsiz!',reply_markup=main_kb())
    else: bot.answer_callback_query(q.id,'Hali barcha kanallarga obuna bo‘lmagansiz.',show_alert=True)

@bot.message_handler(commands=['addpoints','takepoints','promo','channels'])
def admin_commands(m):
    if not admin(m.from_user.id): return
    p=m.text.split()
    try:
        if p[0]=='/addpoints' and len(p)==3: change(int(p[1]),int(p[2]),'Admin qo‘shdi'); bot.reply_to(m,'✅ Ball qo‘shildi.')
        elif p[0]=='/takepoints' and len(p)==3: change(int(p[1]),-abs(int(p[2])),'Admin ayirdi'); bot.reply_to(m,'✅ Ball ayirildi.')
        elif p[0]=='/promo' and len(p)==4:
            amount,uses=int(p[2]),int(p[3])
            if amount<=0 or uses<=0: raise ValueError('Ball va foydalanish soni 0 dan katta bo‘lishi kerak.')
            with db() as c: c.execute('INSERT OR REPLACE INTO promos(code,amount,uses_left,active) VALUES(?,?,?,1)',(p[1].upper(),amount,uses))
            bot.reply_to(m,'✅ Promo yaratildi.')
        elif p[0]=='/channels':
            set_setting('channel_list',' '.join(p[1:]).replace(' ',',') if len(p)>1 else '')
            bot.reply_to(m,'✅ Kanal sozlamasi yangilandi. Masalan: /channels @kanal1 @kanal2')
        else: bot.reply_to(m,'Format: /addpoints ID MIQDOR | /takepoints ID MIQDOR | /promo KOD BALL FOYDALANISH | /channels @kanal')
    except Exception as e: bot.reply_to(m,'❌ Xatolik: '+html.escape(str(e)))

@bot.callback_query_handler(func=lambda q:q.data.startswith('adm:'))
def admin_callback(q):
    if not admin(q.from_user.id): return bot.answer_callback_query(q.id,'Ruxsat yo‘q',show_alert=True)
    act=q.data.split(':')[1]
    prompts={'add':'Foydalanuvchi ID va miqdorni yuboring: <code>ID MIQDOR</code>','take':'Foydalanuvchi ID va miqdorni yuboring: <code>ID MIQDOR</code>','promo':'Promo formatida yuboring: <code>KOD BALL FOYDALANISH_SONI</code>','channels':'Kanal username’larini vergul bilan yuboring: <code>@kanal1,@kanal2</code>','bonus':'Yangi kunlik bonus miqdorini yuboring.'}
    if act=='stats':
        with db() as c: n=c.execute('SELECT COUNT(*) n FROM users').fetchone()['n']; total=c.execute('SELECT COALESCE(SUM(balance),0) n FROM users').fetchone()['n']; pay=c.execute('SELECT COALESCE(SUM(stars),0) n FROM payments').fetchone()['n']
        return bot.send_message(q.message.chat.id,f'📊 Foydalanuvchilar: {n}\n💰 Muomaladagi ball: {fmt(total)}\n⭐ Qabul qilingan Stars: {pay}')
    if act=='payments':
        with db() as c:
            rows=c.execute('SELECT user_id,stars,points,created_at FROM payments ORDER BY id DESC LIMIT 10').fetchall()
        if not rows:
            return bot.send_message(q.message.chat.id,'⭐ Hozircha to‘lovlar yo‘q.')
        lines='\n'.join(f"{r['user_id']} — {r['stars']} Stars → {fmt(r['points'])} ball" for r in rows)
        return bot.send_message(q.message.chat.id,'⭐ <b>Oxirgi to‘lovlar</b>\n'+lines)
    bot.answer_callback_query(q.id)
    bot.send_message(q.message.chat.id,prompts.get(act,'Sozlama.'),reply_markup=types.ForceReply())
    bot.register_next_step_handler(q.message,admin_input,act)

def admin_input(m,act):
    if not admin(m.from_user.id): return
    try:
        if act in ('add','take'):
            uid,amt=map(int,m.text.split()); change(uid,abs(amt)*(1 if act=='add' else -1),'Admin amali'); bot.reply_to(m,'✅ Bajarildi.')
        elif act=='promo':
            code,amt,uses=m.text.split(); amt=int(amt); uses=int(uses)
            if amt<=0 or uses<=0: raise ValueError('Ball va foydalanish soni 0 dan katta bo‘lishi kerak.')
            with db() as c: c.execute('INSERT OR REPLACE INTO promos(code,amount,uses_left,active) VALUES(?,?,?,1)',(code.upper(),amt,uses))
            bot.reply_to(m,'✅ Promo-kod yaratildi.')
        elif act=='channels': set_setting('channel_list',m.text.replace(' ','').replace('\n',',')); bot.reply_to(m,'✅ Majburiy obuna kanallari saqlandi.')
        elif act=='bonus': set_setting('daily_reward',max(0,int(m.text))); bot.reply_to(m,'✅ Kunlik bonus yangilandi.')
    except Exception: bot.reply_to(m,'❌ Format xato. Qayta urinib ko‘ring.')

@bot.message_handler(func=lambda m:bool(m.text))
def text_router(m):
    ensure_user(m.from_user); uid=m.from_user.id; t=m.text.strip()
    if not subscribed(uid): return sub_prompt(m.chat.id)
    if t=='👤 Profil':
        with db() as c:
            u=c.execute('SELECT * FROM users WHERE user_id=?',(uid,)).fetchone(); rank=c.execute('SELECT COUNT(*) n FROM users WHERE balance>?',(u['balance'],)).fetchone()['n']+1; qty=c.execute('SELECT COALESCE(SUM(quantity),0) n FROM inventory WHERE user_id=?',(uid,)).fetchone()['n']
        return bot.send_message(m.chat.id,f"👤 <b>Profil</b>\n🧑 {html.escape(u['first_name'])}\n🆔 <code>{uid}</code>\n💰 Balans: <b>{fmt(u['balance'])}</b> ball\n🏆 Reyting: #{rank}\n🎮 O‘yinlar: {u['games_played']}\n🎒 Buyumlar: {qty}")
    if t=='🎮 O‘yinlar': return bot.send_message(m.chat.id,'🎮 <b>Mini-o‘yinlar</b>\nHar bir o‘yin bepul urinish bilan ishlaydi. Ball tikilmaydi.',reply_markup=games_kb())
    if t=='🎁 Kunlik bonus':
        today=date.today().isoformat()
        with db() as c:
            r=c.execute('SELECT last_daily FROM users WHERE user_id=?',(uid,)).fetchone()
            if r['last_daily']==today: return bot.reply_to(m,'⏳ Kunlik bonusni bugun olib bo‘lgansiz.')
            reward=int(setting('daily_reward','100')); c.execute('UPDATE users SET balance=balance+?,last_daily=? WHERE user_id=?',(reward,today,uid)); c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,reward,'Kunlik bonus',datetime.now().isoformat()))
        return bot.reply_to(m,f'🎁 Hisobingizga +{fmt(reward)} ball qo‘shildi!')
    if t=='🎒 Inventar':
        with db() as c: rows=c.execute('SELECT i.quantity,it.emoji,it.name FROM inventory i JOIN items it ON it.item_id=i.item_id WHERE i.user_id=? AND i.quantity>0',(uid,)).fetchall()
        return bot.send_message(m.chat.id,'🎒 <b>Inventar</b>\n'+('\n'.join(f"{r['emoji']} {r['name']} × {r['quantity']}" for r in rows) if rows else 'Hozircha bo‘sh.'))
    if t=='🏪 Do‘kon':
        with db() as c: rows=c.execute('SELECT * FROM items ORDER BY price').fetchall()
        k=types.InlineKeyboardMarkup()
        for r in rows: k.add(types.InlineKeyboardButton(f"{r['emoji']} {r['name']} — {fmt(r['price'])}",callback_data=f"buy:{r['item_id']}"))
        return bot.send_message(m.chat.id,'🏪 <b>Do‘kon</b>\nBuyum tanlang:',reply_markup=k)
    if t=='🏆 Reyting':
        with db() as c: rows=c.execute('SELECT first_name,balance FROM users ORDER BY balance DESC LIMIT 10').fetchall()
        return bot.send_message(m.chat.id,'🏆 <b>TOP-10</b>\n'+'\n'.join(f"{i+1}. {html.escape(r['first_name'])} — {fmt(r['balance'])}" for i,r in enumerate(rows)))
    if t=='⭐ Stars orqali qo‘llab-quvvatlash':
        k=types.InlineKeyboardMarkup(row_width=1)
        for stars,points in [(10,1000),(25,3000),(50,7000),(100,16000)]: k.add(types.InlineKeyboardButton(f'⭐ {stars} Stars — {fmt(points)} bonus ball',callback_data=f'pay:{stars}:{points}'))
        return bot.send_message(m.chat.id,'⭐ <b>Loyihani qo‘llab-quvvatlash</b>\nTo‘lov Telegram Stars orqali. To‘lov tasdiqlangach bonus avtomatik balansga tushadi.',reply_markup=k)
    if t=='🎟 Promo-kod':
        msg=bot.send_message(m.chat.id,'Promo-kodni yuboring:',reply_markup=types.ForceReply()); bot.register_next_step_handler(msg,redeem_promo); return
    if t=='ℹ️ Yordam': return bot.send_message(m.chat.id,'ℹ️ /start — bosh menyu\n/admin — admin panel\nBallar virtual, pulga almashtirilmaydi.',reply_markup=main_kb())
    if t.startswith('/'): return
    bot.send_message(m.chat.id,'Menyudagi tugmalardan foydalaning.',reply_markup=main_kb())

def redeem_promo(m):
    uid=m.from_user.id; code=m.text.strip().upper()
    with db() as c:
        p=c.execute('SELECT * FROM promos WHERE code=? AND active=1 AND uses_left>0',(code,)).fetchone()
        if not p: return bot.reply_to(m,'❌ Promo-kod yaroqsiz yoki tugagan.')
        if c.execute('SELECT 1 FROM promo_uses WHERE code=? AND user_id=?',(code,uid)).fetchone(): return bot.reply_to(m,'Bu promo-koddan avval foydalangansiz.')
        c.execute('INSERT INTO promo_uses VALUES(?,?)',(code,uid)); c.execute('UPDATE promos SET uses_left=uses_left-1 WHERE code=?',(code,)); c.execute('UPDATE users SET balance=balance+? WHERE user_id=?',(p['amount'],uid)); c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,p['amount'],'Promo: '+code,datetime.now().isoformat()))
    bot.reply_to(m,f"🎉 Promo qabul qilindi! +{fmt(p['amount'])} ball.")

@bot.callback_query_handler(func=lambda q:q.data.startswith('buy:'))
def buy(q):
    uid=q.from_user.id; iid=int(q.data.split(':')[1])
    with db() as c:
        item=c.execute('SELECT * FROM items WHERE item_id=?',(iid,)).fetchone(); u=c.execute('SELECT balance FROM users WHERE user_id=?',(uid,)).fetchone()
        if not item or not u: return bot.answer_callback_query(q.id,'Buyum topilmadi',show_alert=True)
        if u['balance']<item['price']: return bot.answer_callback_query(q.id,'Ball yetarli emas',show_alert=True)
        c.execute('UPDATE users SET balance=balance-? WHERE user_id=?',(item['price'],uid)); c.execute('INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,1) ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+1',(uid,iid)); c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,-item['price'],'Do‘kon: '+item['name'],datetime.now().isoformat()))
    bot.answer_callback_query(q.id,'Xarid qilindi!'); bot.send_message(q.message.chat.id,f"✅ {item['emoji']} {item['name']} inventaringizga qo‘shildi.")

STAR_PACKAGES={10:1000,25:3000,50:7000,100:16000}

@bot.callback_query_handler(func=lambda q:q.data.startswith('pay:'))
def pay(q):
    try:
        _,stars,points=q.data.split(':')
        stars=int(stars); points=int(points)
        if STAR_PACKAGES.get(stars)!=points:
            raise ValueError('Noto‘g‘ri Stars paketi')
    except Exception:
        return bot.answer_callback_query(q.id,'To‘lov paketi noto‘g‘ri.',show_alert=True)
    payload=f'hreko:{q.from_user.id}:{stars}:{points}:{int(time.time())}'
    bot.answer_callback_query(q.id)
    bot.send_invoice(q.message.chat.id,title='Hreko Casic bonus',description=f'{fmt(points)} virtual bonus ball',invoice_payload=payload,provider_token='',currency='XTR',prices=[types.LabeledPrice(label=f'{stars} Telegram Stars',amount=stars)])

@bot.pre_checkout_query_handler(func=lambda q:True)
def checkout(q):
    try:
        parts=q.invoice_payload.split(':')
        uid,stars,points=int(parts[1]),int(parts[2]),int(parts[3])
        ok=(len(parts)==5 and parts[0]=='hreko' and uid==q.from_user.id
            and q.currency=='XTR' and q.total_amount==stars
            and STAR_PACKAGES.get(stars)==points)
    except Exception:
        ok=False
    bot.answer_pre_checkout_query(q.id,ok=ok,error_message='To‘lov ma’lumotlari noto‘g‘ri.')

@bot.message_handler(content_types=['successful_payment'])
def successful_payment(m):
    p=m.successful_payment; parts=p.invoice_payload.split(':')
    try:
        _,uid,stars,points,_=parts; uid=int(uid); stars=int(stars); points=int(points)
        if (uid!=m.from_user.id or p.currency!='XTR' or p.total_amount!=stars
                or STAR_PACKAGES.get(stars)!=points):
            raise ValueError('payment mismatch')
        already_processed=False
        with db() as c:
            exists=c.execute('SELECT 1 FROM payments WHERE payload=?',(p.telegram_payment_charge_id,)).fetchone()
            if exists:
                already_processed=True
            else:
                cur=c.execute('UPDATE users SET balance=balance+? WHERE user_id=?',(points,uid))
                if not cur.rowcount:
                    raise ValueError('Foydalanuvchi bazada topilmadi')
                c.execute('INSERT INTO payments(user_id,stars,points,payload,created_at) VALUES(?,?,?,?,?)',(uid,stars,points,p.telegram_payment_charge_id,datetime.now().isoformat()))
                c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,points,'Telegram Stars bonus',datetime.now().isoformat()))
        if already_processed:
            return bot.send_message(m.chat.id,'✅ Bu to‘lov avval hisobga olingan.')
        bot.send_message(m.chat.id,f'✅ To‘lov qabul qilindi! +{fmt(points)} bonus ball balansingizga qo‘shildi.',reply_markup=main_kb())
        for aid in ADMIN_IDS:
            try: bot.send_message(aid,f'⭐ Yangi Stars to‘lovi\nFoydalanuvchi: {uid}\nStars: {stars}\nBonus: {fmt(points)} ball')
            except Exception: pass
    except Exception: logging.exception('Payment processing failed'); bot.send_message(m.chat.id,'To‘lov tekshiruvida xatolik. Admin bilan bog‘laning.')

# Mini-o‘yinlar: pul/ball tikish yo‘q; bepul urinish va belgilangan mukofot.
SYMBOLS=['☀️','🎻','🦴','🍒','💎','🎁']
def award_game(uid,game,points,item_bones=0):
    with db() as c:
        c.execute('UPDATE users SET balance=balance+?,games_played=games_played+1,wins=wins+? WHERE user_id=?',(points,1 if points>0 else 0,uid)); c.execute('INSERT INTO transactions(user_id,amount,reason,created_at) VALUES(?,?,?,?)',(uid,points,'O‘yin: '+game,datetime.now().isoformat()))
        if item_bones:
            r=c.execute("SELECT item_id FROM items WHERE name='Suyak'").fetchone(); c.execute('INSERT INTO inventory(user_id,item_id,quantity) VALUES(?,?,?) ON CONFLICT(user_id,item_id) DO UPDATE SET quantity=quantity+excluded.quantity',(uid,r['item_id'],item_bones))

def daily_limit(uid,game,limit=5):
    today=date.today().isoformat()
    with db() as c:
        r=c.execute('SELECT plays FROM game_limits WHERE user_id=? AND game=? AND day=?',(uid,game,today)).fetchone()
        if r and r['plays']>=limit: return False
        c.execute('INSERT INTO game_limits VALUES(?,?,?,1) ON CONFLICT(user_id,game,day) DO UPDATE SET plays=plays+1',(uid,game,today)); return True

@bot.callback_query_handler(func=lambda q:q.data.startswith('game:'))
def game(q):
    uid=q.from_user.id; g=q.data.split(':')[1]
    if not subscribed(uid): return bot.answer_callback_query(q.id,'Avval kanalga obuna bo‘ling.',show_alert=True)
    if g=='bandit':
        with db() as c:
            u=c.execute('SELECT last_bandit FROM users WHERE user_id=?',(uid,)).fetchone(); now=int(time.time()); cooldown=int(setting('bandit_cooldown','600'))
            if now-u['last_bandit']<cooldown: return bot.answer_callback_query(q.id,f'Yana {cooldown-(now-u["last_bandit"])} soniyadan keyin urinib ko‘ring.',show_alert=True)
            c.execute('UPDATE users SET last_bandit=? WHERE user_id=?',(now,uid))
        s=[random.choice(SYMBOLS) for _ in range(3)]; pts=0; bones=0; why='Bu safar bonus chiqmadi.'
        if s==['🦴']*3: bones=1; why='🎉 3 ta suyak! Inventaringizga 1 ta suyak qo‘shildi.'
        elif s.count('☀️')>=1: pts=200 if s.count('☀️')>=2 else 100; why=f'☀️ Quyosh bonusi: +{pts} ball!'
        elif s.count('🎻')>=1: pts=75 if s.count('🎻')>=2 else 50; why=f'🎻 Dutor bonusi: +{pts} ball!'
        elif len(set(s))==1: pts=150; why='✨ Uchta bir xil belgi: +150 ball!'
        if pts or bones: award_game(uid,'Bandit',pts,bones)
        bot.answer_callback_query(q.id,'Natija tayyor!'); bot.send_message(q.message.chat.id,f'🎰 <b>BANDIT</b>\n┏━━━━━━━━━━┓\n┃  {s[0]}  │  {s[1]}  │  {s[2]}  ┃\n┗━━━━━━━━━━┛\n{why}\n💰 Balans: {fmt(balance(uid))} ball',reply_markup=games_kb()); return
    rewards={'football':(120,'⚽ Futbol','⚽'), 'basket':(110,'🏀 Basketbol','🏀'), 'dart':(90,'🎯 Dart','🎯'), 'bowling':(100,'🎳 Bouling','🎳'), 'wheel':(100,'🎡 Ruletka',None)}
    if g not in rewards: return
    if not daily_limit(uid,g,8): return bot.answer_callback_query(q.id,'Bugungi bepul urinishlar tugadi.',show_alert=True)
    win,title,dice_emoji=rewards[g]
    bot.answer_callback_query(q.id,'O‘yin boshlandi!')
    if dice_emoji:
        roll=bot.send_dice(q.message.chat.id,emoji=dice_emoji)
        value=roll.dice.value
        won = value >= (3 if g=='football' else 4)
        detail=f'Natija: {value}/5' if g in ('football','basket') else f'Natija: {value}/6'
    else:
        value=random.randint(1,6); won=value>=4; detail=f'Ruletka raqami: {value}'
    pts=win if won else 0; award_game(uid,title,pts)
    result='🎉 Muvaffaqiyat! ' if won else '🙂 Bu safar omad kelmadi. '
    bot.send_message(q.message.chat.id,f'{title}\n{detail}\n{result}'+(f'+{pts} ball' if won else 'Keyingi bepul urinishda yana sinab ko‘ring.')+f'\n💰 Balans: {fmt(balance(uid))}',reply_markup=games_kb())

if __name__=='__main__':
    init_db(); logging.info('Hreko Casic ishga tushdi; DB=%s',DB_PATH)
    bot.infinity_polling(skip_pending=True,timeout=30,long_polling_timeout=30)
