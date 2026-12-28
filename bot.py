import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)


logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

REWARDS = {
    15: "60",
    20: "120",
    30: "240",
    50: "325",
    65: "660",
    100: "720",
    120: "720 + 120",
}
PUBG_ID_PROMPT = """🎮 PUBG MOBILE UC SOVG‘ASI 🎁

🆔 Iltimos, PUBG Mobile ID raqamingizni yuboring.

⚠️ ID raqamingizni to‘g‘ri kiriting, aks holda UC sovg‘asini yuborishda muammo yuzaga kelishi mumkin.

💎 Omad sizga! 🔥"""
REWARD_SUCCESS = """✅ ID RAQAMINGIZ MUVAFFAQIYATLI TASDIQLANDI!

🎁 UC sovg‘angiz tez orada PUBG Mobile akkauntingizga tushadi.

⏳ Iltimos, biroz kuting!

💎 Bizni tanlaganingiz uchun rahmat! 🔥"""
CONTEST_TEXT = """🎉 *PUBG MOBILE KATTA KONKURS!* 🎮🔥

Aziz PUBG ishqibozlari! Sizlar uchun ajoyib sovg‘alar va yoqimli syurprizlar tayyorladik! ❤️

🏆 *Obunachilar soniga qarab UC sovg‘alari:*

🥉 *15 ta obunachi* — 🎁 60 UC

🥈 *20 ta obunachi* — 🎁 120 UC

🥉 *30 ta obunachi* — 🎁 240 UC

🏅 *50 ta obunachi* — 🎁 325 UC

💎 *65 ta obunachi* — 🎁 660 UC

👑 *100 ta obunachi* — 🎁 720 UC

🔥 *120 ta obunachi* — 🎁 720 + 120 UC

❤️ Har bir marraga yetganimizda sizlarni yanada ajoyib sovg‘alar kutmoqda!

Do‘stlaringizni ham kanalimizga taklif qiling. Keling, birgalikda katta marralarni zabt etamiz!

*Barchangizga omad! UC yutish nasib qilsin!* ❤️🎮🏆"""


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(os.getenv("DB_PATH", "bot.sqlite3"))
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database() -> None:
    with database() as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS invite_links (
                invite_link TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS referrals (
                invited_user_id INTEGER PRIMARY KEY,
                inviter_user_id INTEGER NOT NULL,
                is_member INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'approved'
            );
            CREATE TABLE IF NOT EXISTS manual_referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inviter_user_id INTEGER NOT NULL,
                invited_person TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS reward_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                goal INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                pubg_id TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS user_flow_state (
                user_id INTEGER PRIMARY KEY,
                blocked_until_start INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        referral_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(referrals)")
        }
        if "status" not in referral_columns:
            connection.execute(
                "ALTER TABLE referrals ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'"
            )
        reward_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(reward_requests)")
        }
        if "pubg_id" not in reward_columns:
            connection.execute("ALTER TABLE reward_requests ADD COLUMN pubg_id TEXT")


def get_group_id() -> Optional[int]:
    with database() as connection:
        row = connection.execute(
            "SELECT value FROM settings WHERE key = 'target_group_id'"
        ).fetchone()
    return int(row["value"]) if row else None


def is_admin(user_id: int, admin_ids: set[int]) -> bool:
    return user_id in admin_ids


def is_group_member(chat_member: object) -> bool:
    status = getattr(chat_member, "status", "")
    return status in {"creator", "administrator", "member"} or (
        status == "restricted" and bool(getattr(chat_member, "is_member", False))
    )


