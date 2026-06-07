"""OkPay 商户支付渠道实现。

依据官方文档 `OkayPay (1).php` / `Okpay (1).txt`，并对齐发卡 / 积分机器人的生产实现：

- 接口：``https://api.okaypay.me/shop/``，``POST`` **form-urlencoded**
  （PHP ``http_build_query``；txt 文档里“数据格式 JSON”仅指回调，以 SDK 实际行为为准）。
- 签名：``strtoupper(md5(urldecode(http_build_query(ksort(array_filter(data + id)))) + '&token=' + token))``。
  ``array_filter`` 默认按 ``empty()`` 过滤（``""`` / ``"0"`` / ``0`` / ``False`` / ``[]``），
  发送的 form 值必须使用签名后的字符串值，否则验签 100% 失败。
- 回调：JSON / form 都兼容（实际主路径是 JSON）；先验签，
  充值成功判定 = 顶层整体状态成功 + 内层 ``type == "deposit"`` 且 ``status == 1``。
- 坑：OkPay 后台已登记全局回调地址时，下单再传 ``callback_url`` 会被对方安全校验拒绝
  （“callback_url 参数验证失败”），故默认不传（``OKPAY_SEND_CALLBACK_URL=false``）。
"""
from __future__ import annotations

import hashlib
import json
import logging
from decimal import Decimal
from typing import Any, Mapping

import aiohttp

from config import settings

from .base import CallbackResult, PaymentError, PaymentProvider

log = logging.getLogger(__name__)

# webhook 路由与此保持一致；OkPay 后台回调地址 = WEBHOOK_PUBLIC_BASE + 此路径。
OKPAY_CALLBACK_PATH = "/pay/okpay/callback"


class OkPayClient:
    """OkPay 商户 HTTP 客户端（协议层）。

    签名必须和 PHP 端逐字节一致：``array_filter`` → ``ksort`` → ``http_build_query``
    → ``urldecode`` → ``&token=`` → ``md5`` → ``strtoupper``。``_php_*`` 工具精确对齐
    PHP 对 ``""`` / ``"0"`` / ``0`` / ``False`` / ``[]`` 的 falsy 过滤行为。
    """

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

    # ---------- PHP 兼容工具 ----------
    @staticmethod
    def _php_str(v: Any) -> str:
        if isinstance(v, bool):
            return "1" if v else ""
        if isinstance(v, int):
            return str(v)
        if isinstance(v, float):
            return f"{v:g}"
        if isinstance(v, Decimal):
            return f"{float(v):g}"
        return str(v)

    @staticmethod
    def _php_falsy(v: Any) -> bool:
        """对应 PHP ``array_filter`` 默认的 ``empty()`` 过滤规则。"""
        if v is None:
            return True
        if isinstance(v, bool):
            return not v
        if isinstance(v, (int, float, Decimal)) and v == 0:
            return True
        if isinstance(v, str) and v in ("", "0"):
            return True
        if isinstance(v, (list, dict)) and len(v) == 0:
            return True
        return False

    def _php_build_query(self, data: dict) -> str:
        parts: list[str] = []
        for k, v in data.items():
            if isinstance(v, dict):
                # 嵌套字典按 PHP http_build_query 输出为 ``k[subk]=v``。
                for sub_k, sub_v in v.items():
                    parts.append(f"{k}[{sub_k}]={self._php_str(sub_v)}")
            else:
                parts.append(f"{k}={self._php_str(v)}")
        return "&".join(parts)

    def _sign(self, data: dict) -> dict:
        """对发送数据签名，返回可直接当 form body 发送的字符串字典（含 sign）。"""
        data = dict(data)
        data["id"] = self.app_id
        filtered: dict[str, str] = {}
        for k, v in data.items():
            if not self._php_falsy(v):
                filtered[k] = self._php_str(v)
        sorted_data = dict(sorted(filtered.items()))
        query = self._php_build_query(sorted_data) + "&token=" + self.token
        filtered["sign"] = hashlib.md5(query.encode()).hexdigest().upper()
        return filtered

    def verify_callback(self, data: Mapping[str, Any]) -> bool:
        """验证回调签名。回调里嵌套的 ``data`` 字典需保留参与签名、不过滤。"""
        incoming = str(data.get("sign", "")).upper()
        if not incoming:
            return False
        filtered: dict[str, Any] = {}
        for k, v in data.items():
            if k == "sign":
                continue
            if isinstance(v, dict):
                filtered[k] = v  # 嵌套 data 不过滤
            elif not self._php_falsy(v):
                filtered[k] = v
        sorted_data = dict(sorted(filtered.items()))
        query = self._php_build_query(sorted_data) + "&token=" + self.token
        expected = hashlib.md5(query.encode()).hexdigest().upper()
        return incoming == expected

    # ---------- HTTP ----------
    async def _post(self, endpoint: str, data: dict) -> dict:
        """统一 POST（form-urlencoded）。网络/解析异常统一降级为 ``code=-1``。"""
        signed = self._sign(data)
        url = self.api_base + endpoint
        timeout = aiohttp.ClientTimeout(total=self._timeout)
        headers = {"User-Agent": "HTTP CLIENT"}
        try:
            async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
                # ssl=False 对齐官方 PHP SDK（CURLOPT_SSL_VERIFYPEER=FALSE）与积分机器人实现。
                async with session.post(url, data=signed, ssl=False) as resp:
                    body = await resp.text()
        except Exception as exc:  # noqa: BLE001 网络异常统一降级，由上层兜底/重试
            log.warning("OkPay %s 请求失败: %s", endpoint, exc)
            return {"code": -1, "msg": str(exc)}
        try:
            return json.loads(body)
        except ValueError:
            log.warning("OkPay %s 响应非 JSON: %s", endpoint, body[:200])
            return {"code": -1, "msg": f"invalid response: {body[:200]}"}

    @staticmethod
    def _is_success(resp: dict) -> bool:
        if resp.get("status") == "success":
            return True
        try:
            return int(resp.get("code")) in (200, 10000)
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _error_msg(resp: dict) -> str:
        return str(resp.get("msg") or resp.get("message") or "OkPay 未返回错误详情")

    # ---------- 业务接口 ----------
    async def create_pay_link(
        self,
        *,
        unique_id: str,
        amount: float,
        coin: str,
        name: str = "",
        callback_url: str = "",
        return_url: str = "",
    ) -> tuple[bool, str, str, str]:
        """创建支付链接，返回 ``(success, pay_url, order_id, message)``。"""
        payload: dict[str, Any] = {"amount": float(amount), "coin": coin}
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


def _business_fields(data: Mapping[str, Any]) -> tuple[Mapping[str, Any], bool]:
    """取业务字段所在 dict 及是否为嵌套结构。

    OkPay 回调可能把业务字段嵌在 ``data`` 子对象里（JSON 主路径），
    也可能扁平铺在顶层（form 兜底），两种都兼容。
    """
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

        # 顶层整体状态：仅在嵌套回调里才有 status/code 这层，扁平回调跳过以免与
        # 订单 status 混淆。顶层若给出整体状态则必须为成功（status=success / code∈{200,10000}）。
        top_ok = True
        if nested:
            top_status = str(data.get("status", "")).lower()
            top_code = data.get("code")
            if top_status or top_code is not None:
                code_ok = False
                try:
                    code_ok = int(top_code) in (200, 10000)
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
