"""💬 人工客服：提示 + 联系客服按钮 + 取消。"""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot import keyboards, texts
from config import settings


async def support(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    support_url = settings.support_url
    if not support_url and settings.channel:
        support_url = f"https://t.me/{settings.channel.lstrip('@')}"
    if not support_url:
        await update.effective_message.reply_text(
            "暂未配置客服联系方式，请稍后再试。"
        )
        return
    await update.effective_message.reply_text(
        texts.SUPPORT_TEXT, parse_mode="HTML", reply_markup=keyboards.support_keyboard(support_url)
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    await query.delete_message()
