#!/usr/bin/env python3
"""
Kauniaisten Radiokerho – Telegram-porttivartijabot
===================================================
Tarkistaa uudet jäsenet radioaiheisilla monivalintakysymyksillä.
Väärä vastaus tai aikarajaylitys → porttikielto.
Kaikki oikein → täydet jäsenoikeudet ryhmässä.
"""

import asyncio
import logging
import os

from telegram import (
    ChatMember,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.constants import ChatMemberStatus
from telegram.error import BadRequest, Forbidden
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ChatMemberHandler,
    CommandHandler,
    ContextTypes,
)

# ─── ASETUKSET ────────────────────────────────────────────────────────────────

BOT_TOKEN = os.environ["BOT_TOKEN"]  # aseta ympäristömuuttujaan, ks. .env.example

# Kuinka monta minuuttia aikaa vastata – muuten potku + porttikielto
TIMEOUT_MINUTES = 10

# 0 = yksikin väärä vastaus → heti ulos
# 1 = yksi väärä sallitaan (kolmas epäonnistuminen potkii)
MAX_WRONG_ANSWERS = 0

# Viestin loppuun liitettävä allekirjoitus onnistuessa (vaihda kerhosi kutsumerkki)
WELCOME_SIGN = "73 de OH2XYZ"  # ← VAIHDA TÄHÄN KERHOSI KUTSUMERKKI

# ─── KYSYMYKSET ───────────────────────────────────────────────────────────────
# Muokkaa options-listaa ja correct-indeksiä tarpeen mukaan.
# correct = oikean vastauksen indeksi (0 = ensimmäinen vaihtoehto)

QUESTIONS = [
    {
        "q": (
            "📻 Millä taajuusalueella toimii 2 metrin (VHF) "
            "amatööriradiobändi?"
        ),
        "options": [
            "144–146 MHz",
            "430–440 MHz",
            "88–108 MHz (FM-kaupallinen radio)",
            "26,960–27,410 MHz (CB-radio)",
        ],
        "correct": 0,
    },
    {
        "q": (
            "🏅 Minkä radioamatööritutkinnon voi suorittaa "
            "Suomessa HAREC-sopimuksen mukaisena?"
        ),
        "options": [
            "Radioamatööritutkinto (RAT) – A- ja B-luokka",
            "CB-ajokortti",
            "Hätätaajuuslisenssi",
            "EU-radiolupatodistus",
        ],
        "correct": 0,
    },
    {
        "q": "📡 Mitä Q-koodi QTH tarkoittaa?",
        "options": [
            "Sijaintini on… / Mikä on sijaintisi?",
            "Vahvistan vastaanottaneeni (kuittaus)",
            "Siirrytään toiselle taajuudelle",
            "Kutsun yleisesti (CQ)",
        ],
        "correct": 0,
    },
    {
        "q": (
            "🏠 Missä kaupungissa Kauniaisten radiokerho toimii?\n\n"
            # ↓ Voit korvata tämän kerhosi tarkemmalla faktakysymyksellä,
            #   esim. perusvuosi, kerhohuoneen sijainti, tapahtuma tms.
            "Vinkki: kerho on pienen kaupungin sisällä suuressa kaupungissa."
        ),
        "options": [
            "Kauniainen (Grankulla)",
            "Espoo",
            "Helsinki",
            "Vantaa",
        ],
        "correct": 0,
    },
]

# ─── KÄYTTÖOIKEUDET ───────────────────────────────────────────────────────────

RESTRICTED = ChatPermissions(
    can_send_messages=False,
    can_send_audios=False,
    can_send_documents=False,
    can_send_photos=False,
    can_send_videos=False,
    can_send_video_notes=False,
    can_send_voice_notes=False,
    can_send_polls=False,
    can_send_other_messages=False,
    can_add_web_page_previews=False,
    can_invite_users=False,
    can_pin_messages=False,
)

FULL_PERMISSIONS = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
    can_invite_users=True,
)