def referral_count(user_id: int) -> int:
    with database() as connection:
        row = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM referrals
                 WHERE inviter_user_id = ? AND is_member = 1 AND status = 'approved')
                +
                (SELECT COUNT(*) FROM manual_referrals
                 WHERE inviter_user_id = ? AND status = 'approved') AS total
            """,
            (user_id, user_id),
        ).fetchone()
    return int(row["total"])


def is_flow_blocked(user_id: int) -> bool:
    with database() as connection:
        row = connection.execute(
            "SELECT blocked_until_start FROM user_flow_state WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return bool(row and row["blocked_until_start"])


def set_flow_blocked(user_id: int, blocked: bool) -> None:
    with database() as connection:
        connection.execute(
            """
            INSERT INTO user_flow_state (user_id, blocked_until_start)
            VALUES (?, ?)
            ON CONFLICT(user_id) DO UPDATE
            SET blocked_until_start = excluded.blocked_until_start
            """,
            (user_id, 1 if blocked else 0),
        )


async def membership_keyboard() -> InlineKeyboardMarkup:
    group_url = os.environ["TARGET_GROUP_URL"]
    instagram_url = os.environ["INSTAGRAM_URL"]
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Guruhga qo‘shilish", url=group_url)],
            [InlineKeyboardButton("Instagramga obuna bo‘lish", url=instagram_url)],
            [InlineKeyboardButton("Tekshirish", callback_data="check_membership")],
        ]
    )


def contest_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(f"{goal} ta — {reward} UC", callback_data=f"goal:{goal}")]
        for goal, reward in REWARDS.items()
    ]
    rows.extend(
        [
            [InlineKeyboardButton("Guruh havolasi", callback_data="invite_link")],
            [InlineKeyboardButton("Odam qo‘shdim", callback_data="report_referral")],
            [InlineKeyboardButton("Takliflarim soni", callback_data="my_count")],
        ]
    )
    return InlineKeyboardMarkup(rows)


async def show_membership_gate(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None:
        return
    await message.reply_text(
        "Davom etish uchun guruhga qo‘shiling va Instagram sahifasiga obuna bo‘ling. "
        "Instagram obunasi sovg‘a so‘rovida admin tomonidan tekshiriladi.",
        reply_markup=await membership_keyboard(),
    )


async def show_contest(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    message = update.effective_message
    if message is None:
        return
    await message.reply_text(
        CONTEST_TEXT,
        reply_markup=contest_keyboard(),
        parse_mode=ParseMode.MARKDOWN,
    )


async def replace_gate_with_contest(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = query.message
    if message is None:
        return
    chat_id = message.chat_id
    await message.delete()
    await context.bot.send_message(
        chat_id=chat_id,
        text=CONTEST_TEXT,
        reply_markup=contest_keyboard(),
        parse_mode=ParseMode.MARKDOWN,
    )


async def is_user_in_group(
    user_id: int, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    group_id = get_group_id()
    if group_id is None:
        return False
    member = await context.bot.get_chat_member(chat_id=group_id, user_id=user_id)
    return is_group_member(member)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return
    if is_admin(user.id, context.bot_data["admin_ids"]):
        with database() as connection:
            people_count = connection.execute(
                "SELECT COUNT(*) FROM manual_referrals WHERE status = 'pending'"
            ).fetchone()[0]
            reward_count = connection.execute(
                "SELECT COUNT(*) FROM reward_requests WHERE status = 'pending'"
            ).fetchone()[0]
        await message.reply_text(
            "🛠 Admin rejimi\n"
            f"Kutilayotgan odam so‘rovlari: {people_count}\n"
            f"Kutilayotgan sovg‘a so‘rovlari: {reward_count}\n"
            "Har bir so‘rovdagi Tasdiqlash yoki Rad etish tugmasidan foydalaning."
        )
        return

    set_flow_blocked(user.id, False)
    context.user_data.pop("awaiting_referral_report", None)
    context.user_data.pop("selected_goal", None)

    if get_group_id() is None:
        await message.reply_text(
            "🔒 Guruhga qo‘shiling va Instagram sahifasiga obuna bo‘ling.\n"
            "Bot guruhga kirmagani uchun obuna avtomatik tekshirilmaydi; admin "
            "so‘rovingizni ko‘rib chiqayotganda qo‘lda tekshiradi.",
            reply_markup=await membership_keyboard(),
        )
        return

    try:
        member = await is_user_in_group(user.id, context)
    except TelegramError:
        logger.exception("Guruh a'zoligini tekshirishda xatolik")
        if update.effective_message:
            await update.effective_message.reply_text(
                "Guruh a’zoligini tekshirib bo‘lmadi. Bot guruhda admin ekanini tekshiring."
            )
        return

    if member:
        await show_contest(update, context)
    else:
        await show_membership_gate(update, context)


async def set_group(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    user = update.effective_user
    message = update.effective_message
    if chat is None or user is None or message is None:
        return
    if chat.type == "private":
        await message.reply_text("Bu buyruqni maqsad guruh ichida yuboring.")
        return
    if not is_admin(user.id, context.bot_data["admin_ids"]):
        await message.reply_text("Bu buyruq faqat sozlangan adminlar uchun.")
        return

    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError:
        logger.exception("Botning guruhdagi huquqlarini tekshirishda xatolik")
        await message.reply_text("Botning guruhdagi huquqlarini tekshirib bo‘lmadi.")
        return

    if getattr(bot_member, "status", "") not in {"administrator", "creator"} or not getattr(
        bot_member, "can_invite_users", False
    ):
        await message.reply_text(
            "Botni guruhga admin qiling va unga taklif havolalarini yaratish huquqini bering."
        )
        return

    with database() as connection:
        connection.execute(
            """
            INSERT INTO settings (key, value) VALUES ('target_group_id', ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (str(chat.id),),
        )
    await message.reply_text("Maqsad guruhi saqlandi. Bot ishlashga tayyor.")


