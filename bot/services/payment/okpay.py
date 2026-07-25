"""OkPay 商户支付渠道实现（HMAC-SHA256）。

- 接口：``https://api.okaypay.me/shop/``，``POST`` **form-urlencoded**
- 签名：``HMAC-SHA256(base, token)`` 大写十六进制；请求必带 ``id`` /
  ``timestamp`` / ``nonce`` / ``sign``（见 ``okpay_sign``）
- 回调：JSON 主路径；先验签（嵌套 ``data`` 按点号展开），充值成功 =
  顶层 ``status=success`` + 内层 ``type=deposit`` 且 ``status=1``
- 坑：OkPay 后台已登记全局回调地址时，下单再传 ``callback_url`` 可能被
  安全校验拒绝，故默认不传（``OKPAY_SEND_CALLBACK_URL=false``）
"""
from __future__ import annotations

import json
import logging
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping

import aiohttp

from config import settings

from . import okpay_sign
from .base import CallbackResult, PaymentError, PaymentProvider

log = logging.getLogger(__name__)

# webhook 路由与此保持一致；OkPay 后台回调地址 = WEBHOOK_PUBLIC_BASE + 此路径。
OKPAY_CALLBACK_PATH = "/pay/okpay/callback"


def _amount_str(amount: float | Decimal | int | str) -> str:
    """金额转签名友好字符串：不补零、不改精度（``35.0`` → ``35``，``100.5`` → ``100.5``）。"""
    if isinstance(amount, str):
        raw = amount.strip()
    else:
        try:
            raw = format(Decimal(str(amount)), "f")
        except (InvalidOperation, ValueError):
            raw = str(amount)
    if "." in raw:
        raw = raw.rstrip("0").rstrip(".")
    return raw or "0"


class OkPayClient:
    """OkPay 商户 HTTP 客户端（HMAC-SHA256 协议层）。"""

    def __init__(
        self,
        *,
        app_id: int,
        token: str,
        api_base: str = "https://api.okaypay.me/shop/",
        timeout: float = 15.0,
    ) -> None:
        self.app_id = app_id
        self.token = token
        self.api_base = api_base if api_base.endswith("/") else api_base + "/"
        self._timeout = timeout

    def verify_callback(self, data: Mapping[str, Any]) -> bool:
        """验证回调 / 成功响应签名（恒定时间比较）。"""
        return okpay_sign.verify(dict(data), self.token)

    async def _post(self, endpoint: str, data: dict) -> dict:
        """统一 POST（form-urlencoded）。成功响应先验签再信任。"""
        signed = okpay_sign.signed_request(data, self.app_id, self.token)
        url = self.api_base + endpoint
        timeout = aiohttp.ClientTimeout(total=self._timeout)
        headers = {"User-Agent": "HTTP CLIENT"}
        try:
            async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                async with session.post(url, data=signed) as resp:
                    body = await resp.text()
        except Exception as exc:  # noqa: BLE001 网络异常统一降级，由上层兜底/重试
            log.warning("OkPay %s 请求失败: %s", endpoint, exc)
            return {"status": "error", "msg": str(exc)}
        try:
            parsed = json.loads(body)
        except ValueError:
            log.warning("OkPay %s 响应非 JSON: %s", endpoint, body[:200])
            return {"status": "error", "msg": f"invalid response: {body[:200]}"}
        if not isinstance(parsed, dict):
            return {"status": "error", "msg": "invalid response shape"}
        if parsed.get("status") == "success" and not self.verify_callback(parsed):
            log.warning("OkPay %s 响应验签失败", endpoint)
            return {"status": "error", "msg": "response signature invalid"}
        return parsed

    @staticmethod
    def _is_success(resp: dict) -> bool:
        return resp.get("status") == "success"

    @staticmethod
    def _error_msg(resp: dict) -> str:
        return str(resp.get("msg") or resp.get("message") or "OkPay 未返回错误详情")

    async def create_pay_link(
        self,
        *,
        unique_id: str,
        amount: float | Decimal | str,
        coin: str,
        name: str = "",
        callback_url: str = "",
        return_url: str = "",
    ) -> tuple[bool, str, str, str]:
        """创建支付链接，返回 ``(success, pay_url, order_id, message)``。"""
        payload: dict[str, Any] = {
            "amount": _amount_str(amount),
            "coin": coin,
        }
        if unique_id:
            payload["unique_id"] = unique_id
        if name:
            payload["name"] = name
        if return_url:
            payload["return_url"] = return_url
        if callback_url:
            payload["callback_url"] = callback_url

        resp = await self._post("payLink", payload)
        if self._is_success(resp):
            d = resp.get("data") or {}
            return True, str(d.get("pay_url", "")), str(d.get("order_id", "")), ""
        return False, "", "", self._error_msg(resp)

    async def check_deposit(self, unique_id: str) -> tuple[int, float]:
        """对账查单，返回 ``(status, amount)``；status：0 未付款 / 1 已付款。"""
        resp = await self._post("checkDeposit", {"unique_id": unique_id})
        if not self._is_success(resp):
            return 0, 0.0
        d = resp.get("data") or {}
        try:
            status = int(d.get("status", 0) or 0)
        except (TypeError, ValueError):
            status = 0
        try:
            amount = float(d.get("amount", 0) or 0)
        except (TypeError, ValueError):
            amount = 0.0
        return status, amount

    async def transfer(
        self,
        *,
        unique_id: str,
        amount: float | Decimal | str,
        coin: str,
        to_user_id: str | int,
        name: str = "",
        callback_url: str = "",
    ) -> tuple[bool, str]:
        """出款到指定用户（异步受理）。返回 ``(accepted, message)``。

        接口成功仅表示受理；最终放款以回调 / ``checkTransfer`` 为准。
        """
        payload: dict[str, Any] = {
            "amount": _amount_str(amount),
            "coin": coin,
            "to_user_id": to_user_id,
        }
        if unique_id:
            payload["unique_id"] = unique_id
        if name:
            payload["name"] = name
        if callback_url:
            payload["callback_url"] = callback_url

        resp = await self._post("transfer", payload)
        if self._is_success(resp):
            return True, ""
        return False, self._error_msg(resp)


