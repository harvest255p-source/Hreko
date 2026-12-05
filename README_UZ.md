# HREKO CASIC — Winter Season 1.3 + Visual Assets

## Fayllar
- `main.py` — bot kodi; grafikalarni yonidagi `assets/` papkasidan o‘qiydi.
- `assets/backgrounds/` — qishki profil fonlari (3840×2160 eksport o‘lchami).
- `assets/cosmetics/` — shlyapa, toj va yorqin qanotlar (transparent PNG).
- `assets/ui/` — welcome, PvP, do‘kon, bandit, ruletka, sandiq, profil va referal bannerlari.
- `assets/items/` — 8 ta standart buyum uchun alohida 4K preview va animatsiyali GIF rasmlar.
- `assets/avatars/` — fallback profil rasmi.
- `assets/ASSET_MANIFEST.md` — assetlar ro‘yxati va aniqlik haqida eslatma.

## O‘rnatish (Termux / Linux / VPS)
1. `main.py` va butun `assets/` papkasini bir papkada saqlang.
2. Mavjud `.env` va `saver.db` fayllaringizni o‘sha papkada qoldiring. Ularni o‘chirib yubormang.
3. Kutubxonalarni o‘rnating:
   ```bash
   pip install -r requirements.txt
   ```
4. `.env` faylida kamida quyidagilar bo‘lsin:
   ```env
   BOT_TOKEN=TELEGRAM_BOT_TOKEN
   ADMIN_IDS=123456789
   ```
5. Ishga tushiring:
   ```bash
   python main.py
   ```

## Muhim
- `assets/` papkasi `main.py` bilan yonma-yon turishi shart. Fayllar lokal o‘qiladi, internetdagi rasm havolalariga bog‘liq emas.
- Telegram profil avatari mavjud bo‘lsa, u profil kartasida ishlatiladi; bo‘lmasa kodning fallback ko‘rinishi ishlaydi.
- Standart buyumlarda mos lokal rasm/GIF ustuvor bo‘ladi; eski Telegram `image_file_id` noto‘g‘ri rasmni ko‘rsatmaydi. Maxsus buyumlarda admin biriktirgan `image_file_id` ishlatiladi, rasm bo‘lmasa boshqa buyumning rasmi bilan almashtirilmaydi.
- Fonlar 3840×2160, buyum previewlari 3840×3840, profil/PvP/event kartalari 4K kenglikda eksport qilingan.  Asosiy generatsiya tasviri kichikroq o‘lchamda bo‘lgani sababli 4K fayl o‘lchami AI-native 4K tafsilot degani emas; bu 4K eksport/upscale hisoblanadi.
