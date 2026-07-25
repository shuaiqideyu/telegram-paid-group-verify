"""🙋‍♂️ 付费进群：生成订单 + okpay 跳转按钮 + 取消。

防重复：同一用户有 pending 订单时返回旧订单。
下单时即通知管理员，超时后删除管理员通知消息。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from telegram import Update
from telegram.ext import ContextTypes

from bot import keyboards, texts
from bot.services import pricing
from bot.services.payment import PaymentError, get_provider
from bot.services.store import new_order_no, store
from bot.services.settlement import notify_admin_new_order
from config import settings

log = logging.getLogger(__name__)


async def join(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    await store.get_or_create_user(user.id, user.username, user.first_name)

    # 防重复：有未过期的 pending 订单直接返回
    existing = store.get_user_pending_order(user.id)
    if existing:
        await update.effective_message.reply_text(
            texts.order_text(
                existing["order_no"],
                existing["amount"],
                existing["currency"],
                _remaining_seconds(existing),
            ),
            parse_mode="HTML",
            reply_markup=keyboards.order_keyboard(existing["pay_url"], existing["order_no"]),
        )
        return

    amount = pricing.current_price()
    order_no = new_order_no()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=settings.order_ttl_seconds)

    provider = get_provider()
    try:
        pay_url = await provider.create_payment(
            order_no=order_no,
            amount=amount,
            currency=settings.currency,
            user_id=user.id,
        )
    except PaymentError as exc:
        log.warning("创建支付失败 user=%s order_no=%s: %s", user.id, order_no, exc)
        await update.effective_message.reply_text(texts.ORDER_CREATE_FAILED_TEXT)
        return

    await store.create_order(
        {
            "order_no": order_no,
            "user_id": user.id,
            "amount": amount,
            "currency": settings.currency,
            "status": "pending",
            "provider": provider.name,
            "pay_url": pay_url,
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
            "paid_at": None,
        }
    )

    await update.effective_message.reply_text(
        texts.order_text(
            order_no, amount, settings.currency, settings.order_ttl_seconds
        ),
        parse_mode="HTML",
        reply_markup=keyboards.order_keyboard(pay_url, order_no),
    )

    # 下单即通知管理员
    await notify_admin_new_order(context.bot, order_no)


def _remaining_seconds(order: dict) -> int:
    """计算订单剩余有效秒数。"""
    try:
        expires = datetime.fromisoformat(order["expires_at"])
        now = datetime.now(timezone.utc)
        remaining = int((expires - now).total_seconds())
        return max(remaining, 0)
    except (KeyError, ValueError):
        return 0


async def cancel_order(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    order_no = query.data.split(":", 2)[2]
    order = store.get_order(order_no)
    if order and order["status"] == "pending":
        await store.set_order_status(order_no, "cancelled")
        # 删除管理员侧的通知消息
        from bot.services.settlement import delete_admin_notify_msg
        await delete_admin_notify_msg(context.bot, order_no)
    await query.edit_message_text(texts.ORDER_CANCELLED_TEXT)
