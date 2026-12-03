# Hreko Casic — Telegram bot

O‘zbek tilidagi virtual ball va mini-o‘yinlar boti. Balans haqiqiy pul emas, pulga chiqarilmaydi. O‘yinlar bepul urinish bilan ishlaydi; foydalanuvchi ball tikmaydi va balansini o‘yinda yo‘qotmaydi.

## O‘rnatish
1. Python 3.10 yoki yangiroq versiya o‘rnating.
2. `pip install -r requirements.txt`
3. `.env.example` faylidan `.env` nusxa yarating.
4. `.env` ichiga BotFather tokenini `BOT_TOKEN` qatoriga, admin Telegram ID raqamini `ADMIN_IDS` qatoriga yozing.
5. `python main.py`

`.env` namunasi:

```env
BOT_TOKEN=123456:ABC_yangi_tokeningiz
ADMIN_IDS=8681116778
DB_PATH=saver.db
```

Tokenni hech kimga yubormang va ochiq guruhga joylamang.

## Admin
- `/admin` — inline admin panel
- `/addpoints ID MIQDOR` — ball qo‘shish
- `/takepoints ID MIQDOR` — ball ayirish (balansdan ortiq ayirilmaydi)
- `/promo KOD BALL FOYDALANISH_SONI` — promo yaratish
- `/channels @kanal1 @kanal2` — majburiy obuna kanallari

Majburiy obunani tekshirish uchun bot kanal(lar)da administrator bo‘lishi kerak.

## Telegram Stars
Stars paketlari bot ichida ko‘rsatiladi. To‘lov `XTR` valyutasida yuboriladi. Telegram muvaffaqiyatli to‘lovni tasdiqlagach bonus avtomatik balansga yoziladi va adminlarga xabar yuboriladi. Bir to‘lov ikki marta hisoblanishidan himoya mavjud.

## Eski baza
ZIP ichiga `saver.db` qo‘shilmagan — mavjud bazangiz tasodifan ustidan yozilmaydi. Eski `saver.db` faylingizni `main.py` bilan bir papkaga joylang. Yangi `main.py` eski `shop_items` jadvalidagi buyumlar va inventar IDlarini yangi tuzilishga ko‘chiradi; mavjud foydalanuvchi balanslari saqlanadi. Eski baza bo‘lmasa, bot o‘zi yangi baza yaratadi.

## Eslatma
Bu loyiha pul tikish, pul yutish yoki pul yechish funksiyalarini o‘z ichiga olmaydi. Stars — botni qo‘llab-quvvatlash to‘lovi; bonus ballar faqat bot ichidagi virtual funksiyalar uchun.
