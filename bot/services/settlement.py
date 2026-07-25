"""订单结算与管理员通知。

流程：
1. 用户下单 → notify_admin_new_order（管理员收到待支付通知，含手动确认按钮）
2. 支付到账 → settle_and_deliver（自动发进群链接 + 编辑管理员消息）
3. 有推荐人 → 通知管理员确认返利 → 管理员确认后记返利 + 自动转 OkPay + 通知推荐人
4. 订单超时 → delete_admin_notify_msg（删除管理员通知，防沉积）
5. 手动确认 → admin_confirm_order（免付款直接发链接，管理员按钮触发）
"""
from __future__ import annotations

import logging
import time

from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest, NetworkError, TimedOut

from bot import texts
from bot.services import invite, pricing
from bot.services.payment import get_provider
from bot.services.store import store
from config import settings

log = logging.getLogger(__name__)

# order_no -> {admin_id: message_id}
_admin_msg_cache: dict[str, dict[int, int]] = {}
# rebate: order_no -> {admin_id: message_id}
_rebate_msg_cache: dict[str, dict[int, int]] = {}


def _trim_cache() -> None:
    if len(_admin_msg_cache) > 500:
        keys = list(_admin_msg_cache.keys())[:200]
        for k in keys:
            _admin_msg_cache.pop(k, None)
    if len(_rebate_msg_cache) > 500:
        keys = list(_rebate_msg_cache.keys())[:200]
        for k in keys:
            _rebate_msg_cache.pop(k, None)


def _user_display(user_id: int) -> str:
    user = store.get_user(user_id)
    if user:
        if user.get("username"):
            return f"@{user['username']}"
        if user.get("first_name"):
            return user["first_name"]
    return f"ID: <code>{user_id}</code>"


# ─── 下单时通知管理员 ─────────────────────────────────

async def notify_admin_new_order(bot: Bot, order_no: str) -> None:
    """用户点击付费进群后，立即通知管理员（含手动确认按钮，给免付款用户用）。"""
    if not settings.admin_ids:
        return

    order = store.get_order(order_no)
    if order is None:
        return

    user_id = order["user_id"]
    amount = order.get("amount", 0)
    currency = settings.currency
    paid_count = store.total_paid_count()
    tier = pricing.current_tier()
    ttl = settings.order_ttl_seconds

    notify_text = (
        "📋 <b>新订单 · 待支付</b>\n\n"
        f"用户：{_user_display(user_id)}\n"
        f"金额：{amount:.2f} {currency}\n"
        f"第 {paid_count + 1} 位 · 档位 {tier.price:.0f}U\n"
        f"{ttl // 60}分钟有效\n\n"
        f"<code>{order_no}</code>\n\n"
        "<i>付款后自动发链接</i>"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("手动确认（免付款）", callback_data=f"order:confirm:{order_no}")],
    ])

    msg_map: dict[int, int] = {}
    for admin_id in settings.admin_ids:
        try:
            msg = await bot.send_message(
                chat_id=admin_id, text=notify_text,
                parse_mode="HTML", reply_markup=keyboard,
            )
            msg_map[admin_id] = msg.message_id
        except Exception as exc:  # noqa: BLE001
            log.info("下单通知发送失败 to_admin=%s: %s", admin_id, exc)

    if msg_map:
        _admin_msg_cache[order_no] = msg_map
        _trim_cache()


# ─── 支付到账：自动发链接 ─────────────────────────────

