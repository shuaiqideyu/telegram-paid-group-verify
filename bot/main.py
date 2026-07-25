"""入口：装配 Application、注册 handler、启动回调 webhook 与过期任务，长轮询运行。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from bot import texts
from bot.handlers import admin, config, join, promote, ranking, start, support
from bot.services.payment import get_provider
from bot.services.settlement import (
    delete_admin_notify_msg,
    handle_order_callback,
    settle_and_deliver,
)
from bot.services.store import store
from bot.webhook.server import start_webhook
from config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("paid-group-bot")


async def expire_orders_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """把超时未支付的 pending 订单标记为 expired；到期前先查单兜底补单。"""
    now = datetime.now(timezone.utc)
    provider = get_provider()
    for order in store.pending_orders():
        try:
            expires = datetime.fromisoformat(order["expires_at"])
        except (KeyError, ValueError):
            continue
        if now < expires:
            continue
        order_no = order["order_no"]
        # 兜底：标记过期前主动查单，已支付则通知管理员确认（防 OkPay 回调丢失漏单）。
        try:
            if await provider.query_paid(order_no):
                log.info("到期前查单发现已支付，自动结算 %s", order_no)
                await settle_and_deliver(context.bot, order_no)
                continue
        except Exception as exc:  # noqa: BLE001 查单失败不阻断过期流程
            log.info("到期查单失败 %s: %s", order_no, exc)
        await store.set_order_status(order_no, "expired")
        log.info("订单超时失效 %s", order_no)
        # 通知用户订单已超时
        try:
            await context.bot.send_message(
                chat_id=order["user_id"],
                text=texts.ORDER_EXPIRED_TEXT,
            )
        except Exception:  # noqa: BLE001
            pass
        # 删除管理员侧通知消息，防沉积
        await delete_admin_notify_msg(context.bot, order_no)


async def on_startup(application: Application) -> None:
    store.load()
    # 缓存 bot username（供邀请深链使用）
    me = await application.bot.get_me()
    if not settings.bot_username:
        object.__setattr__(settings, "bot_username", me.username or "")
    application.bot_data["webhook_runner"] = await start_webhook(application)
    log.info("机器人启动完成：@%s", me.username)


async def on_shutdown(application: Application) -> None:
    runner = application.bot_data.get("webhook_runner")
    if runner is not None:
        await runner.cleanup()
        log.info("支付回调服务已关闭")


def _text_eq(label: str):
    return filters.TEXT & ~filters.COMMAND & filters.Regex(rf"^{label}$")


def build_application() -> Application:
    if not settings.bot_token:
        raise SystemExit("缺少 BOT_TOKEN，请在 .env 中配置。")

    application = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(on_startup)
        .post_shutdown(on_shutdown)
        .build()
    )

    # 仅私聊响应
    pm = filters.ChatType.PRIVATE

    # 命令
    application.add_handler(CommandHandler("start", start.start, filters=pm))
    application.add_handler(CommandHandler("id", admin.chat_id, filters=pm))
    application.add_handler(CommandHandler("stats", admin.stats, filters=pm))
    application.add_handler(CommandHandler("paytest", admin.paytest, filters=pm))
    application.add_handler(CommandHandler("config", config.config_cmd, filters=pm))
    application.add_handler(CommandHandler("cancel", config.config_cancel, filters=pm))

    # 管理员配置输入（在主菜单之前拦截，处于编辑状态时优先处理）
    application.add_handler(
        MessageHandler(pm & filters.TEXT & ~filters.COMMAND, config.config_text_input),
        group=-1,
    )

    # 主菜单（底部常驻键盘文本）
    application.add_handler(MessageHandler(pm & _text_eq(texts.BTN_JOIN), join.join))
    application.add_handler(MessageHandler(pm & _text_eq(texts.BTN_PROMOTE), promote.promote))
    application.add_handler(MessageHandler(pm & _text_eq(texts.BTN_RANK), ranking.ranking))
    application.add_handler(MessageHandler(pm & _text_eq(texts.BTN_SUPPORT), support.support))

    # 内联回调
    application.add_handler(CallbackQueryHandler(config.config_callback, pattern=r"^cfg:"))
    application.add_handler(CallbackQueryHandler(handle_order_callback, pattern=r"^order:(confirm|reject):"))
    application.add_handler(CallbackQueryHandler(handle_order_callback, pattern=r"^rebate:confirm:"))
    application.add_handler(CallbackQueryHandler(join.cancel_order, pattern=r"^order:cancel:"))
    application.add_handler(CallbackQueryHandler(promote.show_invites, pattern=r"^promote:invites$"))
    application.add_handler(CallbackQueryHandler(promote.show_rebates, pattern=r"^promote:rebates$"))
    application.add_handler(CallbackQueryHandler(support.cancel, pattern=r"^support:cancel$"))

    # 周期任务：清理过期订单
    if application.job_queue is not None:
        application.job_queue.run_repeating(expire_orders_job, interval=15, first=15)

    return application


def main() -> None:
    application = build_application()
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
