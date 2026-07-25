"""动态定价：按已付费人数选档。返利 = 价格 × 比例。

优先读 store 中管理员在线配置的阶梯，fallback 到 .env 静态配置。
"""
from __future__ import annotations

from config import PriceTier, settings
from bot.services.store import store


def _get_tiers() -> list[PriceTier]:
    """优先取管理员动态配置的阶梯，否则用 .env 静态值。"""
    dynamic = store.get_config("price_tiers")
    if dynamic:
        try:
            return [
                PriceTier(int(t["max_paid"]), float(t["price"]))
                for t in dynamic
            ]
        except (KeyError, TypeError, ValueError):
            pass
    return settings.price_tiers


def _get_rebate_rate() -> float:
    """优先取管理员动态配置的返利比例。"""
    dynamic = store.get_config("rebate_rate")
    if dynamic is not None:
        try:
            return float(dynamic)
        except (TypeError, ValueError):
            pass
    return settings.rebate_rate


def _tier_for_paid_count(paid_count: int) -> PriceTier:
    tiers = _get_tiers()
    for tier in tiers:
        if paid_count < tier.max_paid:
            return tier
    return tiers[-1] if tiers else PriceTier(1_000_000, settings.price_default)


def current_tier() -> PriceTier:
    paid_count = store.total_paid_count()
    return _tier_for_paid_count(paid_count)


def current_price() -> float:
    return current_tier().price


def current_rebate() -> float:
    """当前推荐奖励 = 当前价格 × 返利比例。"""
    return current_price() * _get_rebate_rate()