# ─── SESSIOTILA ───────────────────────────────────────────────────────────────
# Avain: user_id (int)
# Arvo: {
#   "chat_id": int,
#   "q_idx": int,        # seuraava kysymys
#   "wrong": int,        # väärät vastaukset
#   "msg_ids": [int],    # poistettavat viestiIDt
#   "task": asyncio.Task # timeout-ajastin
# }

sessions: dict[int, dict] = {}

logger = logging.getLogger(__name__)

# ─── APUFUNKTIOT ──────────────────────────────────────────────────────────────


def build_keyboard(
    options: list[str], q_idx: int, user_id: int
) -> InlineKeyboardMarkup:
    """Rakentaa monivalintanäppäimistön."""
    buttons = [
        [
            InlineKeyboardButton(
                text=opt,
                callback_data=f"ans:{user_id}:{q_idx}:{i}",
            )
        ]
        for i, opt in enumerate(options)
    ]
    return InlineKeyboardMarkup(buttons)


async def safe_delete(chat_id: int, msg_id: int, context: ContextTypes.DEFAULT_TYPE):
    try:
        await context.bot.delete_message(chat_id, msg_id)
    except (BadRequest, Forbidden):
        pass


async def delete_session_messages(
    session: dict, context: ContextTypes.DEFAULT_TYPE
):
    for mid in session.get("msg_ids", []):
        await safe_delete(session["chat_id"], mid, context)


async def kick_and_ban(
    chat_id: int, user_id: int, context: ContextTypes.DEFAULT_TYPE
):
    try:
        await context.bot.ban_chat_member(chat_id, user_id)
        logger.info("Porttikielto: käyttäjä %d, chatti %d", user_id, chat_id)
    except (BadRequest, Forbidden) as exc:
        logger.warning("Porttikielto epäonnistui: %s", exc)


async def timeout_handler(
    user_id: int, chat_id: int, context: ContextTypes.DEFAULT_TYPE
):
    """Odottaa aikarajan ja potkii käyttäjän ulos, jos sessio on yhä auki."""
    await asyncio.sleep(TIMEOUT_MINUTES * 60)

    session = sessions.pop(user_id, None)
    if session is None:
        return  # käyttäjä ehti jo vastata

    await delete_session_messages(session, context)

    try:
        note = await context.bot.send_message(
            chat_id,
            f"⏰ Käyttäjä ei vastannut {TIMEOUT_MINUTES} minuutissa "
            f"ja on poistettu ryhmästä.",
        )
        await asyncio.sleep(15)
        await safe_delete(chat_id, note.message_id, context)
    except (BadRequest, Forbidden):
        pass

    await kick_and_ban(chat_id, user_id, context)


# ─── KÄSITTELIJÄT ─────────────────────────────────────────────────────────────


