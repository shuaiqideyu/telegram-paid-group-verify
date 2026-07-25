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

    record = await store.get_or_create_user(
        tg_id=user.id,
        username=user.username,
        first_name=user.first_name,
        referred_by=referrer,
    )

    # 新用户通过邀请链接进来 → 通知推荐人
    if referrer and record.get("is_new"):
        name = f"@{user.username}" if user.username else (user.first_name or "新用户")
        try:
            await context.bot.send_message(
                chat_id=referrer,
                text=(
                    "👋 <b>新好友加入</b>\n\n"
                    f"您邀请的好友 <b>{name}</b> 已启动机器人"
                ),
                parse_mode="HTML",
            )
        except Exception as exc:  # noqa: BLE001
            log.info("邀请通知发送失败 to=%s: %s", referrer, exc)

    await update.effective_message.reply_text(
        texts.welcome(_display_name(update), settings.channel),
        parse_mode="HTML",
        reply_markup=keyboards.main_menu(),
    )
