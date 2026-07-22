"""
MOBFIX AUTH TOOL SERVER STATUS BOT

Run standalone with:  python -m bot.bot
Reads the SAME database the Admin Panel writes to, so any status
change made in the panel is reflected on the very next /status call
in any group - no restart required.
"""
import logging
import os
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters,
)

from database.db import init_db, get_session, get_setting, log_event
from database.models import Group, Setting
from backend.formatting import (
    build_status_message, build_help_message, build_about_message,
    build_download_message, build_website_message, build_reseller_message,
    build_contact_message,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("mobfix-bot")

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_IDS = {int(x) for x in os.getenv("OWNER_TELEGRAM_IDS", "").split(",") if x.strip().isdigit()}


def _command_enabled(session, name: str) -> bool:
    val = get_setting(session, f"cmd_{name}_enabled", "true")
    return str(val).lower() == "true"


async def _save_group(update: Update):
    """Auto-save any group the bot is used in."""
    chat = update.effective_chat
    if chat.type not in ("group", "supergroup"):
        return
    with get_session() as session:
        existing = session.query(Group).filter_by(chat_id=chat.id).first()
        member_count = 0
        try:
            member_count = await update.get_bot().get_chat_member_count(chat.id)
        except Exception:
            pass
        if existing:
            existing.title = chat.title
            existing.member_count = member_count
            existing.is_active = True
        else:
            session.add(Group(chat_id=chat.id, title=chat.title, member_count=member_count))
            log_event(session, "group", f"New group added: {chat.title} ({chat.id})")


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handles /start - the first command Telegram sends when a user opens the bot,
    and also fires when the bot is freshly added to a group in some clients."""
    await _save_group(update)
    welcome = (
        "📱 MOBFIX AUTH TOOL SERVER STATUS BOT 📱\n\n"
        "I report live server status for MOBFIX AUTH TOOL.\n\n"
        "Type /status anytime to check current server availability, "
        "or /help to see all available commands."
    )
    await update.message.reply_text(welcome)


async def status_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "status"):
            return
        text = build_status_message(session)
    await update.message.reply_text(text)


async def text_status_trigger(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Catches plain 'status' (no slash) as required by the spec."""
    if update.message and update.message.text and update.message.text.strip().lower() == "status":
        await status_handler(update, context)


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "help"):
            return
    await update.message.reply_text(build_help_message())


async def about_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "about"):
            return
    await update.message.reply_text(build_about_message())


async def contact_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "contact"):
            return
        text = build_contact_message(session)
    await update.message.reply_text(text)


async def download_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "download"):
            return
        text = build_download_message(session)
    await update.message.reply_text(text)


async def news_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    from database.models import Announcement
    with get_session() as session:
        if not _command_enabled(session, "news"):
            return
        latest = session.query(Announcement).order_by(Announcement.sent_at.desc()).first()
        if not latest:
            await update.message.reply_text("No announcements yet.")
            return
        text = f"📢 {latest.title}\n\n{latest.message}"
    await update.message.reply_text(text)


async def website_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "website"):
            return
        text = build_website_message(session)
    await update.message.reply_text(text)


async def reseller_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _save_group(update)
    with get_session() as session:
        if not _command_enabled(session, "reseller"):
            return
        text = build_reseller_message(session)
    await update.message.reply_text(text)


def _is_owner(update: Update) -> bool:
    return update.effective_user and update.effective_user.id in OWNER_IDS


async def panel_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return
    panel_url = os.getenv("PANEL_URL", "http://localhost:8000")
    await update.message.reply_text(f"🔧 Admin Panel: {panel_url}")


async def broadcast_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_owner(update):
        return
    text = " ".join(context.args) if context.args else None
    if not text:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    with get_session() as session:
        groups = session.query(Group).filter_by(is_active=True).all()
        sent = 0
        for g in groups:
            try:
                await context.bot.send_message(chat_id=g.chat_id, text=text)
                sent += 1
            except Exception as e:
                logger.warning(f"Broadcast failed for {g.chat_id}: {e}")
        log_event(session, "broadcast", f"Broadcast sent to {sent} groups by owner")
    await update.message.reply_text(f"✅ Broadcast sent to {sent} groups.")


def build_application():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is not set")

    init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_handler))
    app.add_handler(CommandHandler("status", status_handler))
    app.add_handler(CommandHandler("help", help_handler))
    app.add_handler(CommandHandler("about", about_handler))
    app.add_handler(CommandHandler("contact", contact_handler))
    app.add_handler(CommandHandler("download", download_handler))
    app.add_handler(CommandHandler("news", news_handler))
    app.add_handler(CommandHandler("website", website_handler))
    app.add_handler(CommandHandler("reseller", reseller_handler))

    # Owner-only
    app.add_handler(CommandHandler("panel", panel_handler))
    app.add_handler(CommandHandler("broadcast", broadcast_handler))

    # Plain "status" text trigger (no slash), per spec
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_status_trigger))

    return app


def main():
    app = build_application()
    logger.info("MOBFIX AUTH TOOL bot starting (polling mode)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