async def show_count(query, user_id: int) -> None:
    count = referral_count(user_id)
    next_goal = next((goal for goal in REWARDS if count < goal), None)
    if next_goal is None:
        text = f"Faol takliflaringiz: {count} ta. Barcha marralarga yetdingiz!"
    else:
        text = (
            f"Faol takliflaringiz: {count} ta.\n"
            f"Keyingi sovg‘a marrasi: {next_goal} ta."
        )
    await query.answer()
    await query.message.reply_text(text, reply_markup=contest_keyboard())


async def get_or_create_invite_link(
    user_id: int, context: ContextTypes.DEFAULT_TYPE
) -> str:
    with database() as connection:
        row = connection.execute(
            """
            SELECT invite_link FROM invite_links
            WHERE owner_user_id = ? ORDER BY rowid DESC LIMIT 1
            """,
            (user_id,),
        ).fetchone()
    if row:
        return str(row["invite_link"])

    group_id = get_group_id()
    if group_id is None:
        raise RuntimeError("Maqsad guruhi sozlanmagan")
    link = await context.bot.create_chat_invite_link(
        chat_id=group_id,
        name=f"ref-{user_id}",
    )
    with database() as connection:
        connection.execute(
            "INSERT INTO invite_links (invite_link, owner_user_id) VALUES (?, ?)",
            (link.invite_link, user_id),
        )
    return link.invite_link


async def create_reward_request(
    query, goal: int, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = query.from_user
    if is_flow_blocked(user.id):
        await query.answer(
            "Admin rad etgan. Jarayonni yangidan boshlash uchun /start bosing.",
            show_alert=True,
        )
        return
    count = referral_count(user.id)

    with database() as connection:
        pending = connection.execute(
            """
            SELECT id FROM reward_requests
            WHERE user_id = ?
              AND goal = ?
              AND (
                status IN ('pending', 'awaiting_pubg_id', 'awaiting_delivery')
                OR status = 'approved'
              )
            """,
            (user.id, goal),
        ).fetchone()
        if pending:
            await query.answer(
                "Bu marradagi so‘rovingiz admin ko‘rib chiqishida yoki tasdiqlangan.",
                show_alert=True,
            )
            return
        cursor = connection.execute(
            "INSERT INTO reward_requests (user_id, goal) VALUES (?, ?)",
            (user.id, goal),
        )
        request_id = cursor.lastrowid

    username = f"@{user.username}" if user.username else user.full_name
    admin_text = (
        "🎁 Yangi sovg‘a so‘rovi\n"
        f"Foydalanuvchi: {username}\n"
        f"Telegram ID: {user.id}\n"
        f"Tanlangan sovg‘a: {REWARDS[goal]} UC ({goal} ta taklif)\n"
        f"Hozirgi faol takliflar: {count} ta\n"
        "Instagram obunasini va takliflarni tekshiring."
    )
    admin_keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Tasdiqlash", callback_data=f"review:approve:{request_id}"
                ),
                InlineKeyboardButton(
                    "Rad etish", callback_data=f"review:reject:{request_id}"
                ),
            ]
        ]
    )
    delivered = 0
    for admin_id in context.bot_data["admin_ids"]:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=admin_text,
                reply_markup=admin_keyboard,
            )
            delivered += 1
        except TelegramError:
            logger.exception(
                "Admin chatiga sovg‘a so‘rovini yuborib bo‘lmadi: %s", admin_id
            )
    if delivered == 0:
        with database() as connection:
            connection.execute(
                "UPDATE reward_requests SET status = 'delivery_failed' WHERE id = ?",
                (request_id,),
            )
        await query.answer("So‘rov adminga yuborilmadi. Admin botga /start yuborsin.", show_alert=True)
        return

    await query.answer()