async def on_member_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Käynnistyy kun uusi jäsen liittyy ryhmään."""
    result = update.chat_member
    if result is None:
        return

    old = result.old_chat_member.status
    new = result.new_chat_member.status
    user = result.new_chat_member.user

    # Ohita botit ja ei-liittymistapahtumat
    if user.is_bot:
        return
    if old not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED):
        return
    if new != ChatMemberStatus.MEMBER:
        return

    chat_id = result.chat.id
    user_id = user.id

    # Rajoitetaan heti – käyttäjä ei voi kirjoittaa ennen hyväksyntää
    try:
        await context.bot.restrict_chat_member(chat_id, user_id, RESTRICTED)
    except (BadRequest, Forbidden) as exc:
        logger.warning(
            "Rajoitus epäonnistui käyttäjälle %d: %s", user_id, exc
        )
        return

    # Ensimmäinen kysymys
    q = QUESTIONS[0]
    keyboard = build_keyboard(q["options"], 0, user_id)
    intro = (
        f"👋 Tervetuloa, {user.mention_html()}!\n\n"
        f"Ennen kuin pääset mukaan, sinun täytyy vastata "
        f"{len(QUESTIONS)} radioaiheiseen kysymykseen oikein.\n"
        f"Sinulla on {TIMEOUT_MINUTES} minuuttia aikaa.\n\n"
        f"<b>Kysymys 1/{len(QUESTIONS)}:</b>\n{q['q']}"
    )

    try:
        msg = await context.bot.send_message(
            chat_id, intro, reply_markup=keyboard, parse_mode="HTML"
        )
    except (BadRequest, Forbidden) as exc:
        logger.error("Kysymysviestin lähetys epäonnistui: %s", exc)
        return

    task = asyncio.create_task(timeout_handler(user_id, chat_id, context))

    sessions[user_id] = {
        "chat_id": chat_id,
        "q_idx": 0,
        "wrong": 0,
        "msg_ids": [msg.message_id],
        "task": task,
    }


async def on_answer(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Käsittelee inline-napin painalluksen (käyttäjän vastaus)."""
    query = update.callback_query
    if query is None:
        return

    # Jäsennä callback-data: ans:{user_id}:{q_idx}:{answer_idx}
    try:
        _, uid_s, q_idx_s, ans_s = query.data.split(":")
        target_id = int(uid_s)
        q_idx = int(q_idx_s)
        ans_idx = int(ans_s)
    except (ValueError, AttributeError):
        return

    # Vain oikea käyttäjä saa vastata omiin kysymyksiinsä
    if query.from_user.id != target_id:
        await query.answer("Tämä kysymys ei ole sinulle. 🙂", show_alert=True)
        return

    session = sessions.get(target_id)
    if session is None:
        await query.answer("Sessio on vanhentunut.", show_alert=True)
        return

    await query.answer()  # poistetaan latausspinni napista

    chat_id = session["chat_id"]
    correct = QUESTIONS[q_idx]["correct"]
    is_correct = ans_idx == correct

    if not is_correct:
        session["wrong"] += 1
        if session["wrong"] > MAX_WRONG_ANSWERS:
            # Epäonnistuminen – poistetaan ja porttikielletään
            session["task"].cancel()
            sessions.pop(target_id, None)
            chosen_text = QUESTIONS[q_idx]["options"][ans_idx]
            await delete_session_messages(session, context)
            try:
                fail_msg = await context.bot.send_message(
                    chat_id,
                    f"❌ Väärä vastaus: <i>{chosen_text}</i>\n"
                    f"{query.from_user.first_name} ei läpäissyt tarkistusta "
                    f"ja on poistettu ryhmästä.",
                    parse_mode="HTML",
                )
                await asyncio.sleep(15)
                await safe_delete(chat_id, fail_msg.message_id, context)
            except (BadRequest, Forbidden):
                pass
            await kick_and_ban(chat_id, target_id, context)
            return
        else:
            # Virhe sallittu – jatketaan samaan kysymykseen uudestaan
            q = QUESTIONS[q_idx]
            keyboard = build_keyboard(q["options"], q_idx, target_id)
            await delete_session_messages(session, context)
            session["msg_ids"] = []
            remaining = MAX_WRONG_ANSWERS - session["wrong"]
            msg = await context.bot.send_message(
                chat_id,
                f"⚠️ Väärä vastaus! Sinulla on {remaining} yritys jäljellä.\n\n"
                f"<b>Kysymys {q_idx + 1}/{len(QUESTIONS)}:</b>\n{q['q']}",
                reply_markup=keyboard,
                parse_mode="HTML",
            )
            session["msg_ids"].append(msg.message_id)
            return

    # ─── Oikea vastaus ───────────────────────────────────────────────────────
    session["q_idx"] += 1
    next_idx = session["q_idx"]

    await delete_session_messages(session, context)
    session["msg_ids"] = []

    if next_idx >= len(QUESTIONS):
        # Kaikki kysymykset oikein – annetaan täydet oikeudet
        session["task"].cancel()
        sessions.pop(target_id, None)

        try:
            await context.bot.restrict_chat_member(
                chat_id, target_id, FULL_PERMISSIONS
            )
        except (BadRequest, Forbidden) as exc:
            logger.warning("Oikeuksien palautus epäonnistui: %s", exc)

        try:
            await context.bot.send_message(
                chat_id,
                f"✅ {query.from_user.mention_html()} läpäisi tarkistuksen – "
                f"tervetuloa Kauniaisten radiokerhoon! 📻🎉\n{WELCOME_SIGN}",
                parse_mode="HTML",
            )
        except (BadRequest, Forbidden):
            pass
        return

    # Seuraava kysymys
    q = QUESTIONS[next_idx]
    keyboard = build_keyboard(q["options"], next_idx, target_id)
    msg = await context.bot.send_message(
        chat_id,
        f"✅ Oikein!\n\n<b>Kysymys {next_idx + 1}/{len(QUESTIONS)}:</b>\n{q['q']}",
        reply_markup=keyboard,
        parse_mode="HTML",
    )
    session["msg_ids"].append(msg.message_id)