def _business_fields(data: Mapping[str, Any]) -> tuple[Mapping[str, Any], bool]:
    """取业务字段所在 dict 及是否为嵌套结构。"""
    nested = data.get("data")
    if isinstance(nested, dict):
        return nested, True
    return data, False


class OkpayProvider(PaymentProvider):
    name = "okpay"

    def __init__(self) -> None:
        self._client = OkPayClient(
            app_id=settings.okpay_app_id,
            token=settings.okpay_token,
            api_base=settings.okpay_api_base,
        )

    @property
    def client(self) -> OkPayClient:
        return self._client

    def _callback_url(self) -> str:
        """下单时携带的回调地址。默认空（依赖 OkPay 后台全局回调）。"""
        if not settings.okpay_send_callback_url:
            return ""
        if settings.okpay_callback_url:
            return settings.okpay_callback_url
        base = settings.webhook_public_base.rstrip("/")
        return f"{base}{OKPAY_CALLBACK_PATH}"

    async def create_payment(
        self, *, order_no: str, amount: float, currency: str, user_id: int
    ) -> str:
        if not settings.okpay_app_id or not settings.okpay_token:
            raise PaymentError("OkPay 未配置 App ID / 密钥")

        ok, pay_url, order_id, msg = await self._client.create_pay_link(
            unique_id=order_no,
            amount=amount,
            coin=currency,
            name="付费进群",
            callback_url=self._callback_url(),
        )
        if not ok or not pay_url:
            log.warning("OkPay 下单失败 order_no=%s: %s", order_no, msg)
            raise PaymentError(msg or "创建支付链接失败")
        log.info("OkPay 下单成功 order_no=%s order_id=%s", order_no, order_id)
        return pay_url

    def parse_callback(
        self, *, data: Mapping[str, Any], headers: Mapping[str, str]
    ) -> CallbackResult:
        ok = self._client.verify_callback(data)
        biz, nested = _business_fields(data)

        try:
            inner_status = int(biz.get("status", 0) or 0)
        except (TypeError, ValueError):
            inner_status = 0
        cb_type = str(biz.get("type", "") or data.get("type", "")).lower()
        order_no = str(biz.get("unique_id", "") or "") or None
        try:
            raw_amount = biz.get("amount")
            amount = float(raw_amount) if raw_amount is not None else None
        except (TypeError, ValueError):
            amount = None

        # 新协议：成功回调顶层必有 status=success + code=200 + sign。
        top_ok = True
        if nested:
            top_status = str(data.get("status", "")).lower()
            top_code = data.get("code")
            if top_status or top_code is not None:
                code_ok = False
                try:
                    code_ok = int(top_code) == 200
                except (TypeError, ValueError):
                    code_ok = False
                top_ok = top_status == "success" or code_ok

        is_deposit = cb_type in ("deposit", "")  # 充值；type 缺省时按充值处理
        paid = ok and top_ok and is_deposit and inner_status == 1

        if not ok:
            log.warning("OkPay 回调验签失败 order_no=%s", order_no)

        return CallbackResult(
            ok=ok,
            order_no=order_no,
            paid=paid,
            amount=amount,
            raw=dict(data),
            message="signature ok" if ok else "bad signature",
        )

    async def query_paid(self, order_no: str) -> bool:
        """对账兜底：主动查单，已付款返回 True（回调丢失时补救发链接）。"""
        if not settings.okpay_app_id or not settings.okpay_token:
            return False
        try:
            status, _ = await self._client.check_deposit(order_no)
        except Exception as exc:  # noqa: BLE001
            log.info("OkPay 查单失败 order_no=%s: %s", order_no, exc)
            return False
        return status == 1
