"""管理/调试命令：/stats、/id、/paytest。

/paytest 用于在没有真实 okpay 的情况下演示「支付成功 → 发进群链接 → 返利」全流程。
"""
from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

from bot.services.settlement import settle_and_deliver
from bot.services.store import store
from config import settings


async def chat_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    await update.effective_message.reply_text(
        f"chat_id: `{chat.id}`\ntype: {chat.type}", parse_mode="Markdown"
    )


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not settings.is_admin(update.effective_user.id):
        return
    users = store.ranking(top=10_000)
    total_users = len(users)
    total_paid = sum(u["paid_count"] for u in users)
    total_rebate = sum(u["total_rebate"] for u in users)
    await update.effective_message.reply_text(
        "📊 <b>统计</b>\n\n"
        f"用户数：{total_users}\n"
        f"累计付费次数：{total_paid}\n"
        f"累计返利发放：{total_rebate:.2f}U",
        parse_mode="HTML",
    )


async def paytest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """模拟一笔支付到账。仅管理员可用。

    用法：/paytest            -> 结算自己最近一笔 pending 订单
          /paytest <order_no> -> 结算指定订单
    """
    if not settings.is_admin(update.effective_user.id):
        return

    order_no = context.args[0] if context.args else None
    if order_no is None:
        mine = [
            o
            for o in store.pending_orders()
            if o["user_id"] == update.effective_user.id
        ]
        mine.sort(key=lambda o: o["created_at"], reverse=True)
        if not mine:
            await update.effective_message.reply_text("没有可结算的 pending 订单。")
            return
        order_no = mine[0]["order_no"]

    ok = await settle_and_deliver(context.bot, order_no)
    await update.effective_message.reply_text(
        f"模拟支付 {order_no}：{'成功' if ok else '失败（见日志）'}"
    )
