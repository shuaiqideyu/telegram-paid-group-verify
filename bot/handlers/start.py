"""/start：欢迎语 + 主菜单，并处理 ?start=p_xxx 邀请深链绑定。"""
from __future__ import annotations

import logging

from telegram import Update
from telegram.ext import ContextTypes

from bot import keyboards, texts
from bot.services.store import store
from config import settings

log = logging.getLogger(__name__)


def _display_name(update: Update) -> str:
    user = update.effective_user
    name = user.full_name or "朋友"
    if user.username:
        name = f"{name} @{user.username}"
    return name


def _parse_referrer(args: list[str]) -> int | None:
    if not args:
        return None
    payload = args[0]
    if payload.startswith("p_"):
        code = payload[2:]
        return store.user_id_by_code(code)
    return None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    referrer = _parse_referrer(context.args or [])

    await store.get_or_create_user(
        tg_id=user.id,
        username=user.username,
        first_name=user.first_name,
        referred_by=referrer,
    )

    await update.effective_message.reply_text(
        texts.welcome(_display_name(update), settings.channel),
        reply_markup=keyboards.main_menu(),
    )
