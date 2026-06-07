"""全部文案模板。"""

from __future__ import annotations

# 主菜单按钮文字（同时用作 reply keyboard 文本与路由匹配）
# 统一规则：emoji 后固定一个空格
BTN_JOIN = "🙋‍♂️ 付费进群"
BTN_PROMOTE = "🤝 推广赚钱"
BTN_RANK = "💰 邀请排行"
BTN_SUPPORT = "💬 人工客服"


def welcome(display_name: str, channel: str) -> str:
    text = f"👋🏻 您好 {display_name}，欢迎使用本机器人 ！"
    if channel:
        text += f"\n\n关注频道 {channel}"
    return text


def order_text(order_no: str, amount: float, currency: str, ttl: int) -> str:
    return (
        f"支付单号: {order_no}\n"
        f"支付金额: {amount:.2f} {currency}\n\n"
        "点击下方按钮前往okpay支付后即可进群，名额有限先到先得，"
        "越早加入价格越优惠！\n\n"
        "💡 支付成功后机器人会自动给您发送进群链接\n\n"
        f"⚠️ 订单{ttl}秒有效，过期支付无效"
    )


def promote_text(
    bot_username: str,
    referral_code: str,
    invite_count: int,
    balance: float,
    total_rebate: float,
    rebate_per_paid: float,
    withdraw_min: float,
) -> str:
    link = f"https://t.me/{bot_username}/?start=p_{referral_code}"
    return (
        "🤝 推广赚钱\n\n"
        f"邀请好友当好友有付费行为后便可获得 {rebate_per_paid:.2f}U金额返利,"
        f"满{withdraw_min:.2f}即可提现\n\n"
        f"您当前已邀请人数：{invite_count}\n"
        f"剩余可提现金额：{balance:.2f}U\n"
        f"当前累计已获取返利：{total_rebate:.2f}U\n\n"
        f"邀请链接：{link}"
    )


_MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def ranking_text(rows: list[dict]) -> str:
    lines = [
        "🏆 付费邀请排行榜前二十名\n",
        "排名   付费人数   邀请人数    用户名",
        "━━━━━━━━━━━━━━",
    ]
    for idx, u in enumerate(rows, start=1):
        rank = _MEDALS.get(idx, f"{idx:>2}.")
        name = (u.get("username") or u.get("first_name") or "匿名").strip()
        if len(name) > 6:
            name = name[:6] + "…"
        paid = f"{u.get('paid_count', 0)}人"
        invite = f"{u.get('invite_count', 0)}人"
        lines.append(f"{rank}     {paid:>6}   {invite:>6}   {name}")
    if not rows:
        lines.append("暂无数据")
    return "\n".join(lines)


SUPPORT_TEXT = "👇\n点击下方按钮联系客服人员"

PAID_SUCCESS_TEXT = (
    "✅ 支付成功！\n\n"
    "这是您的专属进群链接（一次性，请尽快使用）：\n{link}\n\n"
    "感谢支持，祝您游戏愉快！"
)

ORDER_EXPIRED_TEXT = "⚠️ 订单 {order_no} 已超时失效，请重新点击「付费进群」生成新订单。"
ORDER_CANCELLED_TEXT = "❌ 已取消该订单。"
ORDER_CREATE_FAILED_TEXT = "⚠️ 暂时无法创建支付订单，请稍后重试，或点击「人工客服」联系我们。"

INVITE_RECORDS_EMPTY = "📊 邀请记录\n\n您还没有邀请任何好友。"
REBATE_RECORDS_EMPTY = "📈 返利记录\n\n您还没有任何返利记录。"


def invite_records_text(invites: list[dict]) -> str:
    lines = ["📊 邀请记录\n", f"累计邀请 {len(invites)} 人：\n"]
    for i, u in enumerate(invites[:50], start=1):
        name = (u.get("username") or u.get("first_name") or "匿名").strip()
        flag = "✅已付费" if u.get("paid_count", 0) > 0 else "⏳未付费"
        lines.append(f"{i}. {name} {flag}")
    return "\n".join(lines)


def rebate_records_text(rebates: list[dict], total: float) -> str:
    lines = ["📈 返利记录\n", f"累计返利 {total:.2f}U：\n"]
    for i, r in enumerate(rebates[:50], start=1):
        when = r.get("created_at", "")[:19].replace("T", " ")
        lines.append(f"{i}. +{r['amount']:.2f}U  来自付费好友  {when}")
    return "\n".join(lines)