async def submit_manual_referral(
    update: Update, context: ContextTypes.DEFAULT_TYPE, invited_person: str
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None:
        return

    person = invited_person.strip()
    username = person.removeprefix("@")
    valid_username = (
        person.startswith("@")
        and 5 <= len(username) <= 32
        and re.fullmatch(r"[A-Za-z0-9_]+", username) is not None
    )
    if not person.isdigit() and not valid_username:
        await message.reply_text(
            "Iltimos, taklif qilingan odamning Telegram ID raqamini yoki @username’ini yuboring."
        )
        return

    with database() as connection:
        duplicate = connection.execute(
            """
            SELECT id FROM manual_referrals
            WHERE lower(invited_person) = lower(?)
              AND status IN ('pending', 'approved')
            """,
            (person,),
        ).fetchone()
        if duplicate:
            context.user_data.pop("awaiting_referral_report", None)
            await message.reply_text(
                "Bu odam haqida so‘rov allaqachon yuborilgan yoki tasdiqlangan."
            )
            return
        cursor = connection.execute(
            """
            INSERT INTO manual_referrals (inviter_user_id, invited_person)
            VALUES (?, ?)
            """,
            (user.id, person),
        )
        request_id = cursor.lastrowid

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "Tasdiqlash", callback_data=f"manual:approve:{request_id}"
                ),
                InlineKeyboardButton(
                    "Rad etish", callback_data=f"manual:reject:{request_id}"
                ),
            ]
        ]
    )
    admin_text = (
        "👤 Yangi odam qo‘shish so‘rovi\n"
        f"Taklif qilgan foydalanuvchi ID: {user.id}\n"
        f"Qo‘shilgan odam: {person}\n"
        "Guruhda qo‘shilganini tekshirib, qaror qiling."
    )
    delivered = 0
    for admin_id in context.bot_data["admin_ids"]:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=admin_text,
                reply_markup=keyboard,
            )
            delivered += 1
        except TelegramError:
            logger.exception("Odam qo‘shish so‘rovini admin chatiga yuborib bo‘lmadi: %s", admin_id)
    if delivered == 0:
        with database() as connection:
            connection.execute(
                "UPDATE manual_referrals SET status = 'delivery_failed' WHERE id = ?",
                (request_id,),
            )
        await message.reply_text(
            "So‘rov adminga yuborilmadi. Admin botga shaxsiy chatda /start yuborsin."
        )
        return

    context.user_data.pop("awaiting_referral_report", None)
    await message.reply_text(
        "So‘rovingiz adminga yuborildi. Admin guruhni tekshirib tasdiqlaydi yoki rad etadi."
    )


