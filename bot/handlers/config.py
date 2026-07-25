"""管理员 /config：在线配置面板。

设计风格：单消息面板 + edit-in-place 切换视图，避免消息堆积。
"""
from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from bot.services import pricing
from bot.services.store import store
from config import settings

_STATE_KEY = "_config_state"
_STATE_EDIT_TIERS = "edit_tiers"
_STATE_EDIT_REBATE = "edit_rebate"


def _admin_check(user_id: int) -> bool:
    return settings.is_admin(user_id)


# ─── 格式化 ───────────────────────────────────────────

def _format_tiers_display(tiers) -> str:
    lines = []
    prev = 0
    for t in tiers:
        start = prev + 1
        end_label = f"{t.max_paid}" if t.max_paid < 999_999 else "∞"
        lines.append(f"  {start}-{end_label}人  →  {t.price:.0f}U")
        prev = t.max_paid
    return "\n".join(lines)


def _overview_text() -> str:
    tiers = pricing._get_tiers()
    paid_count = store.total_paid_count()
    cur = pricing.current_tier()
    tier_display = _format_tiers_display(tiers)
    rate = pricing._get_rebate_rate()
    rebate_amount = pricing.current_rebate()

    return (
        "⚙️ <b>配置面板</b>\n\n"
        f"📊 已付费 <b>{paid_count}</b> 人\n"
        f"💰 当前档位 <b>{cur.price:.0f}U</b>\n"
        f"🎁 返利 <b>{rate*100:.0f}%</b>（当前 {rebate_amount:.1f}U）\n\n"
        f"📐 阶梯方案\n"
        f"{tier_display}"
    )


def _main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📐 修改阶梯", callback_data="cfg:edit_tiers"),
            InlineKeyboardButton("🎁 修改返利", callback_data="cfg:edit_rebate"),
        ],
        [
            InlineKeyboardButton("🔄 重置计数", callback_data="cfg:reset_confirm"),
            InlineKeyboardButton("📊 刷新", callback_data="cfg:refresh"),
        ],
    ])


def _reset_confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚠️ 确认重置", callback_data="cfg:reset_do"),
            InlineKeyboardButton("↩ 取消", callback_data="cfg:refresh"),
        ],
    ])


# ─── 命令 ─────────────────────────────────────────────

async def config_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _admin_check(update.effective_user.id):
        return
    await update.effective_message.reply_text(
        _overview_text(),
        parse_mode="HTML",
        reply_markup=_main_keyboard(),
    )


# ─── 回调 ─────────────────────────────────────────────

async def config_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not _admin_check(query.from_user.id):
        await query.answer("⛔ 无权限", show_alert=True)
        return

    action = query.data.split(":", 1)[1]

    if action == "refresh":
        try:
            await query.edit_message_text(
                _overview_text(), parse_mode="HTML", reply_markup=_main_keyboard()
            )
        except BadRequest:
            pass
        await query.answer("已刷新")

    elif action == "edit_tiers":
        await query.answer()
        context.user_data[_STATE_KEY] = _STATE_EDIT_TIERS
        tiers = pricing._get_tiers()
        current_lines = []
        prev = 0
        for t in tiers:
            start = prev + 1
            end = t.max_paid if t.max_paid < 999_999 else 999
            current_lines.append(f"{start}-{end} {t.price:.0f}")
            prev = t.max_paid

        await query.message.reply_text(
            "<b>📐 修改阶梯方案</b>\n\n"
            "每行一个档位：<code>起始-结束 价格</code>\n\n"
            "<b>当前方案（可复制修改）：</b>\n"
            "<code>" + "\n".join(current_lines) + "</code>\n\n"
            "结束填 <code>999</code> 或 <code>0</code> = 无上限\n"
            "发送 /cancel 取消",
            parse_mode="HTML",
        )

    elif action == "edit_rebate":
        await query.answer()
        context.user_data[_STATE_KEY] = _STATE_EDIT_REBATE
        rate = pricing._get_rebate_rate()
        await query.message.reply_text(
            "🎁 <b>修改返利比例</b>\n\n"
            f"当前：<b>{rate*100:.0f}%</b>\n\n"
            "请发送新的比例数字，例如：\n"
            "  <code>10</code> = 10%\n"
            "  <code>15</code> = 15%\n\n"
            "发送 /cancel 取消",
            parse_mode="HTML",
        )

    elif action == "reset_confirm":
        paid_count = store.total_paid_count()
        try:
            await query.edit_message_text(
                "<b>⚠️ 确认重置付费计数？</b>\n\n"
                f"当前有效付费人数：<b>{paid_count}</b>\n\n"
                "重置后所有已付费订单将标记为测试状态，\n"
                "不再计入阶梯名额（不影响用户进群状态）。",
                parse_mode="HTML",
                reply_markup=_reset_confirm_keyboard(),
            )
        except BadRequest:
            pass
        await query.answer()

    elif action == "reset_do":
        count = await store.reset_paid_count()
        try:
            await query.edit_message_text(
                f"<b>✅ 重置完成</b>\n\n"
                f"已将 <b>{count}</b> 笔订单标记为测试状态。\n"
                f"当前有效付费人数：<b>{store.total_paid_count()}</b>\n"
                f"当前生效档位：<b>{pricing.current_price():.0f}U</b>",
                parse_mode="HTML",
                reply_markup=_main_keyboard(),
            )
        except BadRequest:
            pass
        await query.answer("已重置")


