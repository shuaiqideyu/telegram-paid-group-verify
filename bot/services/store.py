"""本地 JSON 存储层。

单文件持久化（data/store.json），进程内用 asyncio.Lock 串行化写入，
写入采用「临时文件 + 原子替换」避免半写坏档。结构简单、零外部依赖，
方便后续平滑迁移到真正的 DB。
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import string
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import DATA_DIR

_ALPHABET = string.ascii_letters + string.digits
_REF_CODE_LEN = 8


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _empty_db() -> dict[str, Any]:
    return {
        "users": {},        # str(tg_id) -> user dict
        "orders": {},       # order_no -> order dict
        "rebates": [],      # list of rebate records
        "withdrawals": [],  # list of withdrawal records
        "code_index": {},   # referral_code -> str(tg_id)
        "config": {},       # 管理员在线修改的动态配置
    }


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or (DATA_DIR / "store.json")
        self._lock = asyncio.Lock()
        self._db: dict[str, Any] = _empty_db()

    # ---------- 持久化 ----------
    def load(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        if self._path.exists():
            try:
                self._db = json.loads(self._path.read_text("utf-8"))
            except (json.JSONDecodeError, OSError):
                self._db = _empty_db()
            for key, default in _empty_db().items():
                self._db.setdefault(key, default)
        else:
            self._db = _empty_db()
            self._flush()

    def _flush(self) -> None:
        tmp = self._path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._db, ensure_ascii=False, indent=2), "utf-8")
        os.replace(tmp, self._path)

    # ---------- 用户 ----------
    def _gen_referral_code(self) -> str:
        while True:
            code = "".join(secrets.choice(_ALPHABET) for _ in range(_REF_CODE_LEN))
            if code not in self._db["code_index"]:
                return code

    async def get_or_create_user(
        self,
        tg_id: int,
        username: str | None,
        first_name: str | None,
        referred_by: int | None = None,
    ) -> dict[str, Any]:
        key = str(tg_id)
        async with self._lock:
            user = self._db["users"].get(key)
            if user is None:
                code = self._gen_referral_code()
                # 不允许自己邀请自己；推荐人必须已存在
                ref = referred_by
                if ref is not None and (ref == tg_id or str(ref) not in self._db["users"]):
                    ref = None
                user = {
                    "id": tg_id,
                    "username": username or "",
                    "first_name": first_name or "",
                    "referral_code": code,
                    "referred_by": ref,
                    "balance": 0.0,            # 可提现金额
                    "total_rebate": 0.0,       # 累计返利
                    "paid_count": 0,           # 本人付费成功次数
                    "invite_count": 0,         # 邀请总人数
                    "joined": False,           # 是否已发放过进群链接
                    "created_at": _now_iso(),
                }
                self._db["users"][key] = user
                self._db["code_index"][code] = key
                if ref is not None:
                    self._db["users"][str(ref)]["invite_count"] += 1
                self._flush()
                result = dict(user)
                result["is_new"] = True
                return result
            else:
                changed = False
                if username and user.get("username") != username:
                    user["username"] = username
                    changed = True
                if first_name and user.get("first_name") != first_name:
                    user["first_name"] = first_name
                    changed = True
                if changed:
                    self._flush()
                result = dict(user)
                result["is_new"] = False
                return result

    def get_user(self, tg_id: int) -> dict[str, Any] | None:
        u = self._db["users"].get(str(tg_id))
        return dict(u) if u else None

    def user_id_by_code(self, code: str) -> int | None:
        key = self._db["code_index"].get(code)
        return int(key) if key else None

    # ---------- 订单 ----------
    async def create_order(self, order: dict[str, Any]) -> None:
        async with self._lock:
            self._db["orders"][order["order_no"]] = order
            self._flush()

    def get_order(self, order_no: str) -> dict[str, Any] | None:
        o = self._db["orders"].get(order_no)
        return dict(o) if o else None

    async def set_order_status(
        self, order_no: str, status: str, paid_at: str | None = None
    ) -> dict[str, Any] | None:
        async with self._lock:
            order = self._db["orders"].get(order_no)
            if order is None:
                return None
            order["status"] = status
            if paid_at is not None:
                order["paid_at"] = paid_at
            self._flush()
            return dict(order)

    def pending_orders(self) -> list[dict[str, Any]]:
        return [dict(o) for o in self._db["orders"].values() if o["status"] == "pending"]

    def get_user_pending_order(self, user_id: int) -> dict[str, Any] | None:
        """获取用户当前未过期的 pending 订单（防重复下单）。"""
        now = datetime.now(timezone.utc)
        for o in self._db["orders"].values():
            if o["user_id"] == user_id and o["status"] == "pending":
                try:
                    expires = datetime.fromisoformat(o["expires_at"])
                    if now < expires:
                        return dict(o)
                except (KeyError, ValueError):
                    continue
        return None

    def total_paid_count(self) -> int:
        """已付费成功的订单总数（含已交付，用于阶梯定价）。"""
        return sum(
            1 for o in self._db["orders"].values()
            if o["status"] in ("paid", "delivered")
        )

    async def mark_delivered(self, order_no: str) -> None:
        """标记订单为已交付（管理员确认后）。"""
        async with self._lock:
            order = self._db["orders"].get(order_no)
            if order:
                order["status"] = "delivered"
                order["delivered"] = True
                self._flush()

    # ---------- 标记付款 ----------
    async def mark_order_paid(self, order_no: str) -> dict[str, Any]:
        """仅标记订单为已付费（不记返利）。返回 {already: bool}。"""
        async with self._lock:
            order = self._db["orders"].get(order_no)
            if order is None:
                return {"already": False}
            if order["status"] in ("paid", "delivered"):
                return {"already": True}
            order["status"] = "paid"
            order["paid_at"] = _now_iso()
            self._flush()
            return {"already": False}

    # ---------- 结算（管理员确认后）----------
    async def settle_paid_order(
        self, order_no: str, rebate_per_paid: float
    ) -> dict[str, Any]:
        """把订单标记为已付费，累加本人付费次数，给推荐人记返利。

        返回 dict：{order, payer, referrer(可能为 None), rebate_credited}
        幂等：若订单已是 paid，直接返回不重复记账。
        """
        async with self._lock:
            order = self._db["orders"].get(order_no)
            result: dict[str, Any] = {
                "order": None,
                "payer": None,
                "referrer": None,
                "rebate_credited": 0.0,
                "already": False,
            }
            if order is None:
                return result
            if order["status"] == "paid":
                result["order"] = dict(order)
                result["already"] = True
                return result

            order["status"] = "paid"
            order["paid_at"] = _now_iso()
            result["order"] = dict(order)

            payer = self._db["users"].get(str(order["user_id"]))
            if payer is not None:
                payer["paid_count"] += 1
                result["payer"] = dict(payer)
                ref_id = payer.get("referred_by")
                if ref_id is not None:
                    referrer = self._db["users"].get(str(ref_id))
                    if referrer is not None:
                        referrer["balance"] += rebate_per_paid
                        referrer["total_rebate"] += rebate_per_paid
                        self._db["rebates"].append(
                            {
                                "to_user": referrer["id"],
                                "from_user": payer["id"],
                                "amount": rebate_per_paid,
                                "order_no": order_no,
                                "created_at": _now_iso(),
                            }
                        )
                        result["referrer"] = dict(referrer)
                        result["rebate_credited"] = rebate_per_paid
            self._flush()
            return result

    # ---------- 记录查询 ----------
    def invites_of(self, tg_id: int) -> list[dict[str, Any]]:
        return [
            dict(u)
            for u in self._db["users"].values()
            if u.get("referred_by") == tg_id
        ]

    def rebates_of(self, tg_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self._db["rebates"] if r["to_user"] == tg_id]

    def ranking(self, top: int = 20) -> list[dict[str, Any]]:
        users = [
            u for u in self._db["users"].values()
            if u["paid_count"] > 0 or u["invite_count"] > 0
        ]
        users.sort(key=lambda u: (u["paid_count"], u["invite_count"]), reverse=True)
        return [dict(u) for u in users[:top]]

    # ---------- 动态配置 ----------
    def get_config(self, key: str, default: Any = None) -> Any:
        return self._db["config"].get(key, default)

    async def set_config(self, key: str, value: Any) -> None:
        async with self._lock:
            self._db["config"][key] = value
            self._flush()

    # ---------- 计数管理 ----------
    async def reset_paid_count(self) -> int:
        """重置所有订单的 paid 状态为 test_paid（不计入阶梯），返回受影响数量。"""
        async with self._lock:
            count = 0
            for order in self._db["orders"].values():
                if order["status"] == "paid":
                    order["status"] = "test_paid"
                    count += 1
            if count:
                self._flush()
            return count


def new_order_no() -> str:
    """订单号格式：YYYYMMDD + 微秒时间戳。

    例：20260602 + 1780352850896752
    """
    date = datetime.now(timezone.utc).astimezone().strftime("%Y%m%d")
    micros = int(time.time() * 1_000_000)
    return f"{date}{micros}"


store = Store()