async def handle_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    query = update.callback_query
    if query is None or query.data is None:
        return
    user = query.from_user
    data = query.data

    if data.startswith("delivery:"):
        await review_delivery(query, context)
        return
    if data.startswith("review:"):
        await review_request(query, context)
        return
    if data.startswith("referral:"):
        await review_referral(query, context)
        return
    if data.startswith("manual:"):
        await review_manual_referral(query, context)
        return

    if is_flow_blocked(user.id):
        await query.answer(
            "Admin rad etgan. Jarayonni yangidan boshlash uchun /start bosing.",
            show_alert=True,
        )
        return

    if get_group_id() is None:
        if data == "check_membership":
            await query.answer("Davom eting. Admin obunani qo‘lda tekshiradi.")
            await replace_gate_with_contest(query, context)
            return
        if data.startswith("goal:"):
            goal = int(data.split(":", 1)[1])
            if goal not in REWARDS:
                await query.answer("Noto‘g‘ri sovg‘a tanlovi.", show_alert=True)
                return
            context.user_data["selected_goal"] = goal
            await query.answer()
            await query.message.reply_text(
                f"{goal} ta taklif sovg‘asini tanladingiz. Pastdagi tugmani bosing:",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Tekshirish", callback_data="verify_reward")]]
                ),
            )
            return
        if data == "verify_reward":
            goal = context.user_data.pop("selected_goal", None)
            if goal not in REWARDS:
                await query.answer(
                    "Avval sovg‘a marralaridan birini tanlang.", show_alert=True
                )
                return
            await create_reward_request(query, goal, context)
            return
        if data == "report_referral":
            context.user_data["awaiting_referral_report"] = True
            await query.answer()
            await query.message.reply_text(
                "Qo‘shilgan odamning Telegram ID raqamini yoki @username’ini yuboring. "
                "Admin guruhda tekshirib tasdiqlaydi yoki rad etadi."
            )
            return
        if data == "my_count":
            await show_count(query, user.id)
            return
        if data == "invite_link":
            await query.answer()
            await query.message.reply_text(
                "Do‘stlaringizga yuborish uchun guruh havolasi:",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("Guruhga qo‘shilish", url=os.environ["TARGET_GROUP_URL"])]]
                ),
            )
            return
        await query.answer("Noma’lum tugma.", show_alert=True)
        return

    if data == "check_membership":
        try:
            member = await is_user_in_group(user.id, context)
        except TelegramError:
            logger.exception("Guruh a'zoligini tekshirishda xatolik")
            await query.answer("Tekshirib bo‘lmadi. Keyinroq qayta urinib ko‘ring.", show_alert=True)
            return
        if member:
            await query.answer("A’zolik tasdiqlandi.")
            await replace_gate_with_contest(query, context)
        else:
            await query.answer("Avval guruhga qo‘shiling.", show_alert=True)
        return

    try:
        member = await is_user_in_group(user.id, context)
    except TelegramError:
        logger.exception("Guruh a'zoligini tekshirishda xatolik")
        await query.answer("Tekshirib bo‘lmadi. Keyinroq qayta urinib ko‘ring.", show_alert=True)
        return
    if not member:
        await query.answer("Avval guruhga qo‘shiling.", show_alert=True)
        await query.message.reply_text(
            "Davom etish uchun avval guruhga qo‘shiling.",
            reply_markup=await membership_keyboard(),
        )
        return

    if data == "my_count":
        await show_count(query, user.id)
    elif data == "invite_link":
        try:
            invite_link = await get_or_create_invite_link(user.id, context)
        except TelegramError:
            logger.exception("Shaxsiy taklif havolasini yaratishda xatolik")
            await query.answer(
                "Taklif havolasi yaratilmadi. Bot admin huquqlarini tekshiring.",
                show_alert=True,
            )
            return
        await query.answer()
        await query.message.reply_text(
            f"Do‘stlaringizni shu shaxsiy havola orqali guruhga taklif qiling:\n{invite_link}"
        )
    elif data.startswith("goal:"):
        goal = int(data.split(":", 1)[1])
        if goal not in REWARDS:
            await query.answer("Noto‘g‘ri sovg‘a tanlovi.", show_alert=True)
            return
        context.user_data["selected_goal"] = goal
        await query.answer()
        await query.message.reply_text(
            f"{goal} ta taklif sovg‘asini tanladingiz. Pastdagi tugmani bosing:",
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton("Tekshirish", callback_data="verify_reward")]]
            ),
        )
    elif data == "verify_reward":
        goal = context.user_data.pop("selected_goal", None)
        if goal not in REWARDS:
            await query.answer("Avval sovg‘a marralaridan birini tanlang.", show_alert=True)
            return
        await create_reward_request(query, goal, context)
    elif data == "report_referral":
        context.user_data["awaiting_referral_report"] = True
        await query.answer()
        await query.message.reply_text(
            "Qo‘shilgan odamning Telegram ID raqamini yoki @username’ini yuboring. "
            "Admin guruhda tekshirib tasdiqlaydi yoki rad etadi."
        )


