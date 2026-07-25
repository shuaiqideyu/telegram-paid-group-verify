"""💰 邀请排行：付费邀请榜 Top20。"""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot import texts
from bot.services.store import store


async def ranking(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    rows = store.ranking(top=20)
    await update.effective_message.reply_text(texts.ranking_text(rows), parse_mode="HTML")
