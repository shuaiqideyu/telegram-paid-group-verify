"""全部文案模板。"""

from __future__ import annotations

# 主菜单按钮文字
BTN_JOIN = "🙋‍♂️ 付费进群"
BTN_PROMOTE = "🤝 推广赚钱"
BTN_RANK = "🏆 邀请排行"
BTN_SUPPORT = "💬 人工客服"


def welcome(display_name: str, channel: str) -> str:
    text = f"👋 <b>欢迎</b>\n\n{display_name}，欢迎使用本机器人"
    if channel:
        text += f"\n\n关注频道 {channel}"
    return text


def order_text(order_no: str, amount: float, currency: str, ttl: int) -> str:
    minutes = ttl // 60 if ttl >= 60 else 0
    ttl_str = f"{minutes}分钟" if minutes else f"{ttl}秒"
    return (
        "💰 <b>支付订单</b>\n\n"
        f"金额：<b>{amount:.2f} {currency}</b>\n"
        f"订单号：<code>{order_no}</code>\n\n"
        "点击下方按钮前往 OkPay 支付后即可进群\n"
        "名额有限先到先得，越早加入越优惠\n\n"
        f"支付成功后自动发送进群链接\n"
        f"订单 {ttl_str} 内有效"
    )


def promote_text(
    bot_username: str,
    referral_code: str,
    invite_count: int,
    total_rebate: float,
    rebate_rate: float = 0.1,
) -> str:
    link = f"https://t.me/{bot_username}/?start=p_{referral_code}"
    return (
        "🤝 <b>推广赚钱</b>\n\n"
        f"邀请好友付费入群即可获得 <b>{rebate_rate*100:.0f}%</b> 返利\n"
        "管理员确认后自动转账到您的 OkPay\n\n"
        f"已邀请 <b>{invite_count}</b> 人\n"
        f"累计返利 <b>{total_rebate:.2f}U</b>\n\n"
        f"邀请链接\n<code>{link}</code>"
    )


_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def ranking_text(rows: list[dict]) -> str:
    lines = ["🏆 <b>邀请排行榜 TOP20</b>\n"]
    for idx, u in enumerate(rows, start=1):
        rank = _MEDALS.get(idx, f" {idx}.")
        name = (u.get("first_name") or "匿名").strip()
        if len(name) > 8:
            name = name[:8] + "…"
        paid = u.get("paid_count", 0)
        inv = u.get("invite_count", 0)
        lines.append(f"{rank} {name}  付费{paid}人 / 邀请{inv}人")
    if not rows:
        lines.append("\n暂无数据")
    return "\n".join(lines)


SUPPORT_TEXT = "💬 <b>人工客服</b>\n\n点击下方按钮联系客服"

PAID_SUCCESS_TEXT = (
    "✅ <b>支付成功</b>\n\n"
    "您的专属进群链接（一次性）：\n{link}\n\n"
    "请尽快使用，感谢支持"
)

ORDER_EXPIRED_TEXT = "订单已超时，请重新点击「付费进群」生成新订单"
ORDER_CANCELLED_TEXT = "已取消订单"
ORDER_CREATE_FAILED_TEXT = "创建订单失败，请稍后重试或联系客服"

INVITE_RECORDS_EMPTY = "📋 <b>邀请记录</b>\n\n暂无邀请"
REBATE_RECORDS_EMPTY = "📋 <b>返利记录</b>\n\n暂无返利"


def invite_records_text(invites: list[dict]) -> str:
    lines = [f"📋 <b>邀请记录</b>  共 {len(invites)} 人\n"]
    for i, u in enumerate(invites[:50], start=1):
        name = (u.get("first_name") or u.get("username") or "匿名").strip()
        flag = "✓" if u.get("paid_count", 0) > 0 else "…"
        lines.append(f"  {i}. {name}  {flag}")
    return "\n".join(lines)


def rebate_records_text(rebates: list[dict], total: float) -> str:
    lines = [f"📋 <b>返利记录</b>  累计 {total:.2f}U\n"]
    for i, r in enumerate(rebates[:50], start=1):
        when = r.get("created_at", "")[:10]
        lines.append(f"  {i}. +{r['amount']:.2f}U  {when}")
    return "\n".join(lines)