async def review_request(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    admin_ids = context.bot_data["admin_ids"]
    if query.from_user.id not in admin_ids:
        await query.answer("Bu tugmalar faqat admin uchun.", show_alert=True)
        return

    _, action, raw_request_id = query.data.split(":")
    if action not in {"approve", "reject"}:
        await query.answer("Noto‘g‘ri amal.", show_alert=True)
        return
    request_id = int(raw_request_id)
    with database() as connection:
        request = connection.execute(
            "SELECT user_id, goal, status FROM reward_requests WHERE id = ?",
            (request_id,),
        ).fetchone()
        if request is None or request["status"] != "pending":
            await query.answer("Bu so‘rov allaqachon ko‘rib chiqilgan.", show_alert=True)
            return
        if action == "approve":
            active_request = connection.execute(
                """
                SELECT id FROM reward_requests
                WHERE user_id = ? AND id != ?
                  AND status IN ('awaiting_pubg_id', 'awaiting_delivery')
                LIMIT 1
                """,
                (request["user_id"], request_id),
            ).fetchone()
            if active_request:
                await query.answer(
                    "Avval foydalanuvchining amaldagi sovg‘a so‘rovini yakunlang.",
                    show_alert=True,
                )
                return
        status = "awaiting_pubg_id" if action == "approve" else "rejected"
        connection.execute(
            "UPDATE reward_requests SET status = ? WHERE id = ?",
            (status, request_id),
        )

    if action == "approve":
        user_text = "✅ So‘rovingiz tasdiqlandi.\n\n" + PUBG_ID_PROMPT
        admin_text = "✅ So‘rov tasdiqlandi. PUBG ID foydalanuvchidan so‘raldi."
    else:
        set_flow_blocked(request["user_id"], True)
        user_text = (
            "❌ So‘rovingiz admin tomonidan rad etildi.\n\n"
            "Jarayon to‘xtatildi. Qaytadan boshlash uchun /start bosing."
        )
        admin_text = "❌ So‘rov rad etildi."

    try:
        await context.bot.send_message(chat_id=request["user_id"], text=user_text)
    except TelegramError:
        logger.exception("So‘rov natijasini foydalanuvchiga yuborib bo‘lmadi")
        admin_text += " Foydalanuvchiga xabar yuborilmadi."
    await query.answer(admin_text)
    await query.edit_message_reply_markup(reply_markup=None)


async def collect_pubg_id(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    message = update.effective_message
    if user is None or message is None or message.text is None:
        return

    if is_flow_blocked(user.id):
        await message.reply_text(
            "Jarayon to‘xtatilgan. Qaytadan boshlash uchun /start bosing."
        )
        return

    if context.user_data.get("awaiting_referral_report"):
        await submit_manual_referral(update, context, message.text)
        return

    pubg_id = message.text.strip()
    with database() as connection:
        request = connection.execute(
            """
            SELECT id, goal FROM reward_requests
            WHERE user_id = ? AND status = 'awaiting_pubg_id'
            ORDER BY id DESC LIMIT 1
            """,
            (user.id,),
        ).fetchone()
    if request is None:
        return
    if not pubg_id.isdigit():
        await message.reply_text("PUBG ID raqami faqat raqamlardan iborat bo‘lishi kerak.")
        return

    request_id = request["id"]
    with database() as connection:
        connection.execute(
            """
            UPDATE reward_requests SET status = 'awaiting_delivery', pubg_id = ?
            WHERE id = ? AND status = 'awaiting_pubg_id'
            """,
            (pubg_id, request_id),
        )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "UC yuborildi", callback_data=f"delivery:sent:{request_id}"
                ),
                InlineKeyboardButton(
                    "Rad etish", callback_data=f"delivery:reject:{request_id}"
                ),
            ]
        ]
    )
    delivered = 0
    for admin_id in context.bot_data["admin_ids"]:
        try:
            await context.bot.send_message(
                chat_id=admin_id,
                text=(
                    "🎮 PUBG ID sovg‘a uchun yuborildi\n"
                    f"Foydalanuvchi Telegram ID: {user.id}\n"
                    f"PUBG ID: {pubg_id}\n"
                    f"Sovg‘a: {REWARDS[request['goal']]} UC\n"
                    "ID’ni tekshiring va UC’ni o‘yinda yuborgach “UC yuborildi”ni bosing."
                ),
                reply_markup=keyboard,
            )
            delivered += 1
        except TelegramError:
            logger.exception("PUBG ID so‘rovini admin chatiga yuborib bo‘lmadi: %s", admin_id)
    if delivered == 0:
        with database() as connection:
            connection.execute(
                """
                UPDATE reward_requests
                SET status = 'awaiting_pubg_id', pubg_id = NULL WHERE id = ?
                """,
                (request_id,),
            )
        await message.reply_text(
            "ID adminga yuborilmadi. Admin botga /start yuborganini tekshiring va qayta urinib ko‘ring."
        )
        return

    await message.reply_text(
        "PUBG ID adminga yuborildi. Admin ID’ni tekshiradi va UC’ni yuborgach sizga xabar beradi."
    )


