"""订单结算与管理员通知。

流程：
1. 用户下单 → notify_admin_new_order（管理员收到待支付通知）
2. 支付到账 → settle_and_notify（编辑管理员消息为待确认 + 按钮）
3. 管理员确认 → admin_confirm_order（发进群链接给用户）
4. 订单超时 → delete_admin_notify_msg（删除管理员通知，防沉积）

管理员消息就地编辑/删除，不堆积。
"""
from __future__ import annotations

import logging
import time

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, NetworkError, TimedOut

from bot import texts
from bot.services import invite, pricing
from bot.services.store import store
from config import settings

log = logging.getLogger(__name__)

# order_no -> {admin_id: message_id} 映射，用于编辑/删除
_admin_msg_cache: dict[str, dict[int, int]] = {}


def _trim_cache() -> None:
    if len(_admin_msg_cache) > 500:
        keys = list(_admin_msg_cache.keys())[:200]
        for k in keys:
            _admin_msg_cache.pop(k, None)


# ─── 阶段 1：下单时通知管理员 ────────────────────────────

async def notify_admin_new_order(bot: Bot, order_no: str) -> None:
    """用户点击付费进群、创建订单后，立即通知管理员。"""
    if not settings.admin_ids:
        return

    order = store.get_order(order_no)
    if order is None:
        return

    user_id = order["user_id"]
    amount = order.get("amount", 0)
    currency = settings.currency

    user = store.get_user(user_id)
    username = ""
    if user:
        username = user.get("username") or user.get("first_name") or ""
    user_line = f"@{username}" if username else f"ID: <code>{user_id}</code>"

    paid_count = store.total_paid_count()
    tier = pricing.current_tier()
    ttl = settings.order_ttl_seconds

    notify_text = (
        "<b>🆕 新订单（待支付）</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 用户：{user_line}\n"
        f"💰 金额：<b>{amount:.2f} {currency}</b>\n"
        f"📊 第 <b>{paid_count + 1}</b> 位（档位 {tier.price:.0f}U）\n"
        f"⏱ 有效期：{ttl // 60} 分钟\n"
        f"🔖 订单：<code>{order_no}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "⏳ 等待用户支付..."
    )

    msg_map: dict[int, int] = {}
    for admin_id in settings.admin_ids:
        try:
            msg = await bot.send_message(
                chat_id=admin_id, text=notify_text, parse_mode="HTML",
            )
            msg_map[admin_id] = msg.message_id
        except Exception as exc:  # noqa: BLE001
            log.info("下单通知发送失败 to_admin=%s: %s", admin_id, exc)

    if msg_map:
        _admin_msg_cache[order_no] = msg_map
        _trim_cache()


# ─── 阶段 2：支付到账 → 编辑为确认按钮 ──────────────────

async def settle_and_notify(bot: Bot, order_no: str) -> bool:
    """支付到账后：标记已付费 + 编辑管理员消息为待确认。

    注意：返利在管理员确认入群后才发放，不在此处。
    """
    order = store.get_order(order_no)
    if order is None:
        log.warning("结算：订单不存在 %s", order_no)
        return False

    result = await store.mark_order_paid(order_no)
    if result.get("already"):
        log.info("订单 %s 已标记过付费，跳过", order_no)
        return True

    # 编辑管理员通知为"已付款待确认" + 确认/拒绝按钮
    await _update_admin_msg_paid(bot, order)
    return True


async def _update_admin_msg_paid(bot: Bot, order: dict) -> None:
    """支付成功后编辑管理员消息，加上确认/拒绝按钮。"""
    order_no = order["order_no"]
    user_id = order["user_id"]
    amount = order.get("amount", 0)
    currency = settings.currency

    user = store.get_user(user_id)
    username = ""
    if user:
        username = user.get("username") or user.get("first_name") or ""
    user_line = f"@{username}" if username else f"ID: <code>{user_id}</code>"

    paid_count = store.total_paid_count()
    tier = pricing.current_tier()

    new_text = (
        "<b>📬 订单已付款 · 待确认</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 用户：{user_line}\n"
        f"💰 金额：<b>{amount:.2f} {currency}</b>\n"
        f"📊 第 <b>{paid_count}</b> 位付费（档位 {tier.price:.0f}U）\n"
        f"🔖 订单：<code>{order_no}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━"
    )

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ 确认入群", callback_data=f"order:confirm:{order_no}"),
            InlineKeyboardButton("❌ 拒绝", callback_data=f"order:reject:{order_no}"),
        ],
    ])

    msg_map = _admin_msg_cache.get(order_no)
    if msg_map:
        for admin_id, msg_id in msg_map.items():
            try:
                await bot.edit_message_text(
                    chat_id=admin_id, message_id=msg_id,
                    text=new_text, parse_mode="HTML", reply_markup=keyboard,
                )
            except (BadRequest, TimedOut, NetworkError) as exc:
                log.info("编辑管理员通知失败 admin=%s: %s", admin_id, exc)
    else:
        # 缓存丢失（重启等），发新消息
        for admin_id in settings.admin_ids:
            try:
                msg = await bot.send_message(
                    chat_id=admin_id, text=new_text,
                    parse_mode="HTML", reply_markup=keyboard,
                )
                if order_no not in _admin_msg_cache:
                    _admin_msg_cache[order_no] = {}
                _admin_msg_cache[order_no][admin_id] = msg.message_id
            except Exception as exc:  # noqa: BLE001
                log.info("通知发送失败 to_admin=%s: %s", admin_id, exc)


