"""进群链接：调用 Bot API 为目标群生成一次性邀请链接。

要求机器人是目标群管理员且具备「邀请用户（管理邀请链接）」权限。
"""
from __future__ import annotations

import logging
import time

from telegram import Bot
from telegram.error import TelegramError

from config import settings

log = logging.getLogger(__name__)


async def create_one_time_invite(bot: Bot, for_user_id: int) -> str | None:
    """生成成员上限为 1 的一次性邀请链接。

    member_limit=1 表示链接只能被一个人使用，达成「一次性」效果。
    """
    if not settings.target_group_id:
        log.error("未配置 TARGET_GROUP_ID，无法生成进群链接")
        return None
    try:
        link = await bot.create_chat_invite_link(
            chat_id=settings.target_group_id,
            name=f"pay-{for_user_id}-{int(time.time())}"[:32],
            member_limit=1,
        )
        return link.invite_link
    except TelegramError as exc:
        log.error("生成进群链接失败（检查机器人是否为群管理员）：%s", exc)
        return None
