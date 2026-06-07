"""所有键盘：底部常驻主菜单 + 各场景内联键盘。"""
from __future__ import annotations

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot import texts


def main_menu() -> ReplyKeyboardMarkup:
    """底部 2×2 常驻菜单。"""
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(texts.BTN_JOIN), KeyboardButton(texts.BTN_PROMOTE)],
            [KeyboardButton(texts.BTN_RANK), KeyboardButton(texts.BTN_SUPPORT)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def order_keyboard(pay_url: str, order_no: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("前往Okpay支付", url=pay_url)],
            [InlineKeyboardButton("取消", callback_data=f"order:cancel:{order_no}")],
        ]
    )


def promote_keyboard(share_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("分享链接", url=share_url)],
            [
                InlineKeyboardButton("📊 邀请记录", callback_data="promote:invites"),
                InlineKeyboardButton("📈 返利记录", callback_data="promote:rebates"),
            ],
        ]
    )


def support_keyboard(support_url: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("👨‍💼 联系客服", url=support_url)],
            [InlineKeyboardButton("❌ 取消", callback_data="support:cancel")],
        ]
    )