# ─── 阶段 3：管理员确认/拒绝 ────────────────────────────

async def admin_confirm_order(bot: Bot, order_no: str) -> str:
    """管理员确认入群：发进群链接 + 记返利 + 通知推荐人。"""
    order = store.get_order(order_no)
    if order is None:
        return "⚠️ 订单不存在"
    if order.get("delivered"):
        return "⚠️ 该订单已处理过"
    if order["status"] not in ("paid", "delivered"):
        return "⚠️ 订单尚未付款"

    user_id = order["user_id"]

    # 生成一次性进群链接
    link = await invite.create_one_time_invite(bot, user_id)
    if link is None:
        try:
            await bot.send_message(
                chat_id=user_id,
                text="✅ 支付已确认，但进群链接生成失败，请联系客服处理。",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("失败通知发送不出去 to=%s: %s", user_id, exc)
        return "⚠️ 链接生成失败，已通知用户联系客服"

    # 发送进群链接
    try:
        await bot.send_message(
            chat_id=user_id, text=texts.PAID_SUCCESS_TEXT.format(link=link),
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("进群链接推送失败 to=%s: %s", user_id, exc)
        return "⚠️ 链接已生成但推送失败"

    # 确认后才记返利
    rebate_amount = pricing.current_rebate()
    result = await store.settle_paid_order(order_no, rebate_amount)

    # 通知推荐人返利到账
    referrer = result.get("referrer")
    if referrer:
        try:
            await bot.send_message(
                chat_id=referrer["id"],
                text=(
                    f"🎉 您邀请的好友已确认入群，返利 +{result['rebate_credited']:.2f}U！\n"
                    f"当前可提现：{referrer['balance']:.2f}U"
                ),
            )
        except Exception as exc:  # noqa: BLE001
            log.info("返利通知发送失败 to=%s: %s", referrer["id"], exc)

    await store.mark_delivered(order_no)
    return "✅ 已确认 · 进群链接已发送"


async def admin_reject_order(bot: Bot, order_no: str) -> str:
    """管理员拒绝订单。"""
    order = store.get_order(order_no)
    if order is None:
        return "⚠️ 订单不存在"
    if order.get("delivered"):
        return "⚠️ 该订单已处理过"

    user_id = order["user_id"]
    await store.set_order_status(order_no, "rejected")

    try:
        await bot.send_message(
            chat_id=user_id,
            text="❌ 您的订单未通过审核。如有疑问请联系客服。",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("拒绝通知发送失败 to=%s: %s", user_id, exc)

    return "❌ 已拒绝"


# ─── 超时/取消：删除管理员通知 ────────────────────────────

async def delete_admin_notify_msg(bot: Bot, order_no: str) -> None:
    """删除管理员侧的订单通知消息（超时或取消时调用）。"""
    msg_map = _admin_msg_cache.pop(order_no, None)
    if not msg_map:
        return
    for admin_id, msg_id in msg_map.items():
        try:
            await bot.delete_message(chat_id=admin_id, message_id=msg_id)
        except (BadRequest, TimedOut, NetworkError):
            pass


# ─── 管理员回调入口 ───────────────────────────────────

async def handle_order_callback(update, context) -> None:
    """处理管理员对订单通知的确认/拒绝操作。"""
    query = update.callback_query
    if not settings.is_admin(query.from_user.id):
        await query.answer("⛔ 无权限", show_alert=True)
        return

    parts = query.data.split(":")
    action = parts[1]
    order_no = parts[2]
    bot = context.bot

    if action == "confirm":
        await query.answer("处理中...")
        result_text = await admin_confirm_order(bot, order_no)
    elif action == "reject":
        await query.answer("处理中...")
        result_text = await admin_reject_order(bot, order_no)
    else:
        await query.answer()
        return

    # 就地编辑原通知消息，追加结果状态
    try:
        original_text = query.message.text_html or query.message.text or ""
        await query.edit_message_text(
            original_text + f"\n\n<b>{result_text}</b>",
            parse_mode="HTML",
        )
    except BadRequest:
        pass
