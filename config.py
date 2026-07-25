"""集中配置：从环境变量 / .env 读取所有运行参数。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

load_dotenv(BASE_DIR / ".env")


def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _get_float(key: str, default: float) -> float:
    raw = _get(key)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _get_int(key: str, default: int) -> int:
    raw = _get(key)
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _get_bool(key: str, default: bool) -> bool:
    raw = _get(key).lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on", "y")


def _get_id_list(key: str) -> list[int]:
    raw = _get(key)
    out: list[int] = []
    for part in raw.replace(" ", "").split(","):
        if part:
            try:
                out.append(int(part))
            except ValueError:
                continue
    return out


@dataclass(frozen=True)
class PriceTier:
    max_paid: int
    price: float


def _get_price_tiers() -> list[PriceTier]:
    raw = _get("PRICE_TIERS")
    default_price = _get_float("PRICE_DEFAULT", 88.0)
    if not raw:
        return [PriceTier(1_000_000, default_price)]
    try:
        data = json.loads(raw)
        tiers = [
            PriceTier(int(t["max_paid"]), float(t["price"]))
            for t in data
        ]
        tiers.sort(key=lambda t: t.max_paid)
        return tiers
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return [PriceTier(1_000_000, default_price)]


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(default_factory=lambda: _get("BOT_TOKEN"))
    bot_username: str = field(default_factory=lambda: _get("BOT_USERNAME"))
    channel: str = field(default_factory=lambda: _get("CHANNEL"))
    admin_ids: list[int] = field(default_factory=lambda: _get_id_list("ADMIN_IDS"))

    target_group_id: int = field(default_factory=lambda: _get_int("TARGET_GROUP_ID", 0))
    support_url: str = field(default_factory=lambda: _get("SUPPORT_URL"))

    # 角色账号（username，不含@；用于通知/显示）
    support_username: str = field(default_factory=lambda: _get("SUPPORT_USERNAME"))
    notify_username: str = field(default_factory=lambda: _get("NOTIFY_USERNAME"))
    admin_username: str = field(default_factory=lambda: _get("ADMIN_USERNAME"))

    currency: str = field(default_factory=lambda: _get("CURRENCY", "USDT"))
    order_ttl_seconds: int = field(
        default_factory=lambda: _get_int("ORDER_TTL_SECONDS", 90)
    )
    rebate_rate: float = field(
        default_factory=lambda: _get_float("REBATE_RATE", 0.1)
    )
    withdraw_min: float = field(
        default_factory=lambda: _get_float("WITHDRAW_MIN", 20.0)
    )
    price_tiers: list[PriceTier] = field(default_factory=_get_price_tiers)
    price_default: float = field(
        default_factory=lambda: _get_float("PRICE_DEFAULT", 35.0)
    )

    payment_provider: str = field(
        default_factory=lambda: _get("PAYMENT_PROVIDER", "okpay")
    )
    # OkPay 商户接口（HMAC-SHA256）。凭据来自 OkPay 私聊机器人「商户信息」；token 仅本地算签。
    okpay_app_id: int = field(default_factory=lambda: _get_int("OKPAY_APP_ID", 0))
    okpay_token: str = field(default_factory=lambda: _get("OKPAY_TOKEN"))
    okpay_api_base: str = field(
        default_factory=lambda: _get("OKPAY_API_BASE", "https://api.okaypay.me/shop/")
    )
    # 单独订单回调地址，留空则用 webhook_public_base 拼出 /pay/okpay/callback。
    okpay_callback_url: str = field(default_factory=lambda: _get("OKPAY_CALLBACK_URL"))
    # 是否在下单请求里携带 callback_url。OkPay 后台已登记全局回调地址时，下单再
    # 重复传会被对方安全校验拒绝（“callback_url 参数验证失败”），故默认关闭。
    okpay_send_callback_url: bool = field(
        default_factory=lambda: _get_bool("OKPAY_SEND_CALLBACK_URL", False)
    )

    webhook_host: str = field(default_factory=lambda: _get("WEBHOOK_HOST", "0.0.0.0"))
    webhook_port: int = field(default_factory=lambda: _get_int("WEBHOOK_PORT", 8090))
    webhook_public_base: str = field(
        default_factory=lambda: _get("WEBHOOK_PUBLIC_BASE", "http://127.0.0.1:8090")
    )

    def is_admin(self, user_id: int) -> bool:
        return user_id in self.admin_ids


settings = Settings()
