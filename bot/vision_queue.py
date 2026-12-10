# -*- coding: utf-8 -*-
"""עיבוד תמונות ברקע — תשובה מיידית ואז שער + חילוץ בגוגל (bot/vision_gemini.py)."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from telegram.ext import ContextTypes

from bot.config import (
    VISION_ASYNC_ACK_TEXT,
    VISION_GLOBAL_CONCURRENCY,
)
from bot.draft_keyboard import DRAFT_INSTRUCTION_TEXT
from bot.draft_preview import send_draft_preview
from bot.gemini_chat import friendly_gemini_error
from bot.draft_session import (
    set_draft_pending,
    store_extracted_exercise,
)
from bot.vision import (
    format_vision_extract_only_reply,
    package_extraction_response,
)
from bot.vision_gemini import analyze_exercise_image_gemini

log = logging.getLogger("beam_telegram_bot")

_chat_locks: dict[int, asyncio.Lock] = {}
_pending_ack_by_chat: dict[int, int] = {}
_global_vision_sem: asyncio.Semaphore | None = None


def _vision_global_sem() -> asyncio.Semaphore:
    global _global_vision_sem
    if _global_vision_sem is None:
        n = max(1, int(VISION_GLOBAL_CONCURRENCY))
        _global_vision_sem = asyncio.Semaphore(n)
        log.info("Vision global concurrency limit: %s", n)
    return _global_vision_sem


def _chat_lock(chat_id: int) -> asyncio.Lock:
    lock = _chat_locks.get(chat_id)
    if lock is None:
        lock = asyncio.Lock()
        _chat_locks[chat_id] = lock
    return lock


async def typing_while_waiting(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    stop: asyncio.Event,
) -> None:
    while not stop.is_set():
        try:
            await context.bot.send_chat_action(chat_id=chat_id, action="typing")
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=4.0)
        except asyncio.TimeoutError:
            continue


@dataclass
class VisionJobResult:
    use_draft: bool = False
    extracted: dict | None = None
    reply: str | None = None


async def run_vision_extract(
    chat_id: int,
    image_bytes: bytes,
    mime_type: str,
) -> VisionJobResult:
    async with _vision_global_sem():
        return await _run_vision_extract_inner(chat_id, image_bytes, mime_type)


async def _run_vision_extract_inner(
    chat_id: int,
    image_bytes: bytes,
    mime_type: str,
) -> VisionJobResult:
    """שער גוגל -> חילוץ גוגל. כשל גוגל מוצג למשתמש (אין גיבוי); טיוטה תמיד — אין חישוב לפני אישור."""
    outcome = await asyncio.to_thread(analyze_exercise_image_gemini, image_bytes, mime_type)
    log.info("Gemini two-stage chat %s status=%s", chat_id, outcome.status)
    if outcome.extracted is None:
        return VisionJobResult(reply=outcome.message)
    store_extracted_exercise(chat_id, outcome.extracted)
    set_draft_pending(chat_id, outcome.extracted, DRAFT_INSTRUCTION_TEXT)
    return VisionJobResult(use_draft=True, extracted=outcome.extracted, reply=outcome.message)


async def send_draft_to_chat(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    extracted: dict,
) -> None:
    ok = await send_draft_preview(context, chat_id, extracted)
    if ok:
        return
    # Fallback: טקסט הסבר בלי שרטוט אם הרינדור נכשל
    from bot.draft_keyboard import DRAFT_INSTRUCTION_TEXT, build_draft_approve_keyboard

    text = DRAFT_INSTRUCTION_TEXT
    keyboard = build_draft_approve_keyboard()
    sent = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
    )
    set_draft_pending(
        chat_id,
        extracted,
        text,
        message_id=sent.message_id,
        clear_edit=True,
    )
    from bot.draft_session import register_draft_cleanup_id

    register_draft_cleanup_id(chat_id, sent.message_id)


async def _deliver_result(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    result: VisionJobResult,
) -> None:
    await dismiss_vision_ack(context, chat_id)
    if result.use_draft and result.extracted is not None:
        if result.reply:
            ready_msg = await context.bot.send_message(chat_id=chat_id, text=result.reply)
            from bot.draft_session import register_draft_cleanup_id

            register_draft_cleanup_id(chat_id, ready_msg.message_id)
        await send_draft_to_chat(context, chat_id, result.extracted)
        return
    reply = result.reply or "לא הצלחתי לעבד את התמונה."
    if len(reply) > 4000:
        reply = reply[:3997] + "..."
    await context.bot.send_message(chat_id=chat_id, text=reply)


async def process_vision_job(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    image_bytes: bytes,
    mime_type: str,
) -> None:
    async with _chat_lock(chat_id):
        stop_typing = asyncio.Event()
        typing_task = asyncio.create_task(
            typing_while_waiting(context, chat_id, stop_typing)
        )
        extracted_partial: dict | None = None
        try:
            result = await run_vision_extract(chat_id, image_bytes, mime_type)
            extracted_partial = result.extracted
            await _deliver_result(context, chat_id, result=result)
        except Exception as exc:
            log.warning("Vision extract failed (async) chat %s: %s", chat_id, exc)
            await dismiss_vision_ack(context, chat_id)
            if extracted_partial is not None:
                extracted_partial = package_extraction_response(
                    extracted_partial,
                    partial=True,
                    validation_issues=[str(exc)],
                )
                reply = format_vision_extract_only_reply(extracted_partial)
            else:
                reply = (
                    f"לא הצלחתי לקרוא את התמונה.\n({friendly_gemini_error(exc)})\n\n"
                    "טיפים:\n"
                    "• שלח כקובץ לאיכות טובה יותר\n"
                    "• ודא שכל המספרים, החצים והסמכים בתוך המסגרת\n"
                    "• נסה שוב בעוד דקה"
                )
            await context.bot.send_message(chat_id=chat_id, text=reply)
        finally:
            stop_typing.set()
            typing_task.cancel()


def schedule_vision_job(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    image_bytes: bytes,
    mime_type: str,
) -> None:
    task = asyncio.create_task(
        process_vision_job(context, chat_id, image_bytes, mime_type),
        name=f"vision-{chat_id}",
    )

    def _done(t: asyncio.Task) -> None:
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            log.exception("Vision background task failed chat %s", chat_id, exc_info=exc)

    task.add_done_callback(_done)


async def dismiss_vision_ack(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    """מוחק את הודעת 'קיבלתי, מעבד...' לפני שליחת התוצאה."""
    msg_id = _pending_ack_by_chat.pop(chat_id, None)
    if msg_id is None:
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
    except Exception as exc:
        log.debug("Vision ack delete skipped chat %s: %s", chat_id, exc)


async def send_vision_ack(message) -> None:
    sent = await message.reply_text(VISION_ASYNC_ACK_TEXT)
    _pending_ack_by_chat[message.chat_id] = sent.message_id