async def settle_and_deliver(bot: Bot, order_no: str) -> bool:
    """支付到账后自动结算：标记付费 + 发进群链接 + 记返利 + 更新管理员通知。"""
    order = store.get_order(order_no)
    if order is None:
        log.warning("结算：订单不存在 %s", order_no)
        return False

    # 标记付款
    result = await store.mark_order_paid(order_no)
    if result.get("already"):
        log.info("订单 %s 已处理过，跳过", order_no)
        return True

    user_id = order["user_id"]

    # 生成一次性进群链接
    link = await invite.create_one_time_invite(bot, user_id)
    if link is None:
        try:
            await bot.send_message(
                chat_id=user_id,
                text="支付成功，但进群链接生成失败，请联系客服处理",
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("失败通知发送不出去 to=%s: %s", user_id, exc)
        await _update_admin_msg_done(bot, order, "⚠️ 链接生成失败")
        return False

    # 发送进群链接给用户
    try:
        await bot.send_message(
            chat_id=user_id, text=texts.PAID_SUCCESS_TEXT.format(link=link),
            parse_mode="HTML",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("进群链接推送失败 to=%s: %s", user_id, exc)

    await store.mark_delivered(order_no)

    # 检查是否有推荐人，有则通知推荐人 + 管理员确认返利
    user = store.get_user(user_id)
    if user and user.get("referred_by"):
        rebate_amount = pricing.current_rebate()
        referrer_id = user["referred_by"]
        payer_name = f"@{user.get('username')}" if user.get("username") else (user.get("first_name") or "好友")
        try:
            await bot.send_message(
                chat_id=referrer_id,
                text=(
                    f"🤝 <b>好友付费通知</b>\n\n"
                    f"您邀请的好友 <b>{payer_name}</b> 已付费入群\n"
                    f"返利 <b>{rebate_amount:.2f}U</b> 待管理员确认后自动到账"
                ),
                parse_mode="HTML",
            )
        except Exception as exc:  # noqa: BLE001
            log.info("付费通知推荐人失败 to=%s: %s", referrer_id, exc)
        await _notify_admin_rebate(bot, order, user, rebate_amount)

    # 编辑管理员消息为已完成
    await _update_admin_msg_done(bot, order, "✅ 已付款 · 链接已发送")
    return True


# ─── 返利通知与确认 ───────────────────────────────────

async def _notify_admin_rebate(bot: Bot, order: dict, payer: dict, rebate_amount: float) -> None:
    """通知管理员有返利待确认。"""
    if not settings.admin_ids:
        return

    referrer_id = payer["referred_by"]
    referrer = store.get_user(referrer_id)
    if not referrer:
        return

    ref_display = f"@{referrer['username']}" if referrer.get("username") else (referrer.get("first_name") or f"ID: {referrer_id}")
    payer_display = f"@{payer['username']}" if payer.get("username") else (payer.get("first_name") or f"ID: {payer['id']}")
    order_no = order["order_no"]

    text = (
        "🎁 <b>返利待确认</b>\n\n"
        f"推荐人：{ref_display}\n"
        f"付费好友：{payer_display}\n"
        f"返利金额：<b>{rebate_amount:.2f}U</b>\n\n"
        "<i>确认后自动转账 OkPay</i>"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            "确认发放",
            callback_data=f"rebate:confirm:{order_no}:{rebate_amount:.2f}",
        )],
    ])

    msg_map: dict[int, int] = {}
    for admin_id in settings.admin_ids:
        try:
            msg = await bot.send_message(
                chat_id=admin_id, text=text,
                parse_mode="HTML", reply_markup=keyboard,
            )
            msg_map[admin_id] = msg.message_id
        except Exception as exc:  # noqa: BLE001
            log.info("返利通知发送失败 to_admin=%s: %s", admin_id, exc)

    if msg_map:
        _rebate_msg_cache[order_no] = msg_map
        _trim_cache()


async def admin_confirm_rebate(bot: Bot, order_no: str, rebate_amount: float) -> str:
    """管理员确认返利：OkPay 转账 + 记返利 + 通知推荐人。"""
    order = store.get_order(order_no)
    if order is None:
        return "订单不存在"

    result = await store.settle_paid_order(order_no, rebate_amount)
    if result.get("already"):
        return "该笔返利已处理过"

    referrer = result.get("referrer")
    if not referrer:
        return "✅ 已确认（无推荐人）"

    # 调用 OkPay 转账
    provider = get_provider()
    transfer_ok = False
    transfer_msg = ""
    try:
        transfer_ok, transfer_msg = await provider.client.transfer(
            unique_id=f"rebate_{order_no}",
            amount=rebate_amount,
            coin=settings.currency,
            to_user_id=str(referrer["id"]),
            name="推广返利",
        )
    except Exception as exc:  # noqa: BLE001
        transfer_msg = str(exc)
        log.warning("OkPay 转账异常 to=%s: %s", referrer["id"], exc)

    if transfer_ok:
        try:
            await bot.send_message(
                chat_id=referrer["id"],
                text=(
                    "💰 <b>返利到账</b>\n\n"
                    f"金额：<b>+{rebate_amount:.2f}U</b>\n"
                    "已转账到您的 OkPay，请查收"
                ),
                parse_mode="HTML",
            )
        except Exception as exc:  # noqa: BLE001
            log.info("返利到账通知失败 to=%s: %s", referrer["id"], exc)
        return f"✅ 已转账 {rebate_amount:.2f}U → {referrer['id']}"
    else:
        log.warning("OkPay 转账失败 to=%s: %s", referrer["id"], transfer_msg)
        return f"⚠️ 转账失败：{transfer_msg or '未知错误'}（返利已记录，请手动处理）"


