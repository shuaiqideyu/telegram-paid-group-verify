"""支付回调 webhook（aiohttp）。

与 PTB 跑在同一事件循环里，由 main.py 在 post_init 启动、post_shutdown 关闭。
对外暴露：
  POST /pay/okpay/callback  —— okpay 异步通知
  GET  /health              —— 健康检查
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import web
from telegram.ext import Application

from bot.services.payment import get_provider
from bot.services.settlement import settle_and_deliver
from config import settings

log = logging.getLogger(__name__)


async def _read_payload(request: web.Request) -> dict[str, Any]:
    """OkPay 回调可能是 JSON 或 form（http_build_query），两种都兼容。"""
    ctype = (request.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        try:
            data = await request.json()
            if isinstance(data, dict):
                return data
        except Exception:  # noqa: BLE001
            pass
    try:
        post = await request.post()
    except Exception:  # noqa: BLE001
        return {}
    return {k: v for k, v in post.items()}


async def _okpay_callback(request: web.Request) -> web.Response:
    application: Application = request.app["tg_app"]
    provider = get_provider()

    payload = await _read_payload(request)
    if not payload:
        # 多为 OkPay 心跳 / 探测请求，无业务影响。
        return web.json_response({"status": "fail", "msg": "empty payload"})

    result = provider.parse_callback(data=payload, headers=dict(request.headers))
    log.info(
        "收到 okpay 回调 order_no=%s paid=%s ok=%s",
        result.order_no,
        result.paid,
        result.ok,
    )

    if result.ok and result.paid and result.order_no:
        # shield：OkPay webhook 超时断开会取消本请求协程，shield 保证发链接 /
        # 写存储 / 返利结算跑完，避免“钱到账但没发进群链接”。
        await asyncio.shield(settle_and_deliver(application.bot, result.order_no))

    # 新协议：处理成功须回 HTTP 200；验签失败用 400，避免平台把坏请求当成功。
    if result.ok:
        return web.json_response({"status": "success"}, status=200)
    return web.json_response({"status": "fail", "msg": result.message or "bad sign"}, status=400)


async def _health(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok"})


def build_web_app(application: Application) -> web.Application:
    app = web.Application()
    app["tg_app"] = application
    app.router.add_post("/pay/okpay/callback", _okpay_callback)
    app.router.add_get("/health", _health)
    return app


async def start_webhook(application: Application) -> web.AppRunner:
    app = build_web_app(application)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.webhook_host, settings.webhook_port)
    await site.start()
    log.info(
        "支付回调服务已启动 http://%s:%s (回调路径 /pay/okpay/callback)",
        settings.webhook_host,
        settings.webhook_port,
    )
    return runner