async def review_delivery(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    if query.from_user.id not in context.bot_data["admin_ids"]:
        await query.answer("Bu tugmalar faqat admin uchun.", show_alert=True)
        return

    _, action, raw_request_id = query.data.split(":")
    if action not in {"sent", "reject"}:
        await query.answer("Noto‘g‘ri amal.", show_alert=True)
        return
    request_id = int(raw_request_id)
    with database() as connection:
        request = connection.execute(
            """
            SELECT user_id, status FROM reward_requests
            WHERE id = ? AND status = 'awaiting_delivery'
            """,
            (request_id,),
        ).fetchone()
        if request is None:
            await query.answer("Bu so‘rov allaqachon ko‘rib chiqilgan.", show_alert=True)
            return
        status = "approved" if action == "sent" else "rejected"
        connection.execute(
            "UPDATE reward_requests SET status = ? WHERE id = ?",
            (status, request_id),
        )

    if action == "sent":
        user_text = REWARD_SUCCESS
        admin_text = "✅ UC yuborildi deb belgilandi."
    else:
        user_text = "So‘rovingiz admin tomonidan rad etildi. PUBG ID yoki sovg‘a ma’lumotini tekshiring."
        admin_text = "❌ Sovg‘a so‘rovi rad etildi."
    try:
        await context.bot.send_message(chat_id=request["user_id"], text=user_text)
    except TelegramError:
        logger.exception("Sovg‘a natijasini foydalanuvchiga yuborib bo‘lmadi")
        admin_text += " Foydalanuvchiga xabar yuborilmadi."
    await query.answer(admin_text)
    await query.edit_message_reply_markup(reply_markup=None)


async def review_referral(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    if query.from_user.id not in context.bot_data["admin_ids"]:
        await query.answer("Bu tugmalar faqat admin uchun.", show_alert=True)
        return

    _, action, raw_invited_user_id = query.data.split(":")
    if action not in {"approve", "reject"}:
        await query.answer("Noto‘g‘ri amal.", show_alert=True)
        return
    invited_user_id = int(raw_invited_user_id)

    with database() as connection:
        referral = connection.execute(
            """
            SELECT inviter_user_id, is_member, status
            FROM referrals WHERE invited_user_id = ?
            """,
            (invited_user_id,),
        ).fetchone()
        if referral is None or referral["status"] != "pending":
            await query.answer("Bu taklif allaqachon ko‘rib chiqilgan.", show_alert=True)
            return
        if action == "approve" and not referral["is_member"]:
            await query.answer(
                "Bu odam guruhdan chiqib ketgan. Hozircha tasdiqlab bo‘lmaydi.",
                show_alert=True,
            )
            return
        status = "approved" if action == "approve" else "rejected"
        connection.execute(
            "UPDATE referrals SET status = ? WHERE invited_user_id = ?",
            (status, invited_user_id),
        )

    inviter_user_id = referral["inviter_user_id"]
    count = referral_count(inviter_user_id)
    if action == "approve":
        message = f"✅ Admin taklif qilgan odamingizni tasdiqladi. Faol tasdiqlangan takliflaringiz: {count} ta."
        admin_message = "✅ Taklif tasdiqlandi."
    else:
        message = "❌ Admin bu taklifni hisobga olmadi."
        admin_message = "❌ Taklif rad etildi."

    try:
        await context.bot.send_message(chat_id=inviter_user_id, text=message)
    except TelegramError:
        logger.exception(
            "Taklif natijasini taklif qilgan foydalanuvchiga yuborib bo‘lmadi: %s",
            inviter_user_id,
        )
        admin_message += " Taklif qilgan odamga xabar yuborilmadi."
    await query.answer(admin_message)
    await query.edit_message_reply_markup(reply_markup=None)


async def review_manual_referral(query, context: ContextTypes.DEFAULT_TYPE) -> None:
    if query.from_user.id not in context.bot_data["admin_ids"]:
        await query.answer("Bu tugmalar faqat admin uchun.", show_alert=True)
        return

    _, action, raw_request_id = query.data.split(":")
    if action not in {"approve", "reject"}:
        await query.answer("Noto‘g‘ri amal.", show_alert=True)
        return
    request_id = int(raw_request_id)
    with database() as connection:
        request = connection.execute(
            """
            SELECT inviter_user_id, invited_person, status
            FROM manual_referrals WHERE id = ?
            """,
            (request_id,),
        ).fetchone()
        if request is None or request["status"] != "pending":
            await query.answer("Bu so‘rov allaqachon ko‘rib chiqilgan.", show_alert=True)
            return
        status = "approved" if action == "approve" else "rejected"
        connection.execute(
            "UPDATE manual_referrals SET status = ? WHERE id = ?",
            (status, request_id),
        )

    inviter_id = request["inviter_user_id"]
    if action == "approve":
        count = referral_count(inviter_id)
        user_text = (
            f"✅ Admin {request['invited_person']} qo‘shilganini tasdiqladi.\n"
            f"Tasdiqlangan odamlaringiz: {count} ta."
        )
        admin_text = "✅ Odam qo‘shish tasdiqlandi."
    else:
        user_text = f"❌ Admin {request['invited_person']} haqidagi so‘rovni rad etdi."
        admin_text = "❌ Odam qo‘shish so‘rovi rad etildi."

    try:
        await context.bot.send_message(chat_id=inviter_id, text=user_text)
    except TelegramError:
        logger.exception(
            "Qo‘shish so‘rovi natijasini foydalanuvchiga yuborib bo‘lmadi: %s",
            inviter_id,
        )
        admin_text += " Foydalanuvchiga xabar yuborilmadi."
    await query.answer(admin_text)
    await query.edit_message_reply_markup(reply_markup=None)


async def track_group_member(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    change = update.chat_member
    group_id = get_group_id()
    if change is None or group_id is None or change.chat.id != group_id:
        return

    invited_user = change.new_chat_member.user
    if invited_user.is_bot:
        return

    was_member = is_group_member(change.old_chat_member)
    is_member = is_group_member(change.new_chat_member)
    invite_link = change.invite_link.invite_link if change.invite_link else None

    new_referral = None
    with database() as connection:
        referral = connection.execute(
            """
            SELECT inviter_user_id, is_member, status
            FROM referrals WHERE invited_user_id = ?
            """,
            (invited_user.id,),
        ).fetchone()
        if not was_member and is_member and invite_link:
            link_owner = connection.execute(
                "SELECT owner_user_id FROM invite_links WHERE invite_link = ?",
                (invite_link,),
            ).fetchone()
            if link_owner and int(link_owner["owner_user_id"]) != invited_user.id:
                if referral is None:
                    inviter_user_id = int(link_owner["owner_user_id"])
                    connection.execute(
                        """
                        INSERT INTO referrals
                            (invited_user_id, inviter_user_id, is_member, status)
                        VALUES (?, ?, 1, 'pending')
                        """,
                        (invited_user.id, inviter_user_id),
                    )
                    new_referral = (inviter_user_id, invited_user)
        if referral and was_member != is_member:
            connection.execute(
                "UPDATE referrals SET is_member = ? WHERE invited_user_id = ?",
                (1 if is_member else 0, invited_user.id),
            )

    if new_referral:
        inviter_user_id, invited_user = new_referral
        invited_name = (
            f"@{invited_user.username}" if invited_user.username else invited_user.full_name
        )
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "Tasdiqlash",
                        callback_data=f"referral:approve:{invited_user.id}",
                    ),
                    InlineKeyboardButton(
                        "Rad etish",
                        callback_data=f"referral:reject:{invited_user.id}",
                    ),
                ]
            ]
        )
        delivered = 0
        for admin_id in context.bot_data["admin_ids"]:
            try:
                await context.bot.send_message(
                    chat_id=admin_id,
                    text=(
                        "👤 Yangi taklif tekshiruvi\n"
                        f"Guruhga qo‘shilgan: {invited_name}\n"
                        f"A’zo Telegram ID: {invited_user.id}\n"
                        f"Taklif qilgan foydalanuvchi ID: {inviter_user_id}\n"
                        "A’zolikni tekshirib, qaror qiling."
                    ),
                    reply_markup=keyboard,
                )
                delivered += 1
            except TelegramError:
                logger.exception(
                    "Yangi taklifni admin chatiga yuborib bo‘lmadi: %s", admin_id
                )
        if delivered == 0:
            logger.error(
                "Taklif %s adminlarga yetkazilmadi; u pending holatda qoldi",
                invited_user.id,
            )


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if user and message:
        await message.reply_text(f"Telegram ID: {user.id}")


def main() -> None:
    load_dotenv(Path(__file__).resolve().with_name(".env"))
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    raw_admin_ids = os.getenv("ADMIN_IDS", "")
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN muhit o‘zgaruvchisi berilmagan.")
    if not raw_admin_ids.strip():
        raise RuntimeError("ADMIN_IDS muhit o‘zgaruvchisi berilmagan.")
    if not os.getenv("TARGET_GROUP_URL") or not os.getenv("INSTAGRAM_URL"):
        raise RuntimeError("TARGET_GROUP_URL va INSTAGRAM_URL muhit o‘zgaruvchilarini kiriting.")

    admin_ids = {int(value.strip()) for value in raw_admin_ids.split(",") if value.strip()}
    if not admin_ids:
        raise RuntimeError("ADMIN_IDS ichida kamida bitta Telegram ID bo‘lishi kerak.")

    initialize_database()
    application = Application.builder().token(token).build()
    application.bot_data["admin_ids"] = admin_ids

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("id", show_id))
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, collect_pubg_id)
    )
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