# ─── 手动确认（免付款发链接）──────────────────────────

async def admin_confirm_order(bot: Bot, order_no: str) -> str:
    """管理员手动确认：免付款直接发进群链接。"""
    order = store.get_order(order_no)
    if order is None:
        return "⚠️ 订单不存在"
    if order.get("delivered"):
        return "⚠️ 已处理过"

    user_id = order["user_id"]
    link = await invite.create_one_time_invite(bot, user_id)
    if link is None:
        return "⚠️ 链接生成失败（检查机器人是否为群管理员）"

    try:
        await bot.send_message(
            chat_id=user_id, text=texts.PAID_SUCCESS_TEXT.format(link=link),
            parse_mode="HTML",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("链接推送失败 to=%s: %s", user_id, exc)
        return "⚠️ 链接生成成功但推送失败"

    await store.mark_delivered(order_no)
    await store.set_order_status(order_no, "delivered")
    return "✅ 已手动确认 · 链接已发送（免付款）"


# ─── 编辑管理员通知为完成状态 ─────────────────────────

async def _update_admin_msg_done(bot: Bot, order: dict, status_text: str) -> None:
    """编辑管理员通知消息，显示完成状态。"""
    order_no = order["order_no"]
    user_id = order["user_id"]
    amount = order.get("amount", 0)
    currency = settings.currency

    new_text = (
        f"{status_text}\n\n"
        f"用户：{_user_display(user_id)}\n"
        f"金额：{amount:.2f} {currency}\n"
        f"<code>{order_no}</code>"
    )

    msg_map = _admin_msg_cache.pop(order_no, None)
    if msg_map:
        for admin_id, msg_id in msg_map.items():
            try:
                await bot.edit_message_text(
                    chat_id=admin_id, message_id=msg_id,
                    text=new_text, parse_mode="HTML",
                )
            except (BadRequest, TimedOut, NetworkError):
                pass
    else:
        # 缓存丢失，发新消息
        for admin_id in settings.admin_ids:
            try:
                await bot.send_message(
                    chat_id=admin_id, text=new_text, parse_mode="HTML",
                )
            except Exception:  # noqa: BLE001
                pass


async def _sync_rebate_msg_to_all(bot: Bot, order_no: str, result_text: str) -> None:
    """确认返利后，编辑所有管理员的该条返利消息（去按钮、标记结果）。"""
    msg_map = _rebate_msg_cache.pop(order_no, None)
    if not msg_map:
        return
    for admin_id, msg_id in msg_map.items():
        try:
            await bot.edit_message_text(
                chat_id=admin_id,
                message_id=msg_id,
                text=f"🎁 <b>返利已处理</b>\n\n<b>{result_text}</b>",
                parse_mode="HTML",
            )
        except (BadRequest, TimedOut, NetworkError):
            pass


# ─── 超时/取消：删除管理员通知 ────────────────────────

async def delete_admin_notify_msg(bot: Bot, order_no: str) -> None:
    """删除管理员侧的订单通知（超时或取消时调用）。"""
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
    """管理员回调：手动确认入群 / 确认返利。"""
    query = update.callback_query
    if not settings.is_admin(query.from_user.id):
        await query.answer("⛔ 无权限", show_alert=True)
        return

    parts = query.data.split(":")
    prefix = parts[0]
    action = parts[1]

    if prefix == "order" and action == "confirm":
        order_no = parts[2]
        await query.answer("处理中...")
        result_text = await admin_confirm_order(context.bot, order_no)
    elif prefix == "rebate" and action == "confirm":
        order_no = parts[2]
        rebate_amount = float(parts[3])
        await query.answer("处理中...")
        result_text = await admin_confirm_rebate(context.bot, order_no, rebate_amount)
        # 同步更新所有管理员的返利消息（去掉按钮、标记结果）
        await _sync_rebate_msg_to_all(context.bot, order_no, result_text)
        return
    else:
        await query.answer()
        return

    try:
        original_text = query.message.text_html or query.message.text or ""
        await query.edit_message_text(
            original_text + f"\n\n<b>{result_text}</b>",
            parse_mode="HTML",
        )
    except BadRequest:
        pass
