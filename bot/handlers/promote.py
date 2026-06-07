"""🤝 推广赚钱：返利说明 + 邀请链接 + 邀请/返利记录。"""
from __future__ import annotations

from urllib.parse import quote

from telegram import Update
from telegram.ext import ContextTypes

from bot import keyboards, texts
from bot.services import pricing
from bot.services.store import store
from config import settings


def _bot_username(context: ContextTypes.DEFAULT_TYPE) -> str:
    return settings.bot_username or context.bot.username or "bot"


async def promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    record = await store.get_or_create_user(user.id, user.username, user.first_name)
    bot_username = _bot_username(context)

    text = texts.promote_text(
        bot_username=bot_username,
        referral_code=record["referral_code"],
        invite_count=record["invite_count"],
        balance=record["balance"],
        total_rebate=record["total_rebate"],
        rebate_per_paid=pricing.current_rebate(),
        withdraw_min=settings.withdraw_min,
    )
    link = f"https://t.me/{bot_username}/?start=p_{record['referral_code']}"
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote('一起来玩！')}"

    await update.effective_message.reply_text(
        text, reply_markup=keyboards.promote_keyboard(share_url)
    )


async def show_invites(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    invites = store.invites_of(query.from_user.id)
    text = texts.invite_records_text(invites) if invites else texts.INVITE_RECORDS_EMPTY
    await query.message.reply_text(text)


async def show_rebates(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    rebates = store.rebates_of(query.from_user.id)
    user = store.get_user(query.from_user.id) or {}
    text = (
        texts.rebate_records_text(rebates, user.get("total_rebate", 0.0))
        if rebates
        else texts.REBATE_RECORDS_EMPTY
    )
    await query.message.reply_text(text)
