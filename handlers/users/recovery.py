from telegram import Update
from telegram.ext import ContextTypes

from database.telegram_recovery import confirm_telegram_recovery
from database.queries import get_user_language
from message.keys import recovery_confirmed, recovery_invalid
from message.loader import message


async def _confirm_recovery(update: Update, token):
    tg_user = update.effective_user
    confirmed = bool(token) and confirm_telegram_recovery(token, tg_user.id)
    key = recovery_confirmed if confirmed else recovery_invalid
    await update.effective_message.reply_text(
        message(get_user_language(tg_user.id), key, 'recovery'),
    )


async def telegram_recovery_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payload = context.args[0] if context.args else ''
    token = payload.removeprefix('restore_') if payload.startswith('restore_') else ''
    await _confirm_recovery(update, token)


async def telegram_recovery_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    token = context.args[0] if context.args else ''
    await _confirm_recovery(update, token.removeprefix('restore_'))