async def cmd_unban(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/unban <user_id>  – poistaa porttikiellon (vain admineille)."""
    if update.effective_chat is None or update.message is None:
        return

    member = await update.effective_chat.get_member(update.effective_user.id)
    if member.status not in (
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    ):
        await update.message.reply_text("⛔ Vain adminit voivat käyttää tätä komentoa.")
        return

    if not context.args:
        await update.message.reply_text("Käyttö: /unban <user_id>")
        return

    try:
        user_id = int(context.args[0])
        await context.bot.unban_chat_member(
            update.effective_chat.id, user_id, only_if_banned=True
        )
        await update.message.reply_text(
            f"✅ Porttikielto poistettu käyttäjältä <code>{user_id}</code>.",
            parse_mode="HTML",
        )
    except ValueError:
        await update.message.reply_text("Virhe: anna numeerinen user_id.")
    except (BadRequest, Forbidden) as exc:
        await update.message.reply_text(f"Virhe: {exc}")


async def cmd_sessions(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/sessions – näyttää avoinna olevat verifiointisessiot (vain admineille)."""
    if update.effective_chat is None or update.message is None:
        return

    member = await update.effective_chat.get_member(update.effective_user.id)
    if member.status not in (
        ChatMemberStatus.ADMINISTRATOR,
        ChatMemberStatus.OWNER,
    ):
        return

    if not sessions:
        await update.message.reply_text("Ei avoimia verifiointisessioita.")
        return

    lines = [f"<b>Avoimet sessiot ({len(sessions)}):</b>"]
    for uid, s in sessions.items():
        lines.append(
            f"• user_id <code>{uid}</code> – "
            f"kysymys {s['q_idx'] + 1}/{len(QUESTIONS)}, "
            f"virheitä {s['wrong']}"
        )
    await update.message.reply_text("\n".join(lines), parse_mode="HTML")


# ─── PÄÄOHJELMA ───────────────────────────────────────────────────────────────


def main():
    logging.basicConfig(
        format="%(asctime)s │ %(name)s │ %(levelname)s │ %(message)s",
        level=logging.INFO,
    )

    app = Application.builder().token(BOT_TOKEN).build()

    # chat_member-päivitykset: uudet jäsenet
    app.add_handler(
        ChatMemberHandler(on_member_join, ChatMemberHandler.CHAT_MEMBER)
    )

    # Vastaukset monivalintanappeihin
    app.add_handler(CallbackQueryHandler(on_answer, pattern=r"^ans:"))

    # Adminkomennot
    app.add_handler(CommandHandler("unban", cmd_unban))
    app.add_handler(CommandHandler("sessions", cmd_sessions))

    logger.info("Porttivartijabot käynnistyy…")
    app.run_polling(
        allowed_updates=[
            Update.CHAT_MEMBER,
            Update.CALLBACK_QUERY,
            Update.MESSAGE,
        ]
    )


if __name__ == "__main__":
    main()
