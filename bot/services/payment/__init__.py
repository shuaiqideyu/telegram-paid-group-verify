"""支付提供方工厂。"""

from __future__ import annotations

from config import settings

from .base import CallbackResult, PaymentError, PaymentProvider
from .okpay import OkpayProvider

__all__ = ["CallbackResult", "PaymentError", "PaymentProvider", "get_provider"]

_PROVIDERS: dict[str, type[PaymentProvider]] = {
    "okpay": OkpayProvider,
}

_instance: PaymentProvider | None = None


def get_provider() -> PaymentProvider:
    global _instance
    if _instance is None:
        cls = _PROVIDERS.get(settings.payment_provider, OkpayProvider)
        _instance = cls()
    return _instance
