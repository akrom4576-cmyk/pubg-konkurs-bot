# PUBG MOBILE konkurs boti

Botdan istagan Telegram foydalanuvchisi foydalanishi mumkin. Bot guruhga qo‘shilmaydi va qo‘shilgan odamlarni avtomatik kuzatmaydi. Qatnashchi yangi odamni botga bildiradi, admin guruhda tekshirib **Tasdiqlash** yoki **Rad etish**ni bosadi. Marralar: 15—60 UC, 20—120 UC, 30—240 UC, 50—325 UC, 65—660 UC, 100—720 UC, 120—720 + 120 UC.

## Ishga tushirish

1. Python 3.10 yoki undan yangirog‘ini o‘rnating.
2. `.env` faylini oching va `TELEGRAM_BOT_TOKEN` qatoriga BotFather’dan olingan yangi tokenni, `ADMIN_IDS` qatoriga admin Telegram ID’ingizni kiriting. Tokenni hech kimga yubormang.
3. Bog‘liqliklarni o‘rnating:

   ```powershell
   py -m pip install -r requirements.txt
   ```

4. Botni loyiha papkasidan ishga tushiring:

   ```powershell
   cd C:\Users\User\Desktop\bot
   py bot.py
   ```

   Admin Telegram ID’ni bilish uchun `@userinfobot`dan foydalaning. Bot faqat kompyuter, internet va terminal ishlayotganida ishlaydi.

5. Admin botga shaxsiy chatda `/start` yuborsin. Admin uchun bot faqat kelgan so‘rovlarni ko‘rsatadi.
6. Qatnashchi `/start` yuborib, guruh va Instagram havolalarini ochadi, so‘ng **Tekshirish**ni bosadi. Bot guruhda bo‘lmagani uchun obunani avtomatik tasdiqlamaydi; admin keyin qo‘lda tekshiradi.
7. Qatnashchi **Guruh havolasi** orqali do‘stlarini guruhga taklif qiladi. Keyin **Odam qo‘shdim**ni bosib, qo‘shilgan odamning Telegram ID raqami yoki `@username`ini yuboradi.
8. Har bir xabar qilingan odam uchun admin alohida **Tasdiqlash** yoki **Rad etish** tugmasini oladi. Faqat tasdiqlanganlar soni **Takliflarim soni**da va sovg‘a marralarida hisoblanadi.
9. 15/20/30/50/65/100/120 marralardan birini tanlab, **Tekshirish**ni bosing. Har qanday marradagi so‘rov takliflar sonidan qat’i nazar adminga yuboriladi; admin odam qo‘shilganini va obunani qo‘lda tekshiradi. Admin qaror qilmaguncha foydalanuvchiga tasdiq yoki ID so‘rovi yuborilmaydi.
10. Admin rad etsa, jarayon to‘xtaydi; foydalanuvchi qayta boshlash uchun `/start` bosadi. Admin tasdiqlasa, bot PUBG ID so‘raydi. Admin ID’ni tekshiradi, UC’ni o‘yinda qo‘lda yuboradi, keyin **UC yuborildi**ni bosadi. Shundan keyingina muvaffaqiyat xabari boradi.

## Muhim

- Bot guruh a’zoligini ham, Instagram obunasini ham avtomatik tekshirmaydi. “Tekshirish” tugmasi davom ettiradi; admin sovg‘a yoki odam qo‘shish so‘rovini ko‘rib chiqayotganda o‘zi tekshiradi.
- Admin foydalanuvchi yuborgan `@username` yoki Telegram ID’ni guruhdan mustaqil tekshiradi. Botning guruhga qo‘shilishi yoki `/setgroup` buyrug‘i talab qilinmaydi.
- Bitta foydalanuvchining PUBG ID yoki UC yetkazish bosqichidagi so‘rovi tugamaguncha admin uning boshqa sovg‘a so‘rovini tasdiqlay olmaydi.
- Maqsad guruhning invite havolasi o‘zgarsa, `TARGET_GROUP_URL` qiymatini ham yangilang.
- So‘rovlar va tasdiqlangan odamlar `bot.sqlite3` faylida saqlanadi.

## To‘liq avtomatlashtirilgan GitHub Actions ishga tushirish

Loyiha `.github/workflows/bot.yml` workflow’i har 6 soatda botni ishga tushiradi va SQLite bazasini Actions cache’da saqlaydi.
`.github/workflows/watchdog.yml` har 15 daqiqada botning oxirgi holatini tekshiradi; bot to‘xtagan yoki xato bilan tugagan bo‘lsa, uni avtomatik qayta ishga tushiradi.
Bot jadval bo‘yicha har 340 daqiqada nazoratli restartga kiradi. Restartlar orasida SQLite saqlanadi.

## Kompyutersiz 24/7 ishga tushirish (Railway)

1. BotFather’da **revoke/reset** orqali eski tokenni bekor qiling va yangi token oling.
2. GitHub’da bu loyiha uchun yangi private repository yarating, faqat `.env` va tokenlarni repositoryga qo‘shmang.
3. Railway’da `New -> GitHub Repo` ni tanlab loyihani deploy qiling.
4. Railway `Variables` bo‘limiga quyidagilarni qo‘shing:

   - `TELEGRAM_BOT_TOKEN`: yangi bot tokeni
   - `ADMIN_IDS`: Telegram admin ID
   - `TARGET_GROUP_URL`: guruh havolasi
   - `INSTAGRAM_URL`: Instagram havolasi
   - `DB_PATH=/data/bot.sqlite3`

5. Railway `Volumes` bo‘limiga mount yaratib, mount path sifatida `/data` kiriting.
6. Deploydan keyin Railway `Deployments` va `Logs` bo‘limida bot logini tekshiring.

Railway service to‘xtatilmasa va volume ulangan bo‘lsa, bot 24/7 ishlaydi hamda SQLite so‘rovlari saqlanib qoladi.
