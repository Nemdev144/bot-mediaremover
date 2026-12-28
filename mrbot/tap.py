"""Trả lời một lần bấm nút."""

from telegram.error import BadRequest


async def answer(query, *args, **kw):
    """Nút bấm lúc bot đang khởi động lại thì Telegram báo đã quá hạn: bỏ qua lỗi đó để việc của nút vẫn làm trọn."""
    try:
        await query.answer(*args, **kw)
    except BadRequest:
        pass