# ─── 文本输入 ─────────────────────────────────────────

async def config_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = context.user_data.get(_STATE_KEY)
    if state is None:
        return
    if not _admin_check(update.effective_user.id):
        return
    if state == _STATE_EDIT_TIERS:
        context.user_data.pop(_STATE_KEY, None)
        await _handle_tiers_input(update, context)
    elif state == _STATE_EDIT_REBATE:
        context.user_data.pop(_STATE_KEY, None)
        await _handle_rebate_input(update, context)


async def config_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if context.user_data.pop(_STATE_KEY, None):
        await update.effective_message.reply_text("↩ 已取消修改。")


# ─── 阶梯解析 ─────────────────────────────────────────

def _parse_tier_line(line: str) -> tuple[int, float] | None:
    """解析一行阶梯，支持：1-20 66 / 1 20 66"""
    normalized = line.replace(",", " ").replace("，", " ").replace("—", "-").replace("–", "-")

    if "-" in normalized:
        range_part, *rest = normalized.split(None, 1)
        parts = range_part.split("-")
        if len(parts) != 2 or len(rest) < 1:
            return None
        try:
            end = int(parts[1])
            price = float(rest[0].split()[0])
        except (ValueError, IndexError):
            return None
    else:
        parts = normalized.split()
        if len(parts) < 3:
            return None
        try:
            end = int(parts[1])
            price = float(parts[2])
        except ValueError:
            return None

    if end == 0 or end >= 999:
        end = 1_000_000
    return (end, price)


async def _handle_tiers_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.effective_message.text.strip()
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    tiers = []
    for i, line in enumerate(lines):
        result = _parse_tier_line(line)
        if result is None:
            await update.effective_message.reply_text(
                f"<b>❌ 第 {i + 1} 行格式错误</b>\n"
                f"<code>{line}</code>\n\n"
                "格式：<code>起始-结束 价格</code>\n"
                "例如：<code>1-20 66</code>\n\n"
                "请重新发送或 /cancel 取消",
                parse_mode="HTML",
            )
            context.user_data[_STATE_KEY] = _STATE_EDIT_TIERS
            return
        max_paid, price = result
        tiers.append({"max_paid": max_paid, "price": price})

    tiers.sort(key=lambda t: t["max_paid"])
    await store.set_config("price_tiers", tiers)

    from config import PriceTier
    display = [PriceTier(t["max_paid"], t["price"]) for t in tiers]

    await update.effective_message.reply_text(
        "✅ <b>阶梯方案已更新</b>\n\n"
        f"{_format_tiers_display(display)}\n\n"
        f"当前已付费 <b>{store.total_paid_count()}</b> 人\n"
        f"生效档位 <b>{pricing.current_price():.0f}U</b>",
        parse_mode="HTML",
    )


async def _handle_rebate_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = update.effective_message.text.strip().replace("%", "")
    try:
        value = float(text)
    except ValueError:
        await update.effective_message.reply_text(
            "❌ 请输入数字，例如 <code>10</code> 表示 10%\n\n请重新发送或 /cancel 取消",
            parse_mode="HTML",
        )
        context.user_data[_STATE_KEY] = _STATE_EDIT_REBATE
        return

    rate = value / 100.0
    await store.set_config("rebate_rate", rate)

    await update.effective_message.reply_text(
        f"✅ 返利比例已更新为 <b>{value:.0f}%</b>\n\n"
        f"当前档位 {pricing.current_price():.0f}U → 返利 {pricing.current_rebate():.1f}U",
        parse_mode="HTML",
    )
