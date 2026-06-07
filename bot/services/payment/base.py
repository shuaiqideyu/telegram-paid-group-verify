"""支付提供方抽象接口。

接入新的支付渠道只需实现本接口并在 payment/__init__.py 注册。
机器人核心逻辑只依赖这里的抽象，不关心具体渠道。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Mapping


class PaymentError(Exception):
    """创建支付链接失败（下单接口返回错误或网络异常）。

    handler 应捕获本异常并提示用户稍后重试，避免把空的支付链接塞进按钮
    （Telegram 对空 url 的 InlineKeyboardButton 会直接抛错）。
    """


@dataclass
class CallbackResult:
    """解析支付回调后的标准结果。"""

    ok: bool  # 签名/格式是否校验通过
    order_no: str | None  # 渠道回传的商户订单号
    paid: bool  # 是否为「支付成功」事件
    amount: float | None  # 回传金额
    raw: Mapping[str, Any]  # 原始回调数据（排错用）
    message: str = ""  # 给渠道回包/日志的说明


class PaymentProvider(ABC):
    """支付渠道接口。"""

    name: str = "base"

    @abstractmethod
    async def create_payment(
        self, *, order_no: str, amount: float, currency: str, user_id: int
    ) -> str:
        """创建一笔支付，返回用户应跳转的收银台 URL。"""

    @abstractmethod
    def parse_callback(
        self, *, data: Mapping[str, Any], headers: Mapping[str, str]
    ) -> CallbackResult:
        """校验并解析异步回调（webhook）。

        必须在内部完成签名校验，调用方仅信任返回的 CallbackResult。
        """

    def callback_ack(self, result: CallbackResult) -> str:
        """渠道要求的同步回包内容（多数渠道要求返回 success/ok）。"""
        return "success" if result.ok else "fail"

    async def query_paid(self, order_no: str) -> bool:
        """主动查单（对账兜底），返回该订单是否已支付。

        默认不支持（返回 False）；支持查单的渠道应 override。
        """
        return False
