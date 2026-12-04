# -*- coding: utf-8 -*-
"""Handlers טלגרם — מימוש מרוכז; חבילת ``bot.handlers`` מייצאת מכאן."""
from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import math
import shutil
import tempfile
import time
from pathlib import Path

from telegram import (
    ForceReply,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    KeyboardButton,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.error import BadRequest, TimedOut
from telegram.ext import ContextTypes

from bot.config import (
    ADMIN_CHAT_ID,
    ADMIN_USER_IDS,
    BOT_DISPLAY_NAME,
    BOT_UI_VERSION,
    COUPON_ACCESS_ENABLED,
    DRAFT_APPROVAL_MODE,
    IMAGE_ONLY_TEXT_REPLY,
    VISION_ASYNC_ENABLED,
    get_admin_user_ids,
    is_admin_user,
)
from bot.access import (
    ImageAccessResult,
    ImageAccessStatus,
    check_guide_access,
    check_practice_feature_access,
    check_solution_entry_access,
    consume_guide_slot,
    consume_practice_slot,
    consume_solve_slot,
    coupon_prompt_text_hebrew,
    ensure_user_first_seen,
    has_intro_access,
    image_access_reply_hebrew,
    intro_access_blocked_hebrew,
    is_user_first_seen,
    looks_like_coupon_code,
    quota_status_for_user,
    RedeemStatus,
    redeem_coupon,
    redeem_reply_hebrew,
)

from bot.purchase import (
    build_payment_keyboard,
    build_purchase_menu_keyboard,
    get_package,
    parse_buy_callback,
    payment_instructions_hebrew,
    purchase_menu_intro_hebrew,
)


from bot.formulas import (
    build_formulas_locked_keyboard,
    build_formulas_menu_keyboard,
    build_topic_followup_keyboard,
    formulas_locked_reply_hebrew,
    formulas_menu_intro_hebrew,
    get_topic,
    parse_formula_callback,
    topic_image_caption_hebrew,
    topic_pending_caption_hebrew,
)
try:
    from intro import (
        build_how_to_solve_keyboard,
        build_how_to_solve_step_keyboard,
        build_how_to_solve_finish_keyboard,
        build_inclined_load_keyboard,
        build_opening_keyboard,
        intro_topic_body_hebrew,
        opening_message_hebrew,
        parse_intro_callback,
    )

    INTRO_AVAILABLE = True
except Exception as exc:
    log.warning("Failed to import intro module (INTRO_AVAILABLE=False): %s", exc)
    INTRO_AVAILABLE = False
    build_how_to_solve_keyboard = None  # type: ignore[assignment]
    build_how_to_solve_step_keyboard = None  # type: ignore[assignment]
    build_how_to_solve_finish_keyboard = None  # type: ignore[assignment]
    build_inclined_load_keyboard = None  # type: ignore[assignment]
    build_opening_keyboard = None  # type: ignore[assignment]
    intro_topic_body_hebrew = None  # type: ignore[assignment]
    opening_message_hebrew = None  # type: ignore[assignment]
    parse_intro_callback = None  # type: ignore[assignment]


from bot.draft_editor import (
    apply_field_edit,
    approve_and_solve,
    handle_draft_text,
    is_approval_message,
    persist_draft,
)
from bot.draft_keyboard import (
    DRAFT_INSTRUCTION_TEXT,
    build_add_load_wizard_dir_keyboard,
    build_add_load_wizard_type_keyboard,
    build_draft_approve_keyboard,
    build_draft_keyboard,
    build_load_dir_prompt_keyboard,
    draft_display_text,
    edit_prompt,
    parse_draft_callback,
)
from bot.draft_format import _inclined_mag
from bot.draft_preview import (
    refresh_draft_after_correction,
    send_draft_preview,
    wipe_draft_conversation,
)
from bot.notebook_render import (
    render_notebook_exercise_png_temp,
    render_notebook_png_temp,
)
from bot.gemini_chat import friendly_gemini_error
from bot.solve_mode import (
    build_bank_solve_mode_keyboard,
    parse_bank_mode_action,
    parse_menu_mode_action,
    select_solve_mode,
)
from bot.how_to_solve_guide import (
    HOW_TO_SOLVE_COPY_TEXT as _HOW_TO_SOLVE_COPY_TEXT,
    clear_how_to_solve_state as _clear_how_to_solve_state,
    has_active_how_to_solve,
    send_how_to_solve_opening,
)
from personal_assistant.runtime import (
    deliver_after_draft_approve,
    handle_assistant_action,
    has_active_assistant_progress,
    parse_assistant_callback,
)
from bot.solution_check import solve_extracted_beam
from bot.solution_session import (
    SolveMode,
    append_formulas_chat_message_id,
    append_practice_chat_message_id,
    begin_formulas_chat_trail,
    begin_image_session,
    begin_practice_chat_trail,
    clear_assistant_prev_stack,
    clear_exercise_image_message_id,
    clear_pending_bank_exercise,
    consume_pending_bank_exercise,
    consume_pending_solve_mode,
    discard_formulas_chat_trail,
    discard_practice_chat_trail,
    end_practice_session,
    get_chat_anchor_message_id,
    get_exercise_image_message_id,
    get_solution_session,
    has_formulas_chat_trail,
    has_practice_chat_trail,
    pop_assistant_message_ids,
    pop_formulas_chat_message_ids,
    pop_practice_chat_message_ids,
    reset_user_session,
    set_chat_anchor_message_id,
    set_pending_bank_exercise,
    set_pending_bank_submission_image,
)
from bot.images import TempImageFile, prepare_image_for_vision, save_message_image_to_temp
from bot.system_prompt import reload_system_instruction_if_changed
from bot.draft_session import (
    get_draft_cleanup_message_ids,
    get_draft_error_message_id,
    get_draft_edit,
    get_draft_edit_prompt_id,
    get_draft_menu_view,
    get_draft_message_ref,
    get_draft_type_picker_idx,
    get_stored_vision_extracted,
    is_draft_pending,
    register_draft_cleanup_id,
    set_draft_error_message_id,
    set_draft_edit,
    set_draft_edit_prompt_id,
    set_draft_menu_view,
    set_draft_pending,
    set_draft_source_user_message_id,
    set_draft_type_picker_idx,
    get_add_load_wizard_state,
    set_add_load_wizard_state,
    pop_draft_cleanup_ids,
)
from bot.vision import (
    finalize_beam_extraction,
    format_vision_extract_only_reply,
    package_extraction_response,
)
from bot.vision_queue import (
    run_vision_extract,
    schedule_vision_job,
    send_vision_ack,
    typing_while_waiting,
)

log = logging.getLogger("beam_telegram_bot")

_TEXT_UNHANDLED = (
    "שלח תמונה של תרגיל, או כתוב מה לתקן בטיוטה הפעילה."
)

_IMAGE_DEDUP_SEC = 120.0
_recent_image_keys: dict[tuple[int, int], float] = {}
_bug_report_prompt_chats: set[int] = set()
_bug_report_message_ids: dict[int, list[int]] = {}
_coupon_prompt_chats: set[int] = set()


async def cmd_coupon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    chat_id = telegram_chat_id(update)
    _coupon_prompt_chats.add(chat_id)
    await _reply_text_safe(
        update.message,
        coupon_prompt_text_hebrew(),
        reply_markup=ForceReply(selective=True),
    )


async def cmd_profile(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    text = update.message.text.strip()
    cmd = text.split()[0]
    if cmd.startswith("/"):
        cmd_name = cmd[1:].split("@")[0].upper()
        for key in profile_command_names():
            if key.upper() == cmd_name:
                chat_id = telegram_chat_id(update)
                user_mid = update.message.message_id
                await _open_named_profile(context, chat_id, key, message_to_delete_id=user_mid)
                return


_BUG_REPORT_FORCE_REPLY = ForceReply(
    selective=True,
    input_field_placeholder="תאר/י את התקלה",
)

_BUG_REPORT_CANCEL = "ביטול"
_PERSISTENT_ASSISTANT_LABEL = "מדריך לפתרון"
# קיצור זמני: שליחת אות B מייצרת תרגיל מהמחולל ושולחת אותו
_GENERATED_EXERCISE_TRIGGER = "B"
_GENERATED_EXERCISE_ID = 0


def _bank_extracted_for_solve(extracted: dict) -> dict:
    """מכין extracted ממאגר/מחולל לפני מדריך/פתרון.

    תרגילי מחולל התרגילים כבר מדויקים — ``finalize_beam_extraction`` (תיקוני vision)
    משחית בהם מיקומי סמכים ומידות. מדלגים עליו כשמסומן במטא.
    """
    data = copy.deepcopy(extracted) if isinstance(extracted, dict) else {}
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    skip = bool(meta.get("skip_vision_normalize")) or meta.get("source") == "exercise_generator"
    if skip:
        return data
    return finalize_beam_extraction(data)
_PERSISTENT_FORMULAS_LABEL = "נוסחאות"
_PERSISTENT_QUOTA_LABEL = "מכסה"
_PERSISTENT_BUY_LABEL = "רכישת חבילה"
_PERSISTENT_BUG_REPORT_LABEL = "דיווח על תקלה"
_PERSISTENT_MAIN_LABEL = "ראשי"
_PERSISTENT_ADMIN_LABEL = "מנהל"
_PERSISTENT_ENGINEER_LABEL = "למהנדס"
_START_INTRO_LABEL = "לימוד בסיס"

_START_SEND_IMAGE_LABEL = "פתרון לתרגיל"
_START_GIVE_EXERCISE_LABEL = "תרגול"
_START_STATICS_LABEL = "סטטיקה"
_START_CENTER_OF_GRAVITY_LABEL = "מרכז כובד"
_START_EXPERIMENT_LABEL = "ניסוי"



def telegram_chat_id(update: Update) -> int:
    chat = update.effective_chat
    if chat is None:
        raise ValueError("אין מזהה צ'אט")
    return int(chat.id)


def telegram_user_id(update: Update) -> int:
    user = update.effective_user
    if user is not None and hasattr(user, "id"):
        try:
            return int(user.id)
        except (TypeError, ValueError):
            pass
    chat = update.effective_chat
    if chat is not None and hasattr(chat, "id"):
        try:
            return int(chat.id)
        except (TypeError, ValueError):
            pass
    return 0


def _track_usage(update: Update, action: str | None = None) -> None:
    uid = telegram_user_id(update)
    if uid <= 0:
        return
    from bot.admin_usage import record_usage, touch_usage

    if action:
        record_usage(uid, action)
    else:
        touch_usage(uid)


def _track_uid(user_id: int | None, action: str) -> None:
    if user_id is None:
        return
    uid = int(user_id)
    if uid <= 0:
        return
    from bot.admin_usage import record_usage

    record_usage(uid, action)


_USAGE_MENU_ACTIONS: dict[str, str] = {
    "main": "main",
    "intro": "intro",
    "formulas": "formulas",
    "give_exercise": "practice",
    "new": "solve",
    "center_of_gravity": "cog",
    "cog_practice": "cog_practice",
    "mode:notebook": "notebook",
    "mode:assistant": "assistant",
    "bank:notebook": "notebook",
    "bank:assistant": "assistant",
}


async def _reply_text_safe(
    message,
    text: str,
    *,
    parse_mode: str = "Markdown",
    reply_markup: object | None = None,
):
    """שולח הודעה; אם Markdown נשבר — fallback לטקסט רגיל. מחזיר את ההודעה שנשלחה."""
    if reply_markup is None:
        user_id = None
        from_user = getattr(message, "from_user", None) or getattr(message, "chat", None)
        if from_user and hasattr(from_user, "id"):
            try:
                user_id = int(from_user.id)
            except (TypeError, ValueError):
                user_id = None
        reply_markup = build_persistent_keyboard(user_id=user_id)
    try:
        return await message.reply_text(
            text, parse_mode=parse_mode, reply_markup=reply_markup
        )
    except BadRequest as exc:
        if "parse entities" not in str(exc).lower():
            raise
        log.warning("Telegram Markdown failed, sending plain text: %s", exc)
        return await message.reply_text(text, reply_markup=reply_markup)

async def _send_text_safe(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    *,
    parse_mode: str = "Markdown",
    reply_markup: object | None = None,
) -> object:
    """שולח הודעה חדשה לצ'אט (לא reply) עם fallback אם Markdown נשבר."""
    if reply_markup is None:
        reply_markup = build_persistent_keyboard(user_id=chat_id)
    try:
        return await context.bot.send_message(
            chat_id=chat_id, text=text, parse_mode=parse_mode, reply_markup=reply_markup
        )
    except BadRequest as exc:
        if "parse entities" not in str(exc).lower():
            raise
        return await context.bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup)



async def _ensure_practice_access(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    user_id: int | None,
) -> bool:
    if user_id is None:
        return True
    access = check_practice_feature_access(int(user_id))
    if access.status == ImageAccessStatus.OK:
        return True
    _track_uid(user_id, "denied")
    await _send_denied_with_purchase(
        context,
        chat_id,
        image_access_reply_hebrew(access),
    )
    return False


async def _send_denied_with_purchase(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    *,
    show_purchase: bool = True,
) -> None:
    """שולח הודעת דחיה; כשנדרשת רכישה — עם כפתורי «רכישת חבילה» ו«ראשי» מתחתיה."""
    markup = build_upgrade_options_keyboard() if show_purchase else None
    await _send_text_safe(context, chat_id, text, reply_markup=markup)


async def _reply_denied_with_purchase(
    message,
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    *,
    show_purchase: bool = True,
) -> None:
    """שולח הודעת דחיה (reply); כשנדרשת רכישה — עם כפתורי «רכישת חבילה» ו«ראשי» מתחתיה."""
    markup = build_upgrade_options_keyboard() if show_purchase else None
    await _reply_text_safe(message, text, reply_markup=markup)


async def _deliver_approved_solve(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    extracted: dict,
    reply: str,
    solved: dict,
    draft_msg_id: int | None,
) -> None:
    """שולח פתרון + מחברת. מחיקת הטיוטה נעשית לפני הקריאה (ב-approve)."""
    has_result = bool((solved or {}).get("result"))
    notebook_path = None
    session = get_solution_session(chat_id)
    track_practice = bool(session is not None and session.from_practice)

    if not has_result and draft_msg_id is not None:
        await _edit_draft_message_safe(
            context,
            chat_id,
            draft_msg_id,
            extracted,
        )

    if reply:
        sent = await _send_text_safe(context, chat_id, reply)
        _track_sent_message(chat_id, sent)
        if not has_result:
            try:
                set_draft_error_message_id(chat_id, int(getattr(sent, "message_id", 0)))
            except Exception:
                pass
        else:
            set_draft_error_message_id(chat_id, None)

    if has_result:
        notebook_path = render_notebook_png_temp(extracted, solved)
        if notebook_path is not None:
            try:
                kb = InlineKeyboardMarkup(
                    [
                        [
                            InlineKeyboardButton("ראשי", callback_data="menu:main"),
                            InlineKeyboardButton("לתרגול", callback_data="menu:give_exercise"),
                        ]
                    ]
                )
                with notebook_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        caption="פתרון מחברת מלא",
                        reply_markup=kb,
                    )
                _track_sent_message(chat_id, sent)
            except Exception as exc:
                log.warning("Failed to send notebook chat=%s: %s", chat_id, exc)

    if notebook_path is not None:
        notebook_path.unlink(missing_ok=True)


async def _wipe_and_reset_to_main(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    *,
    chat_id: int,
    user_id: int | None,
    incoming_mid: int | None,
) -> None:
    await cleanup_practice_chat(context, chat_id)
    await cleanup_formulas_chat(context, chat_id)
    reset_user_session(chat_id)

    if incoming_mid is not None:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=int(incoming_mid))
        except Exception:
            pass
        anchor = get_chat_anchor_message_id(chat_id)
        if anchor is not None:
            start_mid = int(anchor)
            end_mid = int(incoming_mid) - 1
            if end_mid >= start_mid and (end_mid - start_mid) <= 50:
                for mid in range(start_mid, end_mid + 1):
                    try:
                        await context.bot.delete_message(chat_id=chat_id, message_id=mid)
                    except Exception:
                        pass

    keyboard = build_root_keyboard()
    root_msg = await context.bot.send_message(
        chat_id=chat_id,
        text="בחר/י נושא:",
        reply_markup=build_persistent_keyboard(user_id=user_id),
    )
    set_chat_anchor_message_id(chat_id, getattr(root_msg, "message_id", None))
    _track_menu_prompt(chat_id, root_msg)
    await context.bot.send_message(
        chat_id=chat_id,
        text="נושאים לבחירה:",
        reply_markup=keyboard,
    )


async def _delete_choose_topic_prompt(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    keep_message_id: int | None = None,
) -> None:
    """מוחק את «בחר/י נושא:» שנשלחה בלחיצת ראשי, בלי לגעת בהודעה שנלחצה."""
    anchor = get_chat_anchor_message_id(chat_id)
    if anchor is None:
        return
    if keep_message_id is not None and int(anchor) == int(keep_message_id):
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=int(anchor))
    except Exception:
        pass


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    _track_usage(update, "start")
    # מתחיל שעון 24ש' לנוסחאות (first_seen) — תואם להודעת ה-welcome.
    user = update.effective_user
    uid = int(user.id) if user is not None else None
    if user is not None:
        ensure_user_first_seen(int(user.id))
    context.chat_data[_CHAT_UI_VERSION_KEY] = str(BOT_UI_VERSION or "").strip() or "default"
    chat_id = telegram_chat_id(update)
    incoming_mid = getattr(update.message, "message_id", None)
    await _wipe_and_reset_to_main(
        update,
        context,
        chat_id=chat_id,
        user_id=uid,
        incoming_mid=int(incoming_mid) if incoming_mid is not None else None,
    )


def build_start_welcome_text() -> str:
    return (
        "היי, אני שמח שהגעת לכאן. בניתי את הבוט הזה בשביל להכין אותך כמה שיותר טוב מ-0 ללעבור בהצלחה את המבחן של הסמסטר הראשון בסטטיקה, ואני יעשה כל מה שאני יכול בשביל שזה יקרה.\n\n"
        "השימוש בבוט פשוט: יש לך אופציה להבין כל דבר בפני עצמו בלימוד הבסיס, שם אתה תוכל לעבור על מה שאתה רוצה עם תרגולים ספציפיים לדברים ספציפיים ולהבין כל שלב ושלב, יש לך נוסחאות לדברים ספציפיים שאתה יכול לשלוף ולרשום לך או פשוט להסתכל עליהם, אתה יכול ללחוץ בתפריט הראשי על תרגול ולקבל תרגיל מהמערכת שלי ברמה של מבחן ומשם גם לקבל מדריך שיעבור איתך שלב שלב על התרגיל שיצא עד לפתרון או במקום לקבל פשוט את הפתרון המלא. אתה יכול גם חופשי לשלוח לבוט תמונה של תרגיל שאתה עובד עליו ולקבל עליו מדריך לפתרון או את הפתרון.\n\n"
        "בכל בעיה או בקשה אתה יכול ללחוץ בתפרט הקבוע על 'דיווח על תקלה', והדיווח יגיע ישירות אלי.\n\n"
        "תרגילים ולימוד הבסיס פתוחים עבורך בחינם תמיד. בנוסף אתה מקבל 6 פתרונות או 6 מדריכים לפתרון בחינם, בשביל שתוכל להתרשם ולראות איך זה עובד. אם תאהב ותרצה להמשיך לקבל פתרונות ומדריכים, אתה יכול לרכוש חבילה של חודש ב-30 שקלים, או חבילה של 3.5 חודשים ב-80 שקלים.\n\n"
        "מוזמן להתחיל להשתמש, מקווה שזה יעזור לך לעבור את הקורס בראש שקט."
    )


def build_upgrade_options_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("רכישת חבילה", callback_data="buy:menu")],
            [InlineKeyboardButton("ראשי", callback_data="menu:main")],
        ]
    )


def _purchase_cta_markup(access: ImageAccessResult) -> InlineKeyboardMarkup | None:
    return build_upgrade_options_keyboard()


def build_root_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(_START_STATICS_LABEL, callback_data="menu:statics")],
            [
                InlineKeyboardButton(
                    _START_CENTER_OF_GRAVITY_LABEL,
                    callback_data="menu:center_of_gravity",
                )
            ],
            [
                InlineKeyboardButton(
                    _START_EXPERIMENT_LABEL,
                    callback_data="menu:experiment",
                )
            ],
        ]
    )


_REPOS_ROOT = Path(__file__).resolve().parent.parent.parent
_COG_FORMULAS_TABLE = _REPOS_ROOT / "assets" / "formulas" / "center_of_gravity_table.png"

PROFILES_DATA: dict[str, list[str]] = {
    "IPN": [str(_REPOS_ROOT / "assets" / "profiles" / "IPN_1.png")],
    "IPE": [str(_REPOS_ROOT / "assets" / "profiles" / "IPE_1.png")],
    "IPB": [
        str(_REPOS_ROOT / "assets" / "profiles" / "IPB_1.png"),
        str(_REPOS_ROOT / "assets" / "profiles" / "IPB_2.png"),
    ],
    "UPB": [str(_REPOS_ROOT / "assets" / "profiles" / "UPB_1.png")],
    "CHS": [
        str(_REPOS_ROOT / "assets" / "profiles" / "CHS_1.png"),
        str(_REPOS_ROOT / "assets" / "profiles" / "CHS_2.png"),
    ],
}

LPN_TYPES: dict[str, dict[str, object]] = {
    "equal": {
        "label": "שווה שוקיים",
        "ranges": {
            "small": {
                "label": "20×3 עד 90×9",
                "pages": [
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_1.png"),
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_2.png"),
                ],
            },
            "large": {
                "label": "100×8 עד 200×24",
                "pages": [
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_3.png"),
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_4.png"),
                ],
            },
        },
    },
    "unequal": {
        "label": "שוני שוקיים",
        "ranges": {
            "small": {
                "label": "30×20×3 עד 90×60×8",
                "pages": [
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_unequal_1.png"),
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_unequal_2.png"),
                ],
            },
            "large": {
                "label": "100×50×6 עד 200×100×14",
                "pages": [
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_unequal_3.png"),
                    str(_REPOS_ROOT / "assets" / "profiles" / "LPN_unequal_4.png"),
                ],
            },
        },
    },
}

PROFILE_RANGE_MENUS: dict[str, dict[str, dict[str, object]]] = {
    "LPN": LPN_TYPES,
}

RHS_TYPES: dict[str, dict[str, object]] = {
    "rect": {
        "label": "מלבני",
        "pages": [
            str(_REPOS_ROOT / "assets" / "profiles" / "RHS_1.png"),
            str(_REPOS_ROOT / "assets" / "profiles" / "RHS_2.png"),
        ],
    },
    "square": {
        "label": "ריבועי",
        "pages": [
            str(_REPOS_ROOT / "assets" / "profiles" / "RHS_square_1.png"),
            str(_REPOS_ROOT / "assets" / "profiles" / "RHS_square_2.png"),
        ],
    },
}

PROFILE_CHOICE_MENUS: dict[str, dict[str, dict[str, object]]] = {
    "RHS": RHS_TYPES,
}


def profile_command_names() -> list[str]:
    return [*PROFILES_DATA.keys(), *PROFILE_RANGE_MENUS.keys(), *PROFILE_CHOICE_MENUS.keys()]


PROFILE_MENU_LABELS: dict[str, str] = {
    "CHS": "צינור עגול",
}


def build_cog_formulas_keyboard(
    back_callback: str = "menu:cog_formulas_back",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("חזור", callback_data=back_callback)]]
    )


def build_cog_practice_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("נוסחא", callback_data="menu:cog_practice_formula")],
            [InlineKeyboardButton("פרופילים", callback_data="menu:cog_practice_profiles")],
            [InlineKeyboardButton("פתרון", callback_data="menu:cog_practice_solution")],
            [InlineKeyboardButton("חזור", callback_data="menu:cog_practice_back")],
        ]
    )


def build_center_of_gravity_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("נוסחאות", callback_data="menu:cog_formulas")],
            [InlineKeyboardButton("תרגול", callback_data="menu:cog_practice")],
            [InlineKeyboardButton("פרופילים", callback_data="menu:cog_profiles")],
            [InlineKeyboardButton("חזור", callback_data="menu:root")],
        ]
    )


def build_profiles_menu_text() -> str:
    lines = ["פרופילים:"]
    for name in profile_command_names():
        extra = PROFILE_MENU_LABELS.get(name)
        if extra:
            lines.append(f"/{name} - {extra}")
        else:
            lines.append(f"/{name}")
    return "\n".join(lines)


def build_profiles_menu_keyboard(
    back_callback: str = "menu:center_of_gravity",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("חזור", callback_data=back_callback)]]
    )


def build_profile_view_keyboard(
    back_callback: str = "menu:cog_profiles_back",
) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("חזור", callback_data=back_callback)],
        ]
    )


def build_lpn_type_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(str(data["label"]), callback_data=f"menu:cog_lpn_type:{type_id}")]
        for type_id, data in LPN_TYPES.items()
    ]
    rows.append([InlineKeyboardButton("חזור", callback_data="menu:cog_profiles_back")])
    return InlineKeyboardMarkup(rows)


def build_lpn_range_keyboard(type_id: str) -> InlineKeyboardMarkup:
    type_data = LPN_TYPES.get(type_id)
    ranges = type_data.get("ranges") if isinstance(type_data, dict) else {}
    if not isinstance(ranges, dict):
        ranges = {}
    rows = [
        [InlineKeyboardButton(str(data["label"]), callback_data=f"menu:cog_lpn_range:{type_id}:{range_id}")]
        for range_id, data in ranges.items()
        if isinstance(data, dict)
    ]
    rows.append([InlineKeyboardButton("חזור", callback_data="menu:cog_lpn_types")])
    return InlineKeyboardMarkup(rows)


def build_rhs_type_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(str(data["label"]), callback_data=f"menu:cog_rhs_type:{type_id}")]
        for type_id, data in RHS_TYPES.items()
    ]
    rows.append([InlineKeyboardButton("חזור", callback_data="menu:cog_profiles_back")])
    return InlineKeyboardMarkup(rows)


def build_start_keyboard(
    user_id: int | None = None,
    is_admin: bool | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if INTRO_AVAILABLE:
        rows.append(
            [InlineKeyboardButton(_START_INTRO_LABEL, callback_data="menu:intro")]
        )
    rows.extend(
        [
            [InlineKeyboardButton(_START_SEND_IMAGE_LABEL, callback_data="menu:new")],
            [
                InlineKeyboardButton(
                    _START_GIVE_EXERCISE_LABEL, callback_data="menu:give_exercise"
                )
            ],
            [
                InlineKeyboardButton(
                    _PERSISTENT_FORMULAS_LABEL, callback_data="menu:formulas"
                )
            ],
        ]
    )
    rows.append(
        [InlineKeyboardButton("« חזרה", callback_data="menu:root")]
    )
    return InlineKeyboardMarkup(rows)







def build_persistent_keyboard(
    user_id: int | None = None,
    is_admin: bool | None = None,
) -> ReplyKeyboardMarkup:
    if is_admin is None and user_id is not None:
        is_admin = is_admin_user(user_id)
    if is_admin:
        rows = [
            [KeyboardButton(_PERSISTENT_MAIN_LABEL), KeyboardButton(_PERSISTENT_ADMIN_LABEL)],
            [KeyboardButton(_PERSISTENT_BUG_REPORT_LABEL), KeyboardButton(_PERSISTENT_BUY_LABEL)],
        ]
    else:
        rows = [
            [KeyboardButton(_PERSISTENT_MAIN_LABEL)],
            [KeyboardButton(_PERSISTENT_BUG_REPORT_LABEL), KeyboardButton(_PERSISTENT_BUY_LABEL)],
        ]
    return ReplyKeyboardMarkup(
        rows,
        is_persistent=True,
        resize_keyboard=True,
        one_time_keyboard=False,
    )


_CHAT_UI_VERSION_KEY = "bot_ui_version"
_CHAT_UI_VERSION_NOTICE_MSG_ID_KEY = "bot_ui_version_notice_msg_id"


async def sync_chat_ui_to_current_version(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """אחרי דיפלוי — בהודעה הראשונה מרענן מקלדת/תפריט כדי לא להישאר על גרסה ישנה."""
    _track_usage(update)
    notice_msg_id = context.chat_data.pop(_CHAT_UI_VERSION_NOTICE_MSG_ID_KEY, None)
    if notice_msg_id and update.effective_chat:
        try:
            await context.bot.delete_message(
                chat_id=update.effective_chat.id,
                message_id=notice_msg_id,
            )
        except Exception as exc:
            log.debug("UI sync notice message deletion failed chat=%s: %s", update.effective_chat.id, exc)

    message = update.message
    if message is None:
        return
    user = update.effective_user
    uid = None
    if user:
        uid = int(user.id)
        username = getattr(user, "username", None)
        ensure_user_first_seen(uid, username=username)

    current = str(BOT_UI_VERSION or "").strip() or "default"
    if context.chat_data.get(_CHAT_UI_VERSION_KEY) == current:
        return
    context.chat_data[_CHAT_UI_VERSION_KEY] = current

    # /start כבר שולח את המקלדת העדכנית — רק מסמנים גרסה.
    text = (message.text or "").strip()
    if text.startswith("/start") or text.startswith("/help"):
        return

    try:
        sent_msg = await message.reply_text(
            "הבוט עודכן אצלך לגרסה העדכנית.",
            reply_markup=build_persistent_keyboard(user_id=uid),
        )
        if sent_msg and hasattr(sent_msg, "message_id"):
            context.chat_data[_CHAT_UI_VERSION_NOTICE_MSG_ID_KEY] = sent_msg.message_id
    except BadRequest as exc:
        log.warning("UI sync reply failed chat=%s: %s", telegram_chat_id(update), exc)


async def cmd_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """מעבר למערכת ניהול אדמין — רק המקלדת התחתונה, בלי הודעה בצ'אט."""
    if not update.message and not update.callback_query:
        return
    uid = telegram_user_id(update)
    if not is_admin_user(uid):
        if update.callback_query:
            await update.callback_query.answer("גישה נדחתה.", show_alert=True)
        elif update.message:
            await update.message.reply_text("גישה נדחתה.")
        return
    from bot.admin_bot import build_admin_persistent_reply_keyboard

    keyboard = build_admin_persistent_reply_keyboard()
    # טלגרם מחליף מקלדת רק דרך הודעה. בטלפון מחיקת ההודעה סוגרת את התפריט,
    # לכן ההודעה נשארת — בלי טקסט קריא.
    if update.message:
        await update.message.reply_text("\u2060", reply_markup=keyboard)
    else:
        await context.bot.send_message(
            chat_id=telegram_chat_id(update),
            text="\u2060",
            reply_markup=keyboard,
        )



async def cmd_engineer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """חזרה למערכת הראשית של המהנדס."""
    if not update.message:
        return
    context.user_data.pop("admin_awaiting_custom_qty", None)
    await cmd_start(update, context)


def build_bug_report_cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [[KeyboardButton(_BUG_REPORT_CANCEL)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def _bug_report_admin_text(
    *,
    user_id: int,
    chat_id: int,
    username: str | None,
    first_name: str | None,
    report_text: str,
) -> str:
    uname = f"@{username}" if username else "—"
    name = first_name or "—"
    body = (report_text or "").strip()
    return (
        "דיווח תקלה חדש\n"
        f"משתמש: {name} ({uname})\n"
        f"user_id: {user_id}\n"
        f"chat_id: {chat_id}\n"
        "────────────\n"
        f"{body}"
    )


async def _forward_bug_report_via_admin_bot(
    text: str,
    *,
    fallback_bot=None,
) -> bool:
    """שולח דיווח לכל מנהלי המערכת ישירות דרך הבוט הראשי."""
    admin_ids = ADMIN_USER_IDS if ADMIN_USER_IDS else get_admin_user_ids()
    sent_any = False

    # 1. שליחה ישירה דרך הבוט הראשי לכל מנהל בצ'אט הישיר שלו עם הבוט
    if fallback_bot is not None and admin_ids:
        for admin_id in sorted(admin_ids):
            try:
                await fallback_bot.send_message(chat_id=admin_id, text=text)
                sent_any = True
            except Exception as exc:
                log.warning("Main bot bug report failed to admin_id=%s: %s", admin_id, exc)

    # 2. Fallback ל־ADMIN_CHAT_ID במידת הצורך
    if not sent_any and fallback_bot is not None and ADMIN_CHAT_ID:
        try:
            await fallback_bot.send_message(chat_id=ADMIN_CHAT_ID, text=text)
            sent_any = True
        except Exception as exc:
            log.warning("Fallback bug report to ADMIN_CHAT_ID failed: %s", exc)

    return sent_any




async def _cleanup_bug_report_messages(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> None:
    """מוחק את כל הודעות שיחת הדיווח שהצטברו בצ'אט."""
    mids = _bug_report_message_ids.pop(chat_id, [])
    for mid in mids:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            pass


async def _prompt_bug_report(message) -> None:
    chat_id = int(message.chat_id)
    _bug_report_prompt_chats.add(chat_id)
    _bug_report_message_ids[chat_id] = []
    if getattr(message, "message_id", None):
        _bug_report_message_ids[chat_id].append(int(message.message_id))
    sent = await message.reply_text(
        "נתקלת בתקלה? או שיש לך בקשה להוסיף?\n"
        "מוזמן/ת לרשום במילים שלך את הבעיה:",
        reply_markup=build_bug_report_cancel_keyboard(),
    )
    if sent and getattr(sent, "message_id", None):
        _bug_report_message_ids[chat_id].append(int(sent.message_id))


async def _send_content_locked(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    message=None,
    edit_message=None,
) -> None:
    """נעילת נוסחאות/תרגול."""
    text = formulas_locked_reply_hebrew()
    keyboard = build_formulas_locked_keyboard()
    try:
        if edit_message is not None:
            await edit_message.edit_text(
                text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
            return
        if message is not None:
            await message.reply_text(
                text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        else:
            await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
    except BadRequest:
        if edit_message is not None:
            try:
                await edit_message.edit_text(text, reply_markup=keyboard)
                return
            except BadRequest:
                pass
        if message is not None:
            await message.reply_text(text, reply_markup=keyboard)
        else:
            await context.bot.send_message(
                chat_id=chat_id, text=text, reply_markup=keyboard
            )


# תאימות לשם הישן
_send_formulas_locked = _send_content_locked


async def _send_formulas_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    user_id: int | None = None,
    message=None,
    edit_message=None,
) -> None:
    """מציג תפריט נוסחאות — פתוח תמיד."""
    _ = user_id

    if not has_formulas_chat_trail(chat_id):
        begin_formulas_chat_trail(chat_id)

    text = formulas_menu_intro_hebrew()
    keyboard = build_formulas_menu_keyboard()
    sent = None
    try:
        if edit_message is not None:
            sent = await edit_message.edit_text(
                text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        elif message is not None:
            sent = await message.reply_text(
                text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        else:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
    except BadRequest:
        if edit_message is not None:
            try:
                sent = await edit_message.edit_text(text, reply_markup=keyboard)
            except BadRequest:
                sent = None
        elif message is not None:
            sent = await message.reply_text(text, reply_markup=keyboard)
        else:
            sent = await context.bot.send_message(
                chat_id=chat_id, text=text, reply_markup=keyboard
            )
    if sent is None and edit_message is not None:
        try:
            await edit_message.delete()
        except Exception:
            pass
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
        )
    append_formulas_chat_message_id(
        chat_id,
        _safe_message_id(sent) or _safe_message_id(edit_message),
    )



def _message_has_photo(message) -> bool:
    if message is None:
        return False
    photo = getattr(message, "photo", None)
    return isinstance(photo, (tuple, list)) and len(photo) > 0


def _safe_message_id(message) -> int | None:
    if message is None:
        return None
    try:
        mid = int(getattr(message, "message_id", 0) or 0)
    except (TypeError, ValueError):
        return None
    return mid if mid > 0 else None


def _is_not_modified_error(exc: BaseException) -> bool:
    return "not modified" in str(exc).lower()


async def _delete_callback_message(query) -> None:
    """מוחק את ההודעה עם כפתורי הבחירה אחרי שהמשתמש המשיך (לא עוזר אישי / טיוטה)."""
    message = getattr(query, "message", None)
    if message is None:
        return
    try:
        await message.delete()
        return
    except BadRequest as exc:
        log.debug("Could not delete callback message: %s", exc)
    try:
        await message.edit_reply_markup(reply_markup=None)
    except BadRequest as exc:
        log.debug("Could not clear callback keyboard: %s", exc)


async def _remove_callback_keyboard(query) -> None:
    """מסיר את מקלדת האינליין בהודעה בלי למחוק את הטקסט."""
    message = getattr(query, "message", None)
    if message is None:
        return
    try:
        await message.edit_reply_markup(reply_markup=None)
    except BadRequest as exc:
        log.debug("Could not clear callback keyboard: %s", exc)


async def cleanup_formulas_chat(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    keep_message_id: int | None = None,
) -> None:
    """מוחק מהצ'אט את כל הודעות הנוסחאות של הסשן הנוכחי."""
    ids = pop_formulas_chat_message_ids(chat_id)
    keep = int(keep_message_id) if keep_message_id else None
    seen: set[int] = set()
    for mid in ids:
        mid_i = int(mid)
        if mid_i <= 0 or mid_i in seen:
            continue
        if keep is not None and mid_i == keep:
            continue
        seen.add(mid_i)
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid_i)
        except Exception:
            pass


async def _leave_formulas_chat_if_needed(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    if has_formulas_chat_trail(chat_id):
        await cleanup_formulas_chat(context, chat_id)


async def cleanup_practice_chat(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    clear_progress: bool = True,
    keep_exercise_image: bool = False,
) -> None:
    from bot.draft_session import clear_vision_context, get_draft_source_user_message_id, get_draft_cleanup_message_ids

    ex_img_id = get_exercise_image_message_id(chat_id)
    user_src_id = get_draft_source_user_message_id(chat_id)
    ids = pop_practice_chat_message_ids(chat_id)
    ids.extend(pop_assistant_message_ids(chat_id))
    draft_ids = get_draft_cleanup_message_ids(chat_id, keep_user_source=keep_exercise_image)
    ids.extend(draft_ids)
    if ex_img_id is not None and not keep_exercise_image and int(ex_img_id) not in ids:
        ids.append(int(ex_img_id))
    if user_src_id is not None and not keep_exercise_image and int(user_src_id) not in ids:
        ids.append(int(user_src_id))
    seen: set[int] = set()
    for mid in ids:
        mid_i = int(mid)
        if mid_i <= 0 or mid_i in seen:
            continue
        seen.add(mid_i)
        if keep_exercise_image and ex_img_id is not None and mid_i == ex_img_id:
            continue
        if keep_exercise_image and user_src_id is not None and mid_i == user_src_id:
            continue
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid_i)
        except Exception:
            pass
    if clear_progress:
        clear_pending_bank_exercise(chat_id)
        _clear_how_to_solve_state(context)
        try:
            from personal_assistant.runtime import clear_personal_assistant_progress

            clear_personal_assistant_progress(chat_id)
        except Exception:
            pass
        clear_assistant_prev_stack(chat_id)
        end_practice_session(chat_id)
        if not keep_exercise_image:
            clear_exercise_image_message_id(chat_id)
            try:
                clear_vision_context(chat_id)
            except Exception:
                pass


_CHAT_WIPE_MAX_MESSAGES = 400


async def wipe_chat_after_anchor(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    through_message_id: int | None,
) -> None:
    """מוחק את כל ההודעות אחרי הודעת הבוט הראשונה (כולל through_message_id)."""
    anchor = get_chat_anchor_message_id(chat_id)
    if anchor is None or through_message_id is None:
        await cleanup_practice_chat(context, chat_id)
        await cleanup_formulas_chat(context, chat_id)
        reset_user_session(chat_id)
        return

    start_id = int(anchor) + 1
    end_id = int(through_message_id)
    if end_id >= start_id:
        if end_id - start_id + 1 > _CHAT_WIPE_MAX_MESSAGES:
            start_id = end_id - _CHAT_WIPE_MAX_MESSAGES + 1
        for mid in range(start_id, end_id + 1):
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except BadRequest:
                pass

    # מנקים מצב מקומי — ההודעות כבר נמחקו מהצ'אט
    discard_practice_chat_trail(chat_id)
    discard_formulas_chat_trail(chat_id)
    reset_user_session(chat_id)


def _track_sent_message(chat_id: int, sent: object | None) -> None:
    try:
        mid = int(getattr(sent, "message_id", 0) or 0)
    except (TypeError, ValueError):
        return
    append_practice_chat_message_id(chat_id, mid)


_menu_prompt_message_ids: dict[int, list[int]] = {}


def _track_menu_prompt(chat_id: int, sent: object | None) -> None:
    try:
        mid = int(getattr(sent, "message_id", 0) or 0)
    except (TypeError, ValueError):
        return
    if mid:
        _menu_prompt_message_ids.setdefault(int(chat_id), []).append(mid)


async def _delete_menu_prompts(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    keep_message_id: int | None = None,
) -> None:
    """מוחק הודעות «בחר/י ...» שהבוט שלח, בלחיצה על כפתור בתפריט."""
    for mid in _menu_prompt_message_ids.pop(int(chat_id), []):
        if keep_message_id is not None and mid == int(keep_message_id):
            continue
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            pass


async def _send_main_action_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    user_id: int | None = None,
    message=None,
    edit_message=None,
) -> None:
    """תפריט ראשי בלבד — «בחר/י פעולה:» + כפתורים, בלי הודעת פתיחה."""
    uid = user_id if user_id is not None else chat_id
    keyboard = build_start_keyboard(user_id=uid)
    text = "בחר/י פעולה:"
    if edit_message is not None:
        try:
            await edit_message.edit_text(text, reply_markup=keyboard)
            return
        except Exception:
            pass
    if message is not None:
        sent = await _reply_text_safe(message, text, reply_markup=keyboard)
        _track_menu_prompt(chat_id, sent)
        return
    sent = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
    )
    _track_menu_prompt(chat_id, sent)


async def _send_intro_opening(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    edit_message=None,
) -> None:
    """שולח את הודעת הפתיחה של לימוד בסיס + כפתורי נושאים."""
    if not INTRO_AVAILABLE:
        return
    text = opening_message_hebrew()
    keyboard = build_opening_keyboard()
    if edit_message is not None:
        try:
            await edit_message.edit_text(text, reply_markup=keyboard)
            return
        except Exception:
            try:
                await edit_message.delete()
            except Exception:
                pass
    await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
    )

async def _delete_profiles_menu_message(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    mid = context.user_data.pop("cog_profiles_menu_msg_id", None)
    if mid is None:
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=mid)
    except Exception:
        pass


async def _send_lpn_menu_message(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    keyboard: InlineKeyboardMarkup,
    message_to_delete_id: int | None = None,
) -> None:
    await _delete_profiles_menu_message(context, chat_id)
    if message_to_delete_id is not None:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=message_to_delete_id)
        except Exception:
            pass
    profile_msg_ids = context.user_data.pop("cog_profile_msg_ids", [])
    for mid in profile_msg_ids:
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=mid)
        except Exception:
            pass
    sent = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=keyboard,
    )
    context.user_data["cog_profile_msg_ids"] = [sent.message_id]


async def _show_lpn_type_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_to_delete_id: int | None = None,
) -> None:
    await _send_lpn_menu_message(
        context,
        chat_id,
        "בחר סוג LPN:",
        build_lpn_type_keyboard(),
        message_to_delete_id=message_to_delete_id,
    )


async def _show_lpn_range_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    type_id: str,
    message_to_delete_id: int | None = None,
) -> None:
    if type_id not in LPN_TYPES:
        return
    await _send_lpn_menu_message(
        context,
        chat_id,
        "בחר איזור שאתה צריך:",
        build_lpn_range_keyboard(type_id),
        message_to_delete_id=message_to_delete_id,
    )


async def _show_rhs_type_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_to_delete_id: int | None = None,
) -> None:
    await _send_lpn_menu_message(
        context,
        chat_id,
        "בחר סוג RHS:",
        build_rhs_type_keyboard(),
        message_to_delete_id=message_to_delete_id,
    )


async def _open_named_profile(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    profile_name: str,
    message_to_delete_id: int | None = None,
) -> None:
    if profile_name in PROFILE_RANGE_MENUS:
        await _show_lpn_type_menu(
            context,
            chat_id,
            message_to_delete_id=message_to_delete_id,
        )
        return
    if profile_name in PROFILE_CHOICE_MENUS:
        await _show_rhs_type_menu(
            context,
            chat_id,
            message_to_delete_id=message_to_delete_id,
        )
        return
    await _show_profile_view(
        context,
        chat_id,
        profile_name,
        message_to_delete_id=message_to_delete_id,
    )


_COG_PROFILE_SENDING_KEY = "cog_profile_sending"


def _cog_profile_send_busy(context: ContextTypes.DEFAULT_TYPE) -> bool:
    ud = context.user_data
    return bool(ud and ud.get(_COG_PROFILE_SENDING_KEY))


def _load_profile_page_bytes(pages: list[str]) -> list[bytes]:
    out: list[bytes] = []
    for path_str in pages:
        p = Path(path_str)
        if p.is_file():
            out.append(p.read_bytes())
    return out


async def _send_profile_page_photos(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    page_bytes_list: list[bytes],
) -> list[int]:
    if not page_bytes_list:
        return []
    if len(page_bytes_list) == 1:
        sent = await context.bot.send_photo(chat_id=chat_id, photo=page_bytes_list[0])
        return [sent.message_id]

    media = [InputMediaPhoto(media=chunk) for chunk in page_bytes_list]
    try:
        sent_msgs = await context.bot.send_media_group(chat_id=chat_id, media=media)
        return [m.message_id for m in sent_msgs]
    except (TimedOut, BadRequest) as exc:
        log.warning("Profile album send failed chat=%s: %s", chat_id, exc)

    sent_ids: list[int] = []
    for chunk in page_bytes_list:
        try:
            sent = await context.bot.send_photo(chat_id=chat_id, photo=chunk)
            sent_ids.append(sent.message_id)
        except TimedOut:
            log.exception("Profile photo timed out chat=%s", chat_id)
    return sent_ids


async def _show_profile_view(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    profile_name: str,
    message_to_delete_id: int | None = None,
    pages: list[str] | None = None,
    back_callback: str = "menu:cog_profiles_back",
) -> bool:
    ud = context.user_data
    if ud is not None and ud.get(_COG_PROFILE_SENDING_KEY):
        return False
    if ud is not None:
        ud[_COG_PROFILE_SENDING_KEY] = True

    if pages is None:
        pages = PROFILES_DATA.get(profile_name, [])

    sent_msg_ids: list[int] = []
    try:
        page_bytes_list = await asyncio.to_thread(_load_profile_page_bytes, pages)
        await _delete_profiles_menu_message(context, chat_id)
        if message_to_delete_id is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=message_to_delete_id)
            except Exception:
                pass

        sent_msg_ids = await _send_profile_page_photos(context, chat_id, page_bytes_list)

        kb_msg = await context.bot.send_message(
            chat_id=chat_id,
            text=f"פרופיל /{profile_name}",
            reply_markup=build_profile_view_keyboard(back_callback),
        )
        sent_msg_ids.append(kb_msg.message_id)
        if ud is not None:
            ud["cog_profile_msg_ids"] = sent_msg_ids
        return True
    finally:
        if ud is not None:
            ud.pop(_COG_PROFILE_SENDING_KEY, None)


async def on_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data or not query.data.startswith("menu:"):
        return
    action = query.data.split(":", 1)[-1]
    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    usage_action = _USAGE_MENU_ACTIONS.get(action)
    if usage_action:
        _track_usage(update, usage_action)

    clicked_menu_mid = query.message.message_id if query.message else None
    await _delete_menu_prompts(context, chat_id, keep_message_id=clicked_menu_mid)

    if action == "admin":
        await _delete_callback_message(query)
        await cmd_admin(update, context)
        return

    if action == "experiment":
        await query.answer()
        return

    if action == "center_of_gravity":
        await query.answer()
        clicked_mid = query.message.message_id if query.message else None
        await _delete_choose_topic_prompt(
            context, chat_id, keep_message_id=clicked_mid
        )
        text = "מרכז כובד"
        keyboard = build_center_of_gravity_keyboard()
        try:
            await query.edit_message_text(text, reply_markup=keyboard)
        except Exception:
            await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
            )
        return

    if action == "cog_practice":
        await query.answer()
        if query.message:
            try:
                await query.message.delete()
            except Exception:
                pass
        from exercise_generator.center_of_gravity import (
            generate_cog_exercise,
            render_cog_exercise_png,
        )

        exercise = generate_cog_exercise()
        png = await asyncio.to_thread(render_cog_exercise_png, exercise)
        sent = await context.bot.send_photo(
            chat_id=chat_id,
            photo=png,
            reply_markup=build_cog_practice_keyboard(),
        )
        context.user_data["cog_practice_msg_id"] = sent.message_id
        context.user_data["cog_practice_exercise"] = exercise
        context.user_data.pop("cog_profiles_origin", None)
        return

    if action == "cog_practice_formula":
        await query.answer()
        old_mid = context.user_data.pop("cog_practice_formula_msg_id", None)
        if old_mid is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=old_mid)
            except Exception:
                pass
        pages = await asyncio.to_thread(
            _load_profile_page_bytes, [str(_COG_FORMULAS_TABLE)]
        )
        if not pages:
            return
        sent = await context.bot.send_photo(
            chat_id=chat_id,
            photo=pages[0],
            reply_markup=build_cog_formulas_keyboard(
                "menu:cog_practice_formula_back"
            ),
        )
        context.user_data["cog_practice_formula_msg_id"] = sent.message_id
        if query.message:
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
        return

    if action == "cog_practice_formula_back":
        await query.answer()
        mid = query.message.message_id if query.message else None
        stored_mid = context.user_data.get("cog_practice_formula_msg_id")
        if stored_mid == mid:
            context.user_data.pop("cog_practice_formula_msg_id", None)
        if mid is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        practice_mid = context.user_data.get("cog_practice_msg_id")
        if practice_mid is not None:
            try:
                await context.bot.edit_message_reply_markup(
                    chat_id=chat_id,
                    message_id=practice_mid,
                    reply_markup=build_cog_practice_keyboard(),
                )
            except Exception:
                pass
        return

    if action == "cog_practice_profiles":
        await query.answer()
        old_ids = list(context.user_data.pop("cog_profile_msg_ids", []))
        old_menu_mid = context.user_data.pop("cog_profiles_menu_msg_id", None)
        if old_menu_mid is not None:
            old_ids.append(old_menu_mid)
        for mid in old_ids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        context.user_data["cog_profiles_origin"] = "practice"
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=build_profiles_menu_text(),
            reply_markup=build_profiles_menu_keyboard(
                "menu:cog_practice_profiles_back"
            ),
        )
        context.user_data["cog_profiles_menu_msg_id"] = sent.message_id
        if query.message:
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
        return

    if action == "cog_practice_profiles_back":
        await query.answer()
        mids = list(context.user_data.pop("cog_profile_msg_ids", []))
        menu_mid = context.user_data.pop("cog_profiles_menu_msg_id", None)
        if menu_mid is not None:
            mids.append(menu_mid)
        if query.message and query.message.message_id not in mids:
            mids.append(query.message.message_id)
        for mid in mids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        context.user_data.pop("cog_profiles_origin", None)
        practice_mid = context.user_data.get("cog_practice_msg_id")
        if practice_mid is not None:
            try:
                await context.bot.edit_message_reply_markup(
                    chat_id=chat_id,
                    message_id=practice_mid,
                    reply_markup=build_cog_practice_keyboard(),
                )
            except Exception:
                pass
        return

    if action == "cog_practice_solution":
        exercise = context.user_data.get("cog_practice_exercise")
        if exercise is None:
            await query.answer("התרגיל לא זמין — הגרל תרגיל חדש.", show_alert=True)
            return
        await query.answer()
        old_mid = context.user_data.pop("cog_practice_solution_msg_id", None)
        if old_mid is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=old_mid)
            except Exception:
                pass
        from exercise_generator.center_of_gravity import render_cog_solution_png

        png = await asyncio.to_thread(render_cog_solution_png, exercise)
        sent = await context.bot.send_photo(
            chat_id=chat_id,
            photo=png,
            reply_markup=build_cog_formulas_keyboard(
                "menu:cog_practice_solution_back"
            ),
        )
        context.user_data["cog_practice_solution_msg_id"] = sent.message_id
        if query.message:
            try:
                await query.edit_message_reply_markup(reply_markup=None)
            except Exception:
                pass
        return

    if action == "cog_practice_solution_back":
        await query.answer()
        mid = query.message.message_id if query.message else None
        stored_mid = context.user_data.get("cog_practice_solution_msg_id")
        if stored_mid == mid:
            context.user_data.pop("cog_practice_solution_msg_id", None)
        if mid is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        practice_mid = context.user_data.get("cog_practice_msg_id")
        if practice_mid is not None:
            try:
                await context.bot.edit_message_reply_markup(
                    chat_id=chat_id,
                    message_id=practice_mid,
                    reply_markup=build_cog_practice_keyboard(),
                )
            except Exception:
                pass
        return

    if action == "cog_practice_back":
        await query.answer()
        context.user_data.pop("cog_practice_msg_id", None)
        context.user_data.pop("cog_practice_exercise", None)
        context.user_data.pop("cog_profiles_origin", None)
        helper_ids = list(context.user_data.pop("cog_profile_msg_ids", []))
        for key in (
            "cog_practice_formula_msg_id",
            "cog_practice_solution_msg_id",
            "cog_profiles_menu_msg_id",
        ):
            mid = context.user_data.pop(key, None)
            if mid is not None:
                helper_ids.append(mid)
        for mid in helper_ids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        if query.message:
            try:
                await query.message.delete()
            except Exception:
                pass
        await context.bot.send_message(
            chat_id=chat_id,
            text="מרכז כובד",
            reply_markup=build_center_of_gravity_keyboard(),
        )
        return

    if action == "cog_formulas":
        await query.answer()
        if query.message:
            try:
                await query.message.delete()
            except Exception:
                pass
        pages = await asyncio.to_thread(
            _load_profile_page_bytes, [str(_COG_FORMULAS_TABLE)]
        )
        if not pages:
            await context.bot.send_message(
                chat_id=chat_id,
                text="מרכז כובד",
                reply_markup=build_center_of_gravity_keyboard(),
            )
            return
        sent = await context.bot.send_photo(
            chat_id=chat_id,
            photo=pages[0],
            reply_markup=build_cog_formulas_keyboard(),
        )
        context.user_data["cog_formulas_msg_ids"] = [sent.message_id]
        return

    if action == "cog_formulas_back":
        await query.answer()
        msg_ids = list(context.user_data.pop("cog_formulas_msg_ids", []))
        if query.message and query.message.message_id not in msg_ids:
            msg_ids.append(query.message.message_id)
        for mid in msg_ids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        await context.bot.send_message(
            chat_id=chat_id,
            text="מרכז כובד",
            reply_markup=build_center_of_gravity_keyboard(),
        )
        return

    if action == "cog_profiles":
        await query.answer()
        context.user_data.pop("cog_profiles_origin", None)
        text = build_profiles_menu_text()
        keyboard = build_profiles_menu_keyboard()
        try:
            await query.edit_message_text(text, reply_markup=keyboard)
            if query.message:
                context.user_data["cog_profiles_menu_msg_id"] = query.message.message_id
        except Exception:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
            )
            context.user_data["cog_profiles_menu_msg_id"] = sent.message_id
        return

    if action == "cog_profiles_back":
        await query.answer()
        profile_msg_ids = context.user_data.pop("cog_profile_msg_ids", [])
        for mid in profile_msg_ids:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=mid)
            except Exception:
                pass
        text = build_profiles_menu_text()
        back_callback = (
            "menu:cog_practice_profiles_back"
            if context.user_data.get("cog_profiles_origin") == "practice"
            else "menu:center_of_gravity"
        )
        keyboard = build_profiles_menu_keyboard(back_callback)
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            reply_markup=keyboard,
        )
        context.user_data["cog_profiles_menu_msg_id"] = sent.message_id
        return

    if action == "cog_lpn_types":
        await query.answer()
        await _show_lpn_type_menu(context, chat_id)
        return

    if action.startswith("cog_lpn_type:"):
        await query.answer()
        type_id = action.split(":", 1)[-1]
        mid = query.message.message_id if query.message else None
        await _show_lpn_range_menu(
            context,
            chat_id,
            type_id,
            message_to_delete_id=mid,
        )
        return

    if action.startswith("cog_lpn_ranges:"):
        await query.answer()
        type_id = action.split(":", 1)[-1]
        await _show_lpn_range_menu(context, chat_id, type_id)
        return

    if action.startswith("cog_lpn_range:"):
        if _cog_profile_send_busy(context):
            await query.answer("שולח את הדפים…", show_alert=False)
            return
        await query.answer()
        rest = action.split(":", 1)[-1]
        parts = rest.split(":", 1)
        if len(parts) != 2:
            return
        type_id, range_id = parts
        type_data = LPN_TYPES.get(type_id)
        ranges = type_data.get("ranges") if isinstance(type_data, dict) else {}
        if not isinstance(ranges, dict):
            return
        range_data = ranges.get(range_id)
        if not isinstance(range_data, dict):
            return
        pages = [str(p) for p in range_data.get("pages", [])]
        mid = query.message.message_id if query.message else None
        await _show_profile_view(
            context,
            chat_id,
            "LPN",
            message_to_delete_id=mid,
            pages=pages,
            back_callback=f"menu:cog_lpn_ranges:{type_id}",
        )
        return

    if action == "cog_rhs_types":
        await query.answer()
        await _show_rhs_type_menu(context, chat_id)
        return

    if action.startswith("cog_rhs_type:"):
        if _cog_profile_send_busy(context):
            await query.answer("שולח את הדפים…", show_alert=False)
            return
        await query.answer()
        type_id = action.split(":", 1)[-1]
        type_data = RHS_TYPES.get(type_id)
        if not isinstance(type_data, dict):
            return
        pages = [str(p) for p in type_data.get("pages", [])]
        mid = query.message.message_id if query.message else None
        await _show_profile_view(
            context,
            chat_id,
            "RHS",
            message_to_delete_id=mid,
            pages=pages,
            back_callback="menu:cog_rhs_types",
        )
        return

    if action.startswith("cog_profile:"):
        await query.answer()
        profile_name = action.split(":", 1)[-1]
        mid = query.message.message_id if query.message else None
        await _open_named_profile(context, chat_id, profile_name, message_to_delete_id=mid)
        return

    if action == "statics":
        await query.answer()
        await _drop_how_to_solve_exercise_photo(context, chat_id)
        _clear_how_to_solve_state(context)
        clicked_mid = query.message.message_id if query.message else None
        await _delete_choose_topic_prompt(
            context, chat_id, keep_message_id=clicked_mid
        )
        uid = telegram_user_id(update)
        keyboard = build_start_keyboard(user_id=uid)
        try:
            await query.edit_message_text("בחר/י פעולה:", reply_markup=keyboard)
        except Exception:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="בחר/י פעולה:",
                reply_markup=keyboard,
            )
            _track_menu_prompt(chat_id, sent)
        return

    if action == "root":
        await query.answer()
        try:
            await query.edit_message_text("בחר/י נושא:", reply_markup=build_root_keyboard())
        except Exception:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="בחר/י נושא:",
                reply_markup=build_root_keyboard(),
            )
            _track_menu_prompt(chat_id, sent)
        return

    # יציאה מתרגול לנושא אחר — מוחקים את הודעות התרגיל מהצ'אט.
    if action in ("new", "formulas", "intro", "main", "statics", "root") or action.startswith("mode:"):
        from bot.draft_session import get_draft_source_user_message_id

        leave_session = get_solution_session(chat_id)
        if (
            has_practice_chat_trail(chat_id)
            or get_exercise_image_message_id(chat_id) is not None
            or get_draft_source_user_message_id(chat_id) is not None
            or (leave_session is not None and leave_session.from_practice)
        ):
            await cleanup_practice_chat(context, chat_id)

    # יציאה מנוסחאות לנושא אחר — מוחקים את הודעות הנוסחאות מהצ'אט.
    if action in ("new", "intro", "give_exercise", "main", "statics", "root") or action.startswith(
        "mode:"
    ):
        await _leave_formulas_chat_if_needed(context, chat_id)

    if action == "main":
        await query.answer()
        mid = query.message.message_id if query.message else None
        await _wipe_and_reset_to_main(
            update,
            context,
            chat_id=chat_id,
            user_id=telegram_user_id(update),
            incoming_mid=mid,
        )
        return

    if action == "formulas":
        await query.answer()
        # כניסה מחדש — מנקים סשן נוסחאות קודם אם נשאר בצ'אט.
        await cleanup_formulas_chat(context, chat_id)
        if _message_has_photo(query.message):
            await _delete_callback_message(query)
            await _send_formulas_menu(
                context,
                chat_id,
                user_id=telegram_user_id(update),
            )
        else:
            await _send_formulas_menu(
                context,
                chat_id,
                user_id=telegram_user_id(update),
                edit_message=query.message,
            )
        return
    if action == "intro":
        if not INTRO_AVAILABLE:
            await query.answer("לימוד בסיס בפיתוח ולא זמין כאן כרגע.", show_alert=True)
            return
        await query.answer()
        if _message_has_photo(query.message):
            await _delete_callback_message(query)
            await _send_intro_opening(context, chat_id)
        else:
            await _send_intro_opening(context, chat_id, edit_message=query.message)
        return
    if action == "give_exercise":
        await query.answer()
        await _drop_how_to_solve_exercise_photo(context, chat_id)
        _clear_how_to_solve_state(context)
        await _delete_callback_message(query)
        await _deliver_generated_exercise(
            context,
            chat_id,
            user_id=telegram_user_id(update),
        )
        return
    if action == "new":
        await query.answer()
        await _delete_callback_message(query)
        select_solve_mode(chat_id, SolveMode.NOTEBOOK)
        await _send_text_safe(context, chat_id, "שלח את התרגיל שלך")
        return
    if action.startswith("mode:"):
        mode = parse_menu_mode_action(action)
        if mode is None:
            await query.answer()
            return
        await query.answer()
        await _delete_callback_message(query)
        prompt = select_solve_mode(chat_id, mode)
        await _send_text_safe(context, chat_id, prompt)
        return

    if action.startswith("bank:"):
        mode = parse_bank_mode_action(action)
        if mode is None:
            await query.answer()
            return
        await query.answer()
        pending = consume_pending_bank_exercise(chat_id)
        if pending is None:
            await _delete_callback_message(query)
            await _send_text_safe(
                context, chat_id, "אין תרגיל ממתין מהמאגר — לחץ/י שוב על «תרגול»."
            )
            return
        _exercise_id, bank_extracted = pending
        if mode == SolveMode.ASSISTANT:
            access = consume_guide_slot(telegram_user_id(update))
        else:
            access = consume_solve_slot(telegram_user_id(update))
        if access.status != ImageAccessStatus.OK:
            # התרגיל נשאר ממתין — אפשר לבחור שוב אחרי ההמתנה או אחרי רכישה.
            set_pending_bank_exercise(chat_id, _exercise_id, bank_extracted)
            _track_usage(update, "denied")
            await _send_denied_with_purchase(
                context,
                chat_id,
                image_access_reply_hebrew(access),
                show_purchase=access.status != ImageAccessStatus.COOLDOWN,
            )
            return
        await _delete_callback_message(query)
        if int(_exercise_id) == _GENERATED_EXERCISE_ID:
            if isinstance(bank_extracted, dict):
                meta = dict(bank_extracted.get("meta") or {})
                meta.setdefault("source", "exercise_generator")
                meta["skip_vision_normalize"] = True
                bank_extracted = {**bank_extracted, "meta": meta}
        normalized = _bank_extracted_for_solve(bank_extracted)
        try:
            bank_solved = solve_extracted_beam(normalized)
        except Exception:
            bank_solved = {"result": {"reactions_ton": {}}}
        begin_image_session(chat_id, solve_mode=mode, from_practice=True)
        await deliver_after_draft_approve(
            context,
            chat_id,
            extracted=normalized,
            reply="",
            solved=bank_solved,
            draft_msg_id=None,
            deliver_notebook=_deliver_approved_solve,
            send_text=_send_text_safe,
            edit_draft_message=_edit_draft_message_safe,
        )
        return
    await query.answer()


async def on_assistant_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    action = parse_assistant_callback(query.data)
    if action is None:
        await query.answer("פעולה לא מוכרת.", show_alert=True)
        return
    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    if not has_active_assistant_progress(chat_id):
        await query.answer("אין מסלול מדריך פעיל כרגע.", show_alert=True)
        return
    await query.answer()
    await handle_assistant_action(
        context,
        chat_id,
        action,
        send_text=_send_text_safe,
        reply_message=None,
    )


_HOW_TO_SOLVE_TYPE_TEXT = "איזה סוג תרגיל אתה רוצה?"
_HOW_TO_SOLVE_DECOMPOSITION_TEXT = (
    "עכשיו אחרי ששרטטנו מסודר את התרגיל למעלה בצד, נפתח עומסים מפורסים ואלכסוניים כדי שיהיה לנו קל יותר בהמשך התרגיל."
)
_HOW_TO_SOLVE_DECOMPOSED_TEXT = (
    "עכשיו הכל מוכן בשביל שנתחיל באמת לפתור את התרגיל.\n"
    "בשלב הזה אנחנו נשתמש במשוואות שיווי המשקל שהמטרה שלהם זה למצוא את הריאקציות. תוכל לראות את המשוואות עכשיו לפני שמוצאים בהם את הנעלמים, רק משוואות שהצבנו בהם את הנתונים.\n"
    "לאחר מכן נפתח את המשוואות ונמצא את הריאקציות."
)
_HOW_TO_SOLVE_EQUATIONS_TEXT = "ועכשיו נפתח את המשוואות ונמצא את הריאקציות."
_HOW_TO_SOLVE_REACTIONS_TEXT = (
    "זהו, מצאנו את הריאקציות.\n"
    "השלב הבא יהיה לסרטט את הגרפים בהתאם למה שהיה לנו עד עכשיו בתרגיל."
)
_HOW_TO_SOLVE_NX_INTRO_TEXT = (
    "הגרף הראשון נקרא Nx, ונכניס לתוכו רק ואת כל הכוחות שמשפיעים על הקורה בצורה אופקית - כוחות שהולכים לצד ימין ושמאל.\n"
    "זה ייראה ככה:"
)
_HOW_TO_SOLVE_NX_NOTE_TEXT = (
    "שים לב, בגרף הזה כשאנחנו מתייחסים רק לכוחות אופקיים, צריך להקפיד על הדברים הבאים:\n"
    "כשכח הולך ימינה, הוא נכנס למשוואה כפלוס, וכשנסרטט אותו על הגרף הוא יעלה - ולהפך!"
)
_HOW_TO_SOLVE_QX_INTRO_TEXT = (
    "סיימנו עם Nx, ועכשיו נעבור לQx.\n"
    "הסרטוט שלו למחברת יראה ככה:"
)
_HOW_TO_SOLVE_QX_NOTE_TEXT = (
    "מראש צריך לדעת שאם יש לנו מומנטים בתרגיל הם לא נכנסים לגרף הזה (נשמור אותם לגרף הבא).\n"
    "נעבור מהחלק השמאלי של הקורה, ונכניס לגרף לפי איך שצריך את כל הכוחות שפועלים בצורה אנכית - למעלה ולמטה - גם ריאקציות וגם עומסים."
)
_HOW_TO_SOLVE_MOMENT_INTRO_TEXT = "וככה נראית התוספת של גרף המומנט:"
_HOW_TO_SOLVE_MOMENT_NOTE_TEXT = (
    "גרף המומנט נבנה בהתאם לגרף שמעליו - Qx, עם תוספת של מומנטים.\n"
    "הבניה של הגרף הזה מתבססת על חישוב השטחים שנוצרים בגרף שמעליו, פלוס הוספה של מומנטים, "
    "כשמומנט חיובי מקפיץ את הגרף בהתאם לערך של המומנט למטה, ושלילי למעלה."
)
_HOW_TO_SOLVE_GRAPHS_DONE_TEXT = (
    "עכשיו שסיימנו לסרטט את הגרפים, נעבור לפירוט הנקודות שעל פיהם הגרפים משתנים."
)
_HOW_TO_SOLVE_NX_POINTS_TEXT = "זה פירוק של הגרף על כל נקודה בו."
_HOW_TO_SOLVE_QX_POINTS_TEXT = "זה הפירוק של הגרף Qx."
_HOW_TO_SOLVE_MX_POINTS_TEXT = "וזה פירוט הנקודות של הגרף האחרון."
_HOW_TO_SOLVE_FOLLOWUP_TEXT = {
    "copy": _HOW_TO_SOLVE_COPY_TEXT,
    "decomposition": _HOW_TO_SOLVE_DECOMPOSITION_TEXT,
    "decomposed": _HOW_TO_SOLVE_DECOMPOSED_TEXT,
    "equations": _HOW_TO_SOLVE_EQUATIONS_TEXT,
    "reactions": _HOW_TO_SOLVE_REACTIONS_TEXT,
    "normal_diagram": _HOW_TO_SOLVE_NX_NOTE_TEXT,
    "shear_diagram": _HOW_TO_SOLVE_QX_NOTE_TEXT,
}
_HOW_TO_SOLVE_PREV_STAGE = {
    "copy": None,
    "decomposition": "copy",
    "decomposed": "decomposition",
    "equations": "decomposed",
    "reactions": "equations",
    "normal_diagram": "reactions",
    "shear_diagram": "normal_diagram",
    "complete": "shear_diagram",
    "nx_point_details": "complete",
    "qx_point_details": "nx_point_details",
    "mx_point_details": "qx_point_details",
}
_HOW_TO_SOLVE_NEXT_STAGE = {
    "copy": "decomposition",
    "decomposition": "decomposed",
    "decomposed": "equations",
    "equations": "reactions",
    "reactions": "normal_diagram",
    "normal_diagram": "shear_diagram",
    "shear_diagram": "complete",
    "complete": "nx_point_details",
    "nx_point_details": "qx_point_details",
    "qx_point_details": "mx_point_details",
}
async def _cleanup_how_to_solve_end_phase_messages(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    """מוחק הודעות הסבר ישנות שלא צריכות להישאר בשלב פירוט הנקודות."""
    stale_keys = (
        "how_to_solve_moment_intro_message_id",
        "how_to_solve_moment_note_message_id",
    )
    for key in stale_keys:
        await _delete_how_to_solve_message(
            context,
            chat_id,
            context.chat_data.pop(key, None),
        )


async def _drop_how_to_solve_exercise_photo(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    """מוחק את תמונת התרגיל המקורית — רק אחרי סיום המסלול (המשך אחרון)."""
    await _delete_how_to_solve_message(
        context,
        chat_id,
        context.chat_data.pop("how_to_solve_initial_message_id", None),
    )
    ex_mid = get_exercise_image_message_id(chat_id)
    if ex_mid is not None:
        await _delete_how_to_solve_message(context, chat_id, ex_mid)
        clear_exercise_image_message_id(chat_id)
    context.chat_data.pop("how_to_solve_reuse_practice_exercise", None)


def _how_to_solve_render_kwargs(continue_from: str) -> dict:
    return {
        "with_decomposition": continue_from in (
            "decomposition",
            "decomposed",
            "equations",
            "reactions",
            "normal_diagram",
            "shear_diagram",
        ),
        "with_equations": continue_from == "decomposed",
        "with_reactions": continue_from == "equations",
        "with_normal_diagram": continue_from == "reactions",
        "with_shear_diagram": continue_from == "normal_diagram",
        "with_moment_diagram": continue_from == "shear_diagram",
        "with_moment_nx_details": continue_from == "complete",
        "with_moment_nx_qx_details": continue_from == "nx_point_details",
        "with_moment_all_details": continue_from == "qx_point_details",
    }


async def _delete_how_to_solve_message(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: object,
) -> None:
    if message_id is None:
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=int(message_id))
    except Exception:
        pass


async def _edit_how_to_solve_text(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: object,
    text: str,
    reply_markup: object | None = None,
) -> bool:
    if message_id is None:
        return False
    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=int(message_id),
            text=text,
            reply_markup=reply_markup,
        )
        return True
    except Exception as exc:
        if _is_not_modified_error(exc):
            return True
        log.debug("how-to-solve edit text failed: %s", exc)
        return False


async def _edit_how_to_solve_photo(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: object,
    png_path: Path,
    reply_markup: object | None = None,
) -> bool:
    if message_id is None:
        return False
    try:
        await context.bot.edit_message_media(
            chat_id=chat_id,
            message_id=int(message_id),
            media=InputMediaPhoto(media=png_path.read_bytes()),
            reply_markup=reply_markup,
        )
        return True
    except Exception as exc:
        if _is_not_modified_error(exc):
            return True
        log.debug("how-to-solve edit photo failed: %s", exc)
        return False


async def _send_how_to_solve_photo(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    png_path: Path,
    reply_markup: object | None = None,
) -> int:
    with png_path.open("rb") as photo:
        sent = await context.bot.send_photo(
            chat_id=chat_id,
            photo=photo,
            reply_markup=reply_markup,
        )
    _track_sent_message(chat_id, sent)
    return int(getattr(sent, "message_id", 0))


async def _send_how_to_solve_text(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    reply_markup: object | None = None,
) -> int:
    sent = await context.bot.send_message(
        chat_id=chat_id,
        text=text,
        reply_markup=reply_markup,
    )
    _track_sent_message(chat_id, sent)
    return int(getattr(sent, "message_id", 0))


async def _replace_how_to_solve_photo(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    png_path: Path,
    reply_markup: object | None = None,
) -> int:
    photo_id = context.chat_data.get("how_to_solve_notebook_message_id")
    if await _edit_how_to_solve_photo(context, chat_id, photo_id, png_path, reply_markup):
        return int(photo_id)
    await _delete_how_to_solve_message(context, chat_id, photo_id)
    new_id = await _send_how_to_solve_photo(context, chat_id, png_path, reply_markup)
    context.chat_data["how_to_solve_notebook_message_id"] = new_id
    return new_id


async def _replace_how_to_solve_followup(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    chat_id: int,
    text: str,
    reply_markup: object | None = None,
) -> int | None:
    message_id = getattr(getattr(query, "message", None), "message_id", None)
    if await _edit_how_to_solve_text(
        context,
        chat_id,
        message_id,
        text,
        reply_markup,
    ):
        return int(message_id)
    await _delete_callback_message(query)
    return await _send_how_to_solve_text(context, chat_id, text, reply_markup)


async def on_intro_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    if not INTRO_AVAILABLE or parse_intro_callback is None:
        await query.answer()
        return
    topic_id = parse_intro_callback(query.data)
    if topic_id is None:
        await query.answer()
        return

    if topic_id != "main":
        user_id = telegram_user_id(update)
        if not has_intro_access(user_id):
            _track_usage(update, "denied")
            await query.answer("נדרשת חבילה/קופון בתוקף לגישה לשיעורים.", show_alert=True)
            chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
            await _send_denied_with_purchase(
                context,
                chat_id,
                intro_access_blocked_hebrew(),
            )
            return

    await query.answer()

    intro_usage = {
        "practice_inclined": "intro_practice",
        "practice_distributed": "intro_practice",
        "inclined_try_again": "intro_practice",
        "distributed_try_again": "intro_practice",
        "how_to_solve_supports": "assistant",
        "how_to_solve_fixed": "assistant",
        "distributed_load": "intro",
        "inclined_load": "intro",
    }.get(topic_id)
    if intro_usage:
        _track_usage(update, intro_usage)

    if topic_id == "how_to_solve_placeholder":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        _clear_how_to_solve_state(context)
        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)
        await _replace_how_to_solve_followup(
            context,
            query,
            chat_id,
            _HOW_TO_SOLVE_TYPE_TEXT,
            build_how_to_solve_keyboard(),
        )
        return

    if topic_id in ("how_to_solve_supports", "how_to_solve_fixed"):
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        await _delete_callback_message(query)
        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)
        support_mode = (
            "simply_supported"
            if topic_id == "how_to_solve_supports"
            else "cantilever"
        )
        try:
            from exercise_generator.pipeline import (
                HOW_TO_SOLVE_LOAD_KINDS,
                generate_exercise,
            )

            with tempfile.TemporaryDirectory(prefix="intro_easy_exercise_") as td:
                artifact = generate_exercise(
                    load_kinds=HOW_TO_SOLVE_LOAD_KINDS,
                    support_mode=support_mode,
                    out_dir=Path(td),
                    stem="easy",
                )
                await send_how_to_solve_opening(
                    context,
                    chat_id,
                    artifact.extracted,
                    track_message=lambda _cid, sent: _track_sent_message(_cid, sent),
                )
        except Exception as exc:
            log.exception("Failed to generate easy intro exercise chat=%s: %s", chat_id, exc)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="לא הצלחתי להכין תרגיל כרגע. נסה/י שוב בעוד רגע.",
                reply_markup=build_how_to_solve_keyboard(),
            )
            _track_sent_message(chat_id, sent)
        return


    if topic_id == "how_to_solve_back":
        extracted = context.chat_data.get("how_to_solve_extracted")
        stage = context.chat_data.get("how_to_solve_stage")
        if not isinstance(extracted, dict) or not isinstance(stage, str):
            return
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        notebook_path = None
        try:
            if stage == "copy":
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.get("how_to_solve_initial_message_id"),
                )
                _clear_how_to_solve_state(context)
                await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_TYPE_TEXT,
                    build_how_to_solve_keyboard(),
                )
                return

            previous_stage = _HOW_TO_SOLVE_PREV_STAGE.get(stage)
            if previous_stage is None:
                return

            if stage == "mx_point_details":
                await _delete_callback_message(query)
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_mx_points_message_id", None),
                )
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    with_moment_nx_qx_details=True,
                )
                if notebook_path is None:
                    raise RuntimeError("notebook nx/qx details render returned no image")
                await _replace_how_to_solve_photo(context, chat_id, notebook_path)
                qx_points_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_QX_POINTS_TEXT,
                    build_how_to_solve_step_keyboard(),
                )
                if qx_points_mid:
                    context.chat_data["how_to_solve_qx_points_message_id"] = qx_points_mid
                context.chat_data["how_to_solve_stage"] = "qx_point_details"
                return

            if stage == "qx_point_details":
                await _delete_callback_message(query)
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_qx_points_message_id", None),
                )
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    with_moment_nx_details=True,
                )
                if notebook_path is None:
                    raise RuntimeError("notebook nx details render returned no image")
                await _replace_how_to_solve_photo(context, chat_id, notebook_path)
                nx_points_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_NX_POINTS_TEXT,
                    build_how_to_solve_step_keyboard(),
                )
                if nx_points_mid:
                    context.chat_data["how_to_solve_nx_points_message_id"] = nx_points_mid
                context.chat_data["how_to_solve_stage"] = "nx_point_details"
                return

            if stage == "nx_point_details":
                await _delete_callback_message(query)
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_nx_points_message_id", None),
                )
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    with_moment_diagram=True,
                )
                if notebook_path is None:
                    raise RuntimeError("notebook moment render returned no image")
                await _replace_how_to_solve_photo(context, chat_id, notebook_path)
                intro_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_MOMENT_INTRO_TEXT,
                )
                if intro_mid:
                    context.chat_data["how_to_solve_moment_intro_message_id"] = intro_mid
                note_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_MOMENT_NOTE_TEXT,
                )
                if note_mid:
                    context.chat_data["how_to_solve_moment_note_message_id"] = note_mid
                await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_GRAPHS_DONE_TEXT,
                    build_how_to_solve_step_keyboard(),
                )
                context.chat_data["how_to_solve_stage"] = "complete"
                return

            if previous_stage == "copy":
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_notebook_message_id", None),
                )
                context.chat_data["how_to_solve_stage"] = "copy"
                await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_COPY_TEXT,
                    build_how_to_solve_step_keyboard(),
                )
                return

            render_from = _HOW_TO_SOLVE_PREV_STAGE.get(previous_stage)
            if render_from is None:
                return
            notebook_path = render_notebook_exercise_png_temp(
                extracted,
                **_how_to_solve_render_kwargs(render_from),
            )
            if notebook_path is None:
                raise RuntimeError("previous notebook stage render returned no image")

            if stage == "complete":
                await _delete_callback_message(query)
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_moment_intro_message_id", None),
                )
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_moment_note_message_id", None),
                )
                context.chat_data.pop("how_to_solve_notebook_message_id", None)
                intro_id = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_QX_INTRO_TEXT,
                )
                context.chat_data["how_to_solve_intro_message_id"] = intro_id
                photo_id = await _send_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                context.chat_data["how_to_solve_notebook_message_id"] = photo_id
                await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_QX_NOTE_TEXT,
                    build_how_to_solve_step_keyboard(),
                )
                context.chat_data["how_to_solve_stage"] = previous_stage
                return

            if previous_stage == "reactions":
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_intro_message_id", None),
                )
            elif previous_stage == "normal_diagram":
                await _edit_how_to_solve_text(
                    context,
                    chat_id,
                    context.chat_data.get("how_to_solve_intro_message_id"),
                    _HOW_TO_SOLVE_NX_INTRO_TEXT,
                )

            await _replace_how_to_solve_photo(context, chat_id, notebook_path)
            await _replace_how_to_solve_followup(
                context,
                query,
                chat_id,
                _HOW_TO_SOLVE_FOLLOWUP_TEXT[previous_stage],
                build_how_to_solve_step_keyboard(),
            )
            context.chat_data["how_to_solve_stage"] = previous_stage
        except Exception as exc:
            log.exception("Failed to restore notebook stage chat=%s: %s", chat_id, exc)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="לא הצלחתי לחזור לשלב הקודם כרגע. נסה/י שוב בעוד רגע.",
            )
            _track_sent_message(chat_id, sent)
        finally:
            if notebook_path is not None:
                notebook_path.unlink(missing_ok=True)
        return

    if topic_id == "mavo_continue":
        extracted = context.chat_data.get("how_to_solve_extracted")
        if not isinstance(extracted, dict):
            return
        stage = context.chat_data.get("how_to_solve_stage", "copy")
        if stage not in (
            "copy",
            "decomposition",
            "decomposed",
            "equations",
            "reactions",
            "normal_diagram",
            "shear_diagram",
            "complete",
            "nx_point_details",
            "qx_point_details",
        ):
            return
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        notebook_path = None
        try:
            step_kb = build_how_to_solve_step_keyboard()

            if stage == "qx_point_details":
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    **_how_to_solve_render_kwargs(stage),
                )
                if notebook_path is None:
                    raise RuntimeError("notebook all diagram details render returned no image")
                await _delete_callback_message(query)
                await _cleanup_how_to_solve_end_phase_messages(context, chat_id)
                await _replace_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                finish_kb = (
                    build_how_to_solve_finish_keyboard()
                    if build_how_to_solve_finish_keyboard is not None
                    else step_kb
                )
                mx_points_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_MX_POINTS_TEXT,
                    finish_kb,
                )
                if mx_points_mid:
                    context.chat_data["how_to_solve_mx_points_message_id"] = mx_points_mid
                context.chat_data["how_to_solve_stage"] = "mx_point_details"
                return

            if stage == "nx_point_details":
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    **_how_to_solve_render_kwargs(stage),
                )
                if notebook_path is None:
                    raise RuntimeError("notebook nx/qx details render returned no image")
                await _delete_callback_message(query)
                await _cleanup_how_to_solve_end_phase_messages(context, chat_id)
                await _replace_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                qx_points_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_QX_POINTS_TEXT,
                    step_kb,
                )
                if qx_points_mid:
                    context.chat_data["how_to_solve_qx_points_message_id"] = qx_points_mid
                context.chat_data["how_to_solve_stage"] = "qx_point_details"
                return

            if stage == "complete":
                notebook_path = render_notebook_exercise_png_temp(
                    extracted,
                    **_how_to_solve_render_kwargs(stage),
                )
                if notebook_path is None:
                    raise RuntimeError("notebook nx details render returned no image")
                await _delete_callback_message(query)
                await _cleanup_how_to_solve_end_phase_messages(context, chat_id)
                await _replace_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                nx_points_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_NX_POINTS_TEXT,
                    step_kb,
                )
                if nx_points_mid:
                    context.chat_data["how_to_solve_nx_points_message_id"] = nx_points_mid
                context.chat_data["how_to_solve_stage"] = "nx_point_details"
                return

            notebook_path = render_notebook_exercise_png_temp(
                extracted,
                **_how_to_solve_render_kwargs(stage),
            )
            if notebook_path is None:
                raise RuntimeError("notebook exercise render returned no image")
            next_stage = _HOW_TO_SOLVE_NEXT_STAGE[stage]

            if stage == "copy":
                await _delete_callback_message(query)
                photo_id = await _send_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                context.chat_data["how_to_solve_notebook_message_id"] = photo_id
                await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_FOLLOWUP_TEXT[next_stage],
                    step_kb,
                )
            elif stage in ("decomposition", "decomposed", "equations"):
                await _replace_how_to_solve_photo(context, chat_id, notebook_path)
                await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_FOLLOWUP_TEXT[next_stage],
                    step_kb,
                )
            elif stage == "reactions":
                intro_id = await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_NX_INTRO_TEXT,
                )
                if intro_id:
                    context.chat_data["how_to_solve_intro_message_id"] = intro_id
                photo_id = await _replace_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                context.chat_data["how_to_solve_notebook_message_id"] = photo_id
                await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_FOLLOWUP_TEXT[next_stage],
                    step_kb,
                )
            elif stage == "normal_diagram":
                await _edit_how_to_solve_text(
                    context,
                    chat_id,
                    context.chat_data.get("how_to_solve_intro_message_id"),
                    _HOW_TO_SOLVE_QX_INTRO_TEXT,
                )
                await _replace_how_to_solve_photo(context, chat_id, notebook_path)
                await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_FOLLOWUP_TEXT[next_stage],
                    step_kb,
                )
            else:
                await _delete_how_to_solve_message(
                    context,
                    chat_id,
                    context.chat_data.pop("how_to_solve_intro_message_id", None),
                )
                intro_mid = await _replace_how_to_solve_followup(
                    context,
                    query,
                    chat_id,
                    _HOW_TO_SOLVE_MOMENT_INTRO_TEXT,
                )
                if intro_mid:
                    context.chat_data["how_to_solve_moment_intro_message_id"] = intro_mid
                await _replace_how_to_solve_photo(
                    context,
                    chat_id,
                    notebook_path,
                )
                note_mid = await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_MOMENT_NOTE_TEXT,
                )
                if note_mid:
                    context.chat_data["how_to_solve_moment_note_message_id"] = note_mid
                await _send_how_to_solve_text(
                    context,
                    chat_id,
                    _HOW_TO_SOLVE_GRAPHS_DONE_TEXT,
                    step_kb,
                )
            context.chat_data["how_to_solve_stage"] = next_stage
        except Exception as exc:
            log.exception("Failed to send notebook exercise chat=%s: %s", chat_id, exc)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="לא הצלחתי להכין את שרטוט המחברת כרגע. נסה/י שוב בעוד רגע.",
            )
            _track_sent_message(chat_id, sent)
        finally:
            if notebook_path is not None:
                notebook_path.unlink(missing_ok=True)
        return

    if topic_id == "distributed_load":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        user_id = telegram_user_id(update)
        await _delete_callback_message(query)
        if not await _ensure_practice_access(context, chat_id, user_id):
            return

        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)

        body = intro_topic_body_hebrew("distributed_load") if intro_topic_body_hebrew else None
        if body:
            sent_first = await context.bot.send_message(
                chat_id=chat_id,
                text=body,
                reply_markup=build_persistent_keyboard(),
            )
            _track_sent_message(chat_id, sent_first)

        try:
            from intro.distributed_load import build_distributed_explanation_text
            from intro.distributed_load.generator import (
                generate_equivalent_point_load_exercise,
                generate_exercise as generate_distributed_exercise,
            )
        except ImportError as exc:
            log.exception("distributed_load generator import failed: %s", exc)
            await _send_text_safe(context, chat_id, "מחולל התרגילים לעומס מפורס לא זמין כרגע.")
            return
        try:
            with tempfile.TemporaryDirectory(prefix="exgen_distributed_") as td:
                artifact = generate_distributed_exercise(out_dir=Path(td), stem="live")
                png_path = artifact.png_path
                extracted = copy.deepcopy(artifact.extracted)
                meta = dict(extracted.get("meta") or {})
                meta["source"] = "exercise_generator_distributed"
                meta["skip_vision_normalize"] = True
                extracted["meta"] = meta
                with png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent)

                exp_text = build_distributed_explanation_text(extracted)
                sent_exp = await context.bot.send_message(
                    chat_id=chat_id,
                    text=exp_text,
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent_exp)

                equiv_png_path = generate_equivalent_point_load_exercise(
                    artifact.exercise, out_dir=Path(td), stem="live_equivalent"
                )
                with equiv_png_path.open("rb") as photo:
                    sent_equiv = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent_equiv)

                from intro.distributed_load import (
                    build_distributed_load_keyboard,
                    practice_prompt_hebrew as distributed_practice_prompt_hebrew,
                )
                sent_prompt = await context.bot.send_message(
                    chat_id=chat_id,
                    text=distributed_practice_prompt_hebrew(),
                    reply_markup=build_distributed_load_keyboard(),
                )
                _track_sent_message(chat_id, sent_prompt)
        except Exception as exc:
            log.exception("Failed to generate distributed exercise chat=%s: %s", chat_id, exc)
            await _send_text_safe(context, chat_id, "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.")
            return

        if user_id is not None:
            consume_practice_slot(int(user_id))
        return

    if topic_id == "inclined_load":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        user_id = telegram_user_id(update)
        await _delete_callback_message(query)
        if not await _ensure_practice_access(context, chat_id, user_id):
            return

        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)

        body = intro_topic_body_hebrew("inclined_load") if intro_topic_body_hebrew else None
        if body:
            sent_first = await context.bot.send_message(
                chat_id=chat_id,
                text=body,
                reply_markup=build_persistent_keyboard(),
            )
            _track_sent_message(chat_id, sent_first)

        try:
            from intro.inclined_load import (
                build_inclined_explanation_text,
                build_inclined_load_keyboard,
            )
            from intro.inclined_load.generator import (
                generate_decomposed_exercise,
                generate_exercise as generate_inclined_exercise,
            )
        except ImportError as exc:
            log.exception("inclined_load generator import failed: %s", exc)
            await _send_text_safe(context, chat_id, "מחולל התרגילים לעומס אלכסוני לא זמין כרגע.")
            return
        try:
            with tempfile.TemporaryDirectory(prefix="exgen_inclined_") as td:
                artifact = generate_inclined_exercise(out_dir=Path(td), stem="live")
                png_path = artifact.png_path
                extracted = copy.deepcopy(artifact.extracted)
                meta = dict(extracted.get("meta") or {})
                meta["source"] = "exercise_generator_inclined"
                meta["skip_vision_normalize"] = True
                extracted["meta"] = meta
                with png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent)

                # שליחת ההסבר הדינמי
                exp_text = build_inclined_explanation_text(extracted)
                sent = await context.bot.send_message(
                    chat_id=chat_id,
                    text=exp_text,
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent)
                _track_sent_message(chat_id, sent)

                # שליחת הודעה רביעית: תמונת התרגיל המפורק + מקלדת תרגול/חזרה
                decomposed_png_path = generate_decomposed_exercise(
                    artifact.exercise, out_dir=Path(td), stem="live_decomposed"
                )
                keyboard = build_inclined_load_keyboard() if build_inclined_load_keyboard else None
                with decomposed_png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=keyboard,
                    )
                _track_sent_message(chat_id, sent)
        except Exception as exc:
            log.exception("Failed to generate inclined exercise chat=%s: %s", chat_id, exc)
            await _send_text_safe(context, chat_id, "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.")
            return

        if user_id is not None:
            consume_practice_slot(int(user_id))
        return

    if topic_id == "distributed_on_support":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        user_id = telegram_user_id(update)
        await _delete_callback_message(query)
        if not await _ensure_practice_access(context, chat_id, user_id):
            return
        try:
            from intro.distributed_load.generator import (
                generate_on_support_exercise as generate_distributed_on_support_exercise,
            )
        except ImportError as exc:
            log.exception("distributed_load generator import failed: %s", exc)
            await _send_text_safe(context, chat_id, "מחולל התרגילים לעומס מפורס על סמך לא זמין כרגע.")
            return

        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)
        try:
            with tempfile.TemporaryDirectory(prefix="exgen_dist_support_") as td:
                artifact = generate_distributed_on_support_exercise(out_dir=Path(td), stem="live")
                png_path = artifact.png_path
                extracted = copy.deepcopy(artifact.extracted)
                meta = dict(extracted.get("meta") or {})
                meta["source"] = "exercise_generator_distributed_on_support"
                meta["skip_vision_normalize"] = True
                extracted["meta"] = meta
                with png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent)

                from intro.distributed_load import build_distributed_on_support_explanation_text
                explanation_text = build_distributed_on_support_explanation_text(extracted)
                kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("ראשי", callback_data="menu:main")],
                ])
                sent_msg = await context.bot.send_message(chat_id=chat_id, text=explanation_text, reply_markup=kb)
                _track_sent_message(chat_id, sent_msg)
        except Exception as exc:
            log.exception("Failed to generate distributed on support exercise chat=%s: %s", chat_id, exc)
            await _send_text_safe(context, chat_id, "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.")
            return

        if user_id is not None:
            consume_practice_slot(int(user_id))
        return

    if topic_id == "practice_distributed":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        user_id = telegram_user_id(update)
        await _delete_callback_message(query)
        if not await _ensure_practice_access(context, chat_id, user_id):
            return
        try:
            from intro.distributed_load.generator import generate_exercise as generate_distributed_exercise
        except ImportError as exc:
            log.exception("distributed_load generator import failed: %s", exc)
            await _send_text_safe(context, chat_id, "מחולל התרגילים לעומס מפורס לא זמין כרגע.")
            return

        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)
        try:
            with tempfile.TemporaryDirectory(prefix="exgen_distributed_") as td:
                artifact = generate_distributed_exercise(out_dir=Path(td), stem="live")
                png_path = artifact.png_path
                extracted = copy.deepcopy(artifact.extracted)
                with png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent)

                beam = extracted.get("beam") if isinstance(extracted.get("beam"), dict) else {}
                loads = beam.get("loads") if isinstance(beam.get("loads"), list) else []
                dist_load = next((ld for ld in loads if isinstance(ld, dict) and ld.get("type") == "distributed"), None)
                if dist_load:
                    w = float(dist_load.get("w", 4.0))
                    x1 = float(dist_load.get("x1", 2.0))
                    x2 = float(dist_load.get("x2", 6.0))
                    dist = abs(x2 - x1)
                    mid_x = (x1 + x2) / 2.0
                    equivalent_force = w * dist
                    context.chat_data["distributed_practice_active"] = {
                        "w": w,
                        "dist": dist,
                        "equivalent_force": equivalent_force,
                        "mid_x": mid_x,
                        "awaiting_input": True,
                    }

                from intro.distributed_load import practice_question_prompt_hebrew
                sent_msg = await context.bot.send_message(
                    chat_id=chat_id,
                    text=practice_question_prompt_hebrew(),
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent_msg)
        except Exception as exc:
            log.exception("Failed to generate distributed practice exercise chat=%s: %s", chat_id, exc)
            await _send_text_safe(context, chat_id, "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.")
            return

        if user_id is not None:
            consume_practice_slot(int(user_id))
        return

    if topic_id == "practice_inclined":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        user_id = telegram_user_id(update)
        await _delete_callback_message(query)
        if not await _ensure_practice_access(context, chat_id, user_id):
            return
        try:
            from intro.inclined_load import practice_prompt_hebrew
            from intro.inclined_load.generator import generate_exercise as generate_inclined_exercise
        except ImportError as exc:
            log.exception("inclined_load generator import failed: %s", exc)
            await _send_text_safe(context, chat_id, "מחולל התרגילים לעומס אלכסוני לא זמין כרגע.")
            return

        await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        begin_practice_chat_trail(chat_id)
        try:
            with tempfile.TemporaryDirectory(prefix="exgen_inclined_") as td:
                artifact = generate_inclined_exercise(out_dir=Path(td), stem="live")
                png_path = artifact.png_path
                extracted = copy.deepcopy(artifact.extracted)
                with png_path.open("rb") as photo:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=photo,
                        reply_markup=build_persistent_keyboard(),
                    )
                _track_sent_message(chat_id, sent)

                beam = extracted.get("beam") if isinstance(extracted.get("beam"), dict) else {}
                loads = beam.get("loads") if isinstance(beam.get("loads"), list) else []
                inc_load = next((ld for ld in loads if isinstance(ld, dict) and ld.get("type") == "inclined"), None)
                if inc_load:
                    mag = float(inc_load.get("magnitude_ton", 10.0))
                    angle = float(inc_load.get("angle_deg", 30.0))
                    rad = math.radians(angle)
                    fy = mag * math.sin(rad)
                    fx = mag * math.cos(rad)
                    context.chat_data["inclined_practice_active"] = {
                        "magnitude_ton": mag,
                        "angle_deg": angle,
                        "fy": fy,
                        "fx": fx,
                        "awaiting_input": True,
                    }

                prompt_text = practice_prompt_hebrew() if practice_prompt_hebrew else (
                    "בוא נראה שהבנת את זה.\n"
                    "תשלח לי את הפתרונות כמספרים, עם פסיק באמצע לא משנה הסדר.\n"
                    "(לדגומא: 4.87,5.65)"
                )
                sent_msg = await context.bot.send_message(
                    chat_id=chat_id,
                    text=prompt_text,
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent_msg)
        except Exception as exc:
            log.exception("Failed to generate inclined practice exercise chat=%s: %s", chat_id, exc)
            await _send_text_safe(context, chat_id, "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.")
            return

        if user_id is not None:
            consume_practice_slot(int(user_id))
        return

    if topic_id == "distributed_try_again":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        await _delete_callback_message(query)
        if "distributed_practice_active" in context.chat_data:
            context.chat_data["distributed_practice_active"]["awaiting_input"] = True
        try:
            from intro.distributed_load import try_again_prompt_hebrew
            prompt_text = try_again_prompt_hebrew()
        except ImportError:
            prompt_text = (
                "בוא ננסה שוב.\n"
                "תשלח לי את הפתרונות כמספרים, עם פסיק באמצע לא משנה הסדר.\n"
                "(לדגומא: 4.87,5.65)"
            )
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=prompt_text,
            reply_markup=build_persistent_keyboard(),
        )
        _track_sent_message(chat_id, sent)
        return

    if topic_id == "distributed_show_solution":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        await _delete_callback_message(query)
        active_dist = context.chat_data.pop("distributed_practice_active", None)
        if active_dist:
            w = active_dist["w"]
            dist = active_dist["dist"]
            req_force = active_dist["equivalent_force"]
            req_dist = active_dist.get("mid_x", 0.0)

            force_str = f"{int(req_force)}" if req_force.is_integer() else f"{req_force:g}"
            dist_str = f"{int(req_dist)}" if req_dist.is_integer() else f"{req_dist:g}"

            sol_text = (
                f"הפתרונות של העומס המפורס בתרגיל:\n"
                f"\n"
                f"הכח השקול: {force_str}t\n"
                f"המרחק מצד שמאל: {dist_str}m"
            )
        else:
            sol_text = "לא נמצאו נתוני תרגיל פעיל."

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("תרגול", callback_data="intro:practice_distributed")],
            [InlineKeyboardButton("ראשי", callback_data="menu:main")],
        ])
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=sol_text,
            reply_markup=kb,
        )
        _track_sent_message(chat_id, sent)
        return

    if topic_id == "inclined_try_again":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        await _delete_callback_message(query)
        if "inclined_practice_active" in context.chat_data:
            context.chat_data["inclined_practice_active"]["awaiting_input"] = True
        try:
            from intro.inclined_load import try_again_prompt_hebrew
            prompt_text = try_again_prompt_hebrew()
        except ImportError:
            prompt_text = (
                "בוא ננסה שוב.\n"
                "תשלח לי את הפתרונות כמספרים, עם פסיק באמצע לא משנה הסדר.\n"
                "(לדגומא: 4.87,5.65)"
            )
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=prompt_text,
            reply_markup=build_persistent_keyboard(),
        )
        _track_sent_message(chat_id, sent)
        return

    if topic_id == "inclined_show_solution":
        chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
        await _delete_callback_message(query)
        active_inclined = context.chat_data.pop("inclined_practice_active", None)
        if active_inclined:
            mag = active_inclined["magnitude_ton"]
            angle = active_inclined["angle_deg"]
            fy = active_inclined["fy"]
            fx = active_inclined["fx"]

            mag_str = f"{int(mag)}" if mag.is_integer() else f"{mag:.2f}"
            angle_str = f"{int(angle)}" if angle.is_integer() else f"{angle:.1f}"

            fy_rounded = round(fy, 2)
            fx_rounded = round(fx, 2)
            fy_str = f"{int(fy_rounded)}" if fy_rounded.is_integer() else f"{fy_rounded:g}"
            fx_str = f"{int(fx_rounded)}" if fx_rounded.is_integer() else f"{fx_rounded:g}"

            sol_text = (
                f"הפתרונות של העומס האלכסוני בתרגיל:\n"
                f"\n"
                f"האנכי: {mag_str}sin({angle_str}) = {fy_str}t\n"
                f"הצירי: {mag_str}cos({angle_str}) = {fx_str}t"
            )
        else:
            sol_text = "לא נמצאו נתוני תרגיל פעיל."

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("תרגול", callback_data="intro:practice_inclined")],
            [InlineKeyboardButton("ראשי", callback_data="menu:main")],
        ])
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=sol_text,
            reply_markup=kb,
        )
        _track_sent_message(chat_id, sent)
        return

    if topic_id == "main":
        if query.message and build_opening_keyboard is not None and opening_message_hebrew is not None:
            try:
                await query.message.edit_text(
                    opening_message_hebrew(),
                    reply_markup=build_opening_keyboard(),
                )
            except BadRequest:
                await _delete_callback_message(query)
                chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=opening_message_hebrew(),
                    reply_markup=build_opening_keyboard(),
                )
        return

    body = intro_topic_body_hebrew(topic_id) if intro_topic_body_hebrew else None
    if not body:
        return
    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    await _delete_callback_message(query)
    await context.bot.send_message(
        chat_id=chat_id,
        text=body,
        reply_markup=build_persistent_keyboard(),
    )

async def on_formula_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    parsed = parse_formula_callback(query.data)
    if parsed is None:
        await query.answer()
        return
    action, payload = parsed
    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    user_id = telegram_user_id(update)
    leave_session = get_solution_session(chat_id)
    if has_practice_chat_trail(chat_id) or (
        leave_session is not None and leave_session.from_practice
    ):
        await cleanup_practice_chat(context, chat_id)

    if action in ("menu",):
        await query.answer()
        if _message_has_photo(query.message):
            await _delete_callback_message(query)
            await _send_formulas_menu(
                context,
                chat_id,
                user_id=user_id,
            )
        else:
            await _send_formulas_menu(
                context,
                chat_id,
                user_id=user_id,
                edit_message=query.message,
            )
        return

    if action == "back":
        await query.answer()
        keep_id = (
            None
            if _message_has_photo(query.message)
            else _safe_message_id(query.message)
        )
        await cleanup_formulas_chat(context, chat_id, keep_message_id=keep_id)
        if keep_id is not None:
            await _send_main_action_menu(
                context, chat_id, user_id=user_id, edit_message=query.message
            )
        else:
            await _delete_callback_message(query)
            await _send_main_action_menu(context, chat_id, user_id=user_id)
        return

    if action == "topic":
        topic = get_topic(payload)
        if topic is None:
            await query.answer("נושא לא נמצא.", show_alert=True)
            return
        _track_usage(update, "formulas")
        await query.answer()
        await _delete_callback_message(query)
        if not has_formulas_chat_trail(chat_id):
            begin_formulas_chat_trail(chat_id)
        image_path = topic.image_path()
        followup = build_topic_followup_keyboard()
        if image_path is not None:
            try:
                with image_path.open("rb") as fh:
                    sent = await context.bot.send_photo(
                        chat_id=chat_id,
                        photo=fh,
                        caption=topic_image_caption_hebrew(topic),
                        reply_markup=followup,
                    )
                append_formulas_chat_message_id(chat_id, getattr(sent, "message_id", None))
            except Exception:
                log.exception("Failed sending formula image for %s", topic.topic_id)
                sent = await context.bot.send_message(
                    chat_id=chat_id,
                    text=topic_pending_caption_hebrew(topic),
                    reply_markup=followup,
                    parse_mode="Markdown",
                )
                append_formulas_chat_message_id(chat_id, getattr(sent, "message_id", None))
        else:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=topic_pending_caption_hebrew(topic),
                reply_markup=followup,
                parse_mode="Markdown",
            )
            append_formulas_chat_message_id(chat_id, getattr(sent, "message_id", None))
        return

    await query.answer()



async def cmd_reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    chat_id = telegram_chat_id(update)
    reset_user_session(chat_id)
    await update.message.reply_text(
        "המצב אופס. שלח/י תמונה חדשה של התרגיל.",
        reply_markup=build_persistent_keyboard(),
    )


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    await update.message.reply_text(ping_reply_hebrew())


async def cmd_quota(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    text = quota_status_for_user(telegram_user_id(update))
    await update.message.reply_text(
        text,
        reply_markup=build_persistent_keyboard(),
    )



async def cmd_formulas(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """פקודת /formulas — תפריט נוסחאות (מופיע גם בתפריט הפקודות של טלגרם)."""
    if not update.message:
        return
    _track_usage(update, "formulas")
    chat_id = telegram_chat_id(update)
    await cleanup_formulas_chat(context, chat_id)
    await _send_formulas_menu(
        context,
        chat_id,
        user_id=telegram_user_id(update),
        message=update.message,
    )



async def _edit_draft_message_safe(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: int,
    extracted: dict,
    *,
    edit: dict | None = None,
    errors: list[str] | None = None,
) -> None:
    menu_view = get_draft_menu_view(chat_id)
    keyboard = build_draft_keyboard(
        extracted,
        menu_view=menu_view,
        type_picker_idx=get_draft_type_picker_idx(chat_id),
    )
    try:
        res = context.bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=keyboard,
        )
        if inspect.isawaitable(res):
            await res
    except BadRequest as exc:
        err = str(exc).lower()
        if "message is not modified" in err:
            return
        raise


def _is_load_type_picker_open(chat_id: int) -> bool:
    return get_draft_type_picker_idx(chat_id) is not None


async def _close_load_type_picker_on_draft(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    extracted: dict,
) -> None:
    """סוגר את תפריט בחירת סוג העומס בהודעת הטיוטה."""
    if not _is_load_type_picker_open(chat_id):
        return
    set_draft_type_picker_idx(chat_id, None)
    ref = get_draft_message_ref(chat_id)
    if ref:
        await _edit_draft_message_safe(context, ref[0], ref[1], extracted)


async def _dismiss_edit_prompt(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
) -> None:
    pid = get_draft_edit_prompt_id(chat_id)
    if pid is None:
        return
    set_draft_edit_prompt_id(chat_id, None)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=pid)
    except BadRequest:
        pass


async def _dismiss_user_message(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    message_id: int | None,
) -> None:
    if message_id is None:
        return
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except BadRequest:
        pass


async def _apply_pending_edit(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    *,
    pending_edit: dict | None = None,
    user_message_id: int | None = None,
) -> bool:
    """מיישם עריכת שדה; מחזיר True אם הטיפול בוצע (גם בשגיאת קלט)."""
    edit = pending_edit or get_draft_edit(chat_id)
    if not edit or not is_draft_pending(chat_id):
        return False

    ref = get_draft_message_ref(chat_id)
    extracted = get_stored_vision_extracted(chat_id) or {}

    if text.lower() in ("/cancel", "ביטול"):
        await _dismiss_edit_prompt(context, chat_id)
        set_draft_edit(chat_id, None)
        if ref:
            await _edit_draft_message_safe(context, ref[0], ref[1], extracted)
        return True

    updated, errors = apply_field_edit(extracted, edit, text)
    updated = finalize_beam_extraction(updated, merge_nearby_point_loads=False)
    if errors:
        if ref:
            await _edit_draft_message_safe(
                context,
                ref[0],
                ref[1],
                extracted,
                edit=edit,
            )
        await _send_text_safe(context, chat_id, f"{errors[0]}")
        return True

    await _dismiss_edit_prompt(context, chat_id)
    set_draft_edit(chat_id, None)
    persist_draft(chat_id, updated)
    await refresh_draft_after_correction(
        context, chat_id, updated, user_message_id=user_message_id
    )
    return True


async def send_draft_with_keyboard(
    message,
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    extracted: dict,
) -> None:
    ok = await send_draft_preview(
        context, chat_id, extracted, reply_to_message=message
    )
    if ok:
        return
    keyboard = build_draft_approve_keyboard()
    sent = await message.reply_text(
        DRAFT_INSTRUCTION_TEXT, reply_markup=keyboard
    )
    set_draft_pending(
        chat_id,
        extracted,
        DRAFT_INSTRUCTION_TEXT,
        message_id=sent.message_id,
        clear_edit=True,
    )
    register_draft_cleanup_id(chat_id, sent.message_id)


_FORCE_REPLY = ForceReply(
    selective=False,
    input_field_placeholder="ערך חדש",
)


async def _start_draft_edit(
    context: ContextTypes.DEFAULT_TYPE,
    query,
    chat_id: int,
    edit: dict,
    extracted: dict,
) -> None:
    """שולח הודעת עריכה קצרה אחת (נמחקת אחרי תיקון מוצלח)."""
    kind = edit.get("kind")
    await query.answer()

    await _dismiss_edit_prompt(context, chat_id)
    await _close_load_type_picker_on_draft(context, chat_id, extracted)
    set_draft_edit(chat_id, dict(edit))

    prompt_text = edit_prompt(edit, extracted)
    try:
        if kind == "load_dir":
            idx = int(edit.get("index", 1))
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=prompt_text,
                reply_markup=build_load_dir_prompt_keyboard(idx),
                parse_mode="Markdown",
            )
        else:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=prompt_text,
                parse_mode="Markdown",
            )
    except BadRequest as exc:
        log.warning("Edit prompt Markdown failed: %s", exc)
        if kind == "load_dir":
            idx = int(edit.get("index", 1))
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=prompt_text,
                reply_markup=build_load_dir_prompt_keyboard(idx),
            )
        else:
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text=prompt_text,
            )
    set_draft_edit_prompt_id(chat_id, sent.message_id)
    log.info("Edit prompt sent chat=%s kind=%s msg=%s", chat_id, kind, sent.message_id)


async def on_draft_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return

    cb = parse_draft_callback(query.data)
    if cb is None:
        await query.answer()
        return

    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    extracted = get_stored_vision_extracted(chat_id)
    if not extracted or not is_draft_pending(chat_id):
        await query.answer("אין טיוטה פעילה", show_alert=True)
        return

    ref = get_draft_message_ref(chat_id)
    msg_id = ref[1] if ref else (query.message.message_id if query.message else None)

    if cb.action == "approve":
        await query.answer()
        access = check_solution_entry_access(telegram_user_id(update))
        if access.status != ImageAccessStatus.OK:
            _track_usage(update, "denied")
            await _send_denied_with_purchase(
                context,
                chat_id,
                image_access_reply_hebrew(access),
                show_purchase=access.status != ImageAccessStatus.COOLDOWN,
            )
            return

        # אם נשלחה הודעת שגיאה קודמת אחרי "חשב" — מוחקים אותה לפני ניסיון חישוב נוסף.
        prev_err_mid = get_draft_error_message_id(chat_id)
        if prev_err_mid is not None:
            try:
                await context.bot.delete_message(chat_id=chat_id, message_id=prev_err_mid)
            except BadRequest:
                pass
            set_draft_error_message_id(chat_id, None)
        # צילום message_ids לפני approve — תמונת המקור לא נכללת
        cleanup_ids = get_draft_cleanup_message_ids(chat_id, keep_user_source=True)
        if msg_id is not None:
            cleanup_ids.append(int(msg_id))
        if query.message is not None:
            cleanup_ids.append(int(query.message.message_id))
        cleanup_ids = list(dict.fromkeys(cleanup_ids))
        reply, solved, extracted = approve_and_solve(chat_id, extracted)
        if (solved or {}).get("result"):
            # קודם מחיקת כל שיחת הטיוטה (חוץ מתמונת המשתמש), אחר כך פתרונות
            await wipe_draft_conversation(
                context, chat_id, message_ids=cleanup_ids
            )
            await _dismiss_edit_prompt(context, chat_id)
            set_draft_edit(chat_id, None)
            set_draft_type_picker_idx(chat_id, None)
            set_draft_menu_view(chat_id, "main")
            set_pending_bank_exercise(chat_id, _GENERATED_EXERCISE_ID, extracted)
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="איך תרצה/י לפתור את התרגיל?",
                reply_markup=build_bank_solve_mode_keyboard(),
            )
            _track_sent_message(chat_id, sent)
            return
        await deliver_after_draft_approve(
            context,
            chat_id,
            extracted=extracted,
            reply=reply,
            solved=solved,
            draft_msg_id=msg_id,
            deliver_notebook=_deliver_approved_solve,
            send_text=_send_text_safe,
            edit_draft_message=_edit_draft_message_safe,
        )
        await _dismiss_edit_prompt(context, chat_id)
        set_draft_edit(chat_id, None)
        set_draft_type_picker_idx(chat_id, None)
        set_draft_menu_view(chat_id, "main")
        return

    if cb.action == "menu_edit":
        await query.answer()
        set_draft_menu_view(chat_id, "edit")
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "menu_main":
        await query.answer()
        set_draft_menu_view(chat_id, "main")
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "menu_load":
        await query.answer()
        set_draft_menu_view(chat_id, f"load_{cb.index}")
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "cancel_edit":
        await query.answer()
        await _dismiss_edit_prompt(context, chat_id)
        set_draft_edit(chat_id, None)
        set_draft_type_picker_idx(chat_id, None)
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "set_load_dir_direct":
        await query.answer()
        beam = dict(extracted.get("beam") or {})
        loads = [dict(x) for x in (beam.get("loads") or []) if isinstance(x, dict)]
        idx = cb.index - 1
        if 0 <= idx < len(loads):
            ld = loads[idx]
            t = str(ld.get("type", "point")).lower().strip()

            def _get_num(d: dict, *keys: str, default: float) -> float:
                for k in keys:
                    v = d.get(k)
                    if v is not None:
                        try:
                            return float(v)
                        except (TypeError, ValueError):
                            pass
                return default

            if t == "moment":
                raw_m = abs(_get_num(ld, "M", "m", default=10.0))
                if raw_m < 1e-9:
                    raw_m = 10.0
                ld["M"] = -raw_m if cb.dir == "l" else raw_m
            elif t == "inclined":
                mag = _inclined_mag(ld)
                if mag < 1e-9:
                    mag = 5.0
                angle = _get_num(ld, "angle_deg", default=30.0)
                ld["angle_deg"] = angle
                ld["incl_dir"] = "dl" if cb.dir == "l" else "dr"
                rad = math.radians(angle)
                fx_sign = -1.0 if cb.dir == "l" else 1.0
                ld["Fx"] = fx_sign * mag * math.cos(rad)
                ld["Fy"] = mag * math.sin(rad)
            elif t == "distributed":
                raw_w = abs(_get_num(ld, "w", "q", default=2.0))
                if raw_w < 1e-9:
                    raw_w = 2.0
                ld["w"] = -raw_w if cb.dir == "l" else raw_w
            elif is_axial_point_load(ld):
                raw_fx = abs(_get_num(ld, "Fx", "fx", default=5.0))
                if raw_fx < 1e-9:
                    raw_fx = 5.0
                ld["Fx"] = -raw_fx if cb.dir == "l" else raw_fx
                ld["Fy"] = 0.0
            else:
                raw_fy = abs(_get_num(ld, "Fy", "fy", default=5.0))
                if raw_fy < 1e-9:
                    raw_fy = 5.0
                ld["Fy"] = -raw_fy if cb.dir == "l" else raw_fy
                ld["Fx"] = 0.0
            beam["loads"] = loads
            extracted = dict(extracted)
            extracted["beam"] = beam
            extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
            persist_draft(chat_id, extracted)
            await refresh_draft_after_correction(context, chat_id, extracted)
        return

    if cb.action == "set_support_side":
        await query.answer()
        beam = dict(extracted.get("beam") or {})
        supports = [dict(s) for s in (beam.get("supports") or []) if isinstance(s, dict)]
        idx = cb.index - 1
        if 0 <= idx < len(supports):
            L_val = float(beam.get("L", 10.0) or 10.0)
            target_x = 0.0 if cb.dir == "l" else L_val
            target_label = "A" if cb.dir == "l" else "B"
            supports[idx]["x"] = target_x
            supports[idx]["label"] = target_label
            supports[idx]["type"] = "fixed"
            beam["supports"] = supports
            beam["support_mode"] = "cantilever"
            extracted = dict(extracted)
            extracted["beam"] = beam
            set_draft_menu_view(chat_id, "main")
            extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
            persist_draft(chat_id, extracted)
            await refresh_draft_after_correction(context, chat_id, extracted)
        return

    if cb.action == "menu_support":
        await query.answer()
        set_draft_menu_view(chat_id, f"support_{cb.index}")
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "swap_supports":
        await query.answer("הסמכים הוחלפו.")
        from bot.draft_editor import swap_supports
        extracted = swap_supports(extracted)
        set_draft_menu_view(chat_id, "main")
        persist_draft(chat_id, extracted)
        await refresh_draft_after_correction(context, chat_id, extracted)
        return

    if cb.action in ("edit_L", "edit_support", "edit_load", "edit_load_mag", "edit_load_x", "edit_load_angle"):
        edit_dict = {"kind": cb.action.replace("edit_", "")}
        if cb.index:
            edit_dict["index"] = cb.index
        await _start_draft_edit(context, query, chat_id, edit_dict, extracted)
        return

    if cb.action == "delete_load":
        await query.answer()
        beam = dict(extracted.get("beam") or {})
        loads = [dict(x) for x in (beam.get("loads") or []) if isinstance(x, dict)]
        idx = cb.index - 1
        if 0 <= idx < len(loads):
            loads.pop(idx)
            beam["loads"] = loads
            extracted = dict(extracted)
            extracted["beam"] = beam
            set_draft_menu_view(chat_id, "edit")
            extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
            persist_draft(chat_id, extracted)
            await refresh_draft_after_correction(context, chat_id, extracted)
        return

    if cb.action == "add_load":
        await query.answer()
        if msg_id:
            try:
                await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=msg_id, reply_markup=None)
            except Exception:
                pass
        set_add_load_wizard_state(chat_id, {"step": "type"})
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text="איזה עומס תרצה להוסיף?",
            reply_markup=build_add_load_wizard_type_keyboard(),
        )
        set_draft_edit_prompt_id(chat_id, sent.message_id)
        return

    if cb.action == "wizard_cancel":
        await query.answer("הוספת עומס בוטלה.")
        set_add_load_wizard_state(chat_id, None)
        
        cleanup_mids = pop_draft_cleanup_ids(chat_id)
        prompt_id = get_draft_edit_prompt_id(chat_id)
        if prompt_id and prompt_id not in cleanup_mids:
            cleanup_mids.append(prompt_id)
            
        for mid in cleanup_mids:
            try:
                await context.bot.delete_message(chat_id, mid)
            except Exception:
                pass
        
        photo_mid = get_draft_photo_message_id(chat_id)
        if photo_mid:
            await _edit_draft_message_safe(context, chat_id, photo_mid, extracted)
        return

    if cb.action == "wizard_type":
        await query.answer()
        state = get_add_load_wizard_state(chat_id) or {}
        ltype = cb.dir
        state["type"] = ltype
        prompt_id = get_draft_edit_prompt_id(chat_id)
        if ltype == "distributed":
            state["step"] = "bounds"
            set_add_load_wizard_state(chat_id, state)
            if prompt_id:
                try:
                    await context.bot.delete_message(chat_id, prompt_id)
                except Exception:
                    pass
            sent = await context.bot.send_message(
                chat_id=chat_id,
                text="מה המרחקים של איפה שהעומס מתחיל ונגמר לפי הקצה השמאלי של הקורה? תרשום כמספרים עם פסיק בניהם",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]])
            )
            set_draft_edit_prompt_id(chat_id, sent.message_id)
        else:
            state["step"] = "dir"
            set_add_load_wizard_state(chat_id, state)
            if prompt_id:
                try:
                    await context.bot.edit_message_text(
                        "בחר את כיוון העומס:",
                        chat_id=chat_id,
                        message_id=prompt_id,
                        reply_markup=build_add_load_wizard_dir_keyboard(ltype)
                    )
                except Exception:
                    pass
        return

    if cb.action == "wizard_dir":
        await query.answer()
        state = get_add_load_wizard_state(chat_id) or {}
        state["dir"] = cb.dir
        state["step"] = "mag"
        set_add_load_wizard_state(chat_id, state)
        prompt_id = get_draft_edit_prompt_id(chat_id)
        if prompt_id:
            try:
                await context.bot.delete_message(chat_id, prompt_id)
            except Exception:
                pass
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text="מה המשקל של העומס?",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]])
        )
        set_draft_edit_prompt_id(chat_id, sent.message_id)
        return

    if cb.action == "pick_load_type":
        await query.answer()
        set_draft_type_picker_idx(chat_id, cb.index)
        if msg_id:
            await _edit_draft_message_safe(context, chat_id, msg_id, extracted)
        return

    if cb.action == "set_load_type":
        await query.answer()
        beam = dict(extracted.get("beam") or {})
        loads = [dict(x) for x in (beam.get("loads") or []) if isinstance(x, dict)]
        idx = cb.index - 1
        if 0 <= idx < len(loads):
            target_type = cb.dir
            x = float(loads[idx].get("x", 0) or 0)
            if target_type == "point":
                loads[idx] = {"type": "point", "x": x, "Fy": 5.0, "Fx": 0.0, "_user_x": True, "_user_mag": True}
            elif target_type == "axial":
                loads[idx] = {"type": "point", "x": x, "Fy": 0.0, "Fx": 5.0, "_user_x": True, "_user_mag": True}
            elif target_type == "moment":
                loads[idx] = {"type": "moment", "x": x, "M": 10.0, "_user_x": True, "_user_mag": True}
            elif target_type == "distributed":
                L = float(beam.get("L", 10.0) or 10.0)
                x1 = max(0.0, x - 1.0)
                x2 = min(L, x + 1.0)
                loads[idx] = {"type": "distributed", "x1": x1, "x2": x2, "w": 3.0, "shape": "rectangular", "_user_span": True, "_user_mag": True}
            elif target_type == "inclined":
                loads[idx] = {"type": "inclined", "x": x, "magnitude_ton": 5.0, "angle_deg": 30.0, "incl_dir": "dr", "_user_x": True, "_user_mag": True}
                from bot.draft_format import _sync_inclined_components
                loads[idx] = _sync_inclined_components(loads[idx])
            beam["loads"] = loads
            extracted = dict(extracted)
            extracted["beam"] = beam
            set_draft_type_picker_idx(chat_id, None)
            extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
            persist_draft(chat_id, extracted)
            await refresh_draft_after_correction(context, chat_id, extracted)
        return

    if cb.action in ("toggle_dir", "set_load_dir"):
        await query.answer()
        beam = dict(extracted.get("beam") or {})
        loads = [dict(x) for x in (beam.get("loads") or []) if isinstance(x, dict)]
        idx = cb.index - 1
        if 0 <= idx < len(loads):
            ld = loads[idx]
            t = str(ld.get("type", "")).lower()
            if t == "inclined":
                from bot.draft_editor import toggle_load_direction
                extracted = toggle_load_direction(extracted, cb.index)
            elif t == "point":
                fy = float(ld.get("Fy", 0) or 0)
                fx = float(ld.get("Fx", 0) or 0)
                if abs(fy) >= 1e-9:
                    ld["Fy"] = -fy
                elif abs(fx) >= 1e-9:
                    ld["Fx"] = -fx
            elif t == "moment":
                m = float(ld.get("M", 0) or 0)
                ld["M"] = -m
            elif t == "distributed":
                w = float(ld.get("w", 0) or 0)
                ld["w"] = -w
            set_draft_type_picker_idx(chat_id, None)
            extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
            persist_draft(chat_id, extracted)
            await refresh_draft_after_correction(context, chat_id, extracted)
        return

    await query.answer()


async def _deliver_generated_exercise(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    user_id: int | None = None,
) -> None:
    """מייצר תרגיל חדש מהמחולל, שולח PNG, ומציע מצב פתרון כמו מאגר."""
    if user_id is not None:
        access = check_practice_feature_access(int(user_id))
        if access.status != ImageAccessStatus.OK:
            _track_uid(user_id, "denied")
            await cleanup_practice_chat(context, chat_id)
            await _leave_formulas_chat_if_needed(context, chat_id)
            await _send_denied_with_purchase(
                context,
                chat_id,
                image_access_reply_hebrew(access),
            )
            return
    try:
        from exercise_generator.pipeline import generate_exercise
    except ImportError as exc:
        log.exception("exercise_generator import failed: %s", exc)
        await _send_text_safe(
            context,
            chat_id,
            "מחולל התרגילים לא זמין כרגע. נסי/ה שוב מאוחר יותר.",
        )
        return

    await cleanup_practice_chat(context, chat_id)
    await _leave_formulas_chat_if_needed(context, chat_id)
    begin_practice_chat_trail(chat_id)
    try:
        with tempfile.TemporaryDirectory(prefix="exgen_") as td:
            artifact = generate_exercise(out_dir=Path(td), stem="live")
            png_path = artifact.png_path
            extracted = copy.deepcopy(artifact.extracted)
            meta = dict(extracted.get("meta") or {})
            meta["source"] = "exercise_generator"
            meta["skip_vision_normalize"] = True
            extracted["meta"] = meta
            with png_path.open("rb") as photo:
                sent = await context.bot.send_photo(chat_id=chat_id, photo=photo)
            _track_sent_message(chat_id, sent)
    except Exception as exc:
        log.exception("Failed to generate/send exercise chat=%s: %s", chat_id, exc)
        await _send_text_safe(
            context,
            chat_id,
            "לא הצלחתי להכין תרגיל כרגע. נסי/ה שוב בעוד רגע.",
        )
        return

    if user_id is not None:
        consume_practice_slot(int(user_id))

    set_pending_bank_exercise(chat_id, _GENERATED_EXERCISE_ID, extracted)
    sent = await context.bot.send_message(
        chat_id=chat_id,
        text="איך תרצה/י לפתור את התרגיל?",
        reply_markup=build_bank_solve_mode_keyboard(),
    )
    _track_sent_message(chat_id, sent)


async def _apply_add_load_wizard_text(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    text: str,
    wizard_state: dict,
    user_message_id: int | None,
) -> bool:
    from telegram import InlineKeyboardMarkup, InlineKeyboardButton
    from bot.draft_session import set_add_load_wizard_state, get_draft_edit_prompt_id, set_draft_edit_prompt_id, get_stored_vision_extracted
    from bot.draft_editor import _parse_edit_number, persist_draft
    step = wizard_state.get("step")
    ltype = wizard_state.get("type", "point")
    
    prompt_id = get_draft_edit_prompt_id(chat_id)
    if prompt_id:
        try:
            await context.bot.delete_message(chat_id, prompt_id)
        except Exception:
            pass
            
    async def _send_err(msg: str):
        return await context.bot.send_message(chat_id, msg, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]]))
        
    if step == "bounds":
        parts = text.replace(" ", "").split(",")
        if len(parts) != 2:
            sent = await _send_err("פורמט לא תקין. אנא הקלד 2 מספרים עם פסיק ביניהם (למשל 2,5)")
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        try:
            x1, x2 = float(parts[0]), float(parts[1])
        except ValueError:
            sent = await _send_err("ערכים לא תקינים, אנא נסה שוב.")
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        wizard_state["bounds"] = (x1, x2)
        wizard_state["step"] = "mag"
        set_add_load_wizard_state(chat_id, wizard_state)
        sent = await context.bot.send_message(chat_id, "מה המשקל של העומס?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]]))
        set_draft_edit_prompt_id(chat_id, sent.message_id)
        return True
        
    if step == "mag":
        val = _parse_edit_number(text)
        if val is None or val > 99:
            sent = await _send_err("אנא הזן מספר תקין (עד 99)")
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        wizard_state["mag"] = val
        if ltype == "distributed":
            wizard_state["step"] = "finish"
        elif ltype == "inclined":
            wizard_state["step"] = "angle"
            set_add_load_wizard_state(chat_id, wizard_state)
            sent = await context.bot.send_message(chat_id, "מה הזווית של העומס?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]]))
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        else:
            wizard_state["step"] = "pos"
            set_add_load_wizard_state(chat_id, wizard_state)
            sent = await context.bot.send_message(chat_id, "מה המרחק של העומס מהקצה השמאלי של הקורה?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]]))
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
            
    if step == "angle":
        val = _parse_edit_number(text)
        if val is None or val < 1 or val > 90:
            sent = await _send_err("זווית צריכה להיות מספר בין 1 ל-90, נסה שוב:")
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        wizard_state["angle"] = val
        wizard_state["step"] = "pos"
        set_add_load_wizard_state(chat_id, wizard_state)
        sent = await context.bot.send_message(chat_id, "מה המרחק של העומס מהקצה השמאלי של הקורה?", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("ביטול הוספה", callback_data="d:wC")]]))
        set_draft_edit_prompt_id(chat_id, sent.message_id)
        return True
        
    if step == "pos":
        val = _parse_edit_number(text)
        if val is None:
            sent = await _send_err("מרחק לא תקין, אנא הקלד מספר.")
            set_draft_edit_prompt_id(chat_id, sent.message_id)
            return True
        wizard_state["pos"] = val
        wizard_state["step"] = "finish"

    if wizard_state.get("step") == "finish":
        from bot.vision import finalize_beam_extraction
        from bot.draft_session import set_draft_menu_view
        extracted = get_stored_vision_extracted(chat_id) or {}
        beam = dict(extracted.get("beam") or {})
        loads = [dict(x) for x in (beam.get("loads") or []) if isinstance(x, dict)]
        
        ltype = wizard_state["type"]
        new_ld = {"type": ltype, "_user_mag": True, "_draft_new": True}
        if ltype == "distributed":
            x1, x2 = wizard_state["bounds"]
            new_ld["x1"] = x1
            new_ld["x2"] = x2
            new_ld["w"] = wizard_state["mag"]
            new_ld["shape"] = "rectangular"
            new_ld["_user_span"] = True
        else:
            new_ld["x"] = wizard_state["pos"]
            new_ld["_user_x"] = True
            wdir = wizard_state.get("dir", "down")
            mag = wizard_state["mag"]
            if ltype == "point":
                new_ld["Fx"] = 0.0
                new_ld["Fy"] = mag if wdir == "down" else -mag
            elif ltype == "axial":
                new_ld["Fy"] = 0.0
                new_ld["Fx"] = mag if wdir == "right" else -mag
            elif ltype == "moment":
                new_ld["M"] = mag if wdir == "cw" else -mag
            elif ltype == "inclined":
                new_ld["angle_deg"] = wizard_state["angle"]
                new_ld["magnitude_ton"] = mag
                new_ld["incl_dir"] = wdir
                from bot.draft_format import _sync_inclined_components
                new_ld = _sync_inclined_components(new_ld)

        loads.append(new_ld)
        beam["loads"] = loads
        extracted["beam"] = beam
        new_idx = len(loads)
        set_draft_menu_view(chat_id, f"load_{new_idx}")
        extracted = finalize_beam_extraction(extracted, merge_nearby_point_loads=False)
        persist_draft(chat_id, extracted)
        set_add_load_wizard_state(chat_id, None)
        await refresh_draft_after_correction(context, chat_id, extracted)
        
        from bot.draft_session import pop_draft_cleanup_ids
        for mid in pop_draft_cleanup_ids(chat_id):
            try:
                await context.bot.delete_message(chat_id, mid)
            except Exception:
                pass
        return True
        
    return False

async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return
    chat_id = telegram_chat_id(update)
    text = update.message.text.strip()
    if text in (
        _PERSISTENT_MAIN_LABEL,
        _PERSISTENT_FORMULAS_LABEL,
        _PERSISTENT_QUOTA_LABEL,
        _PERSISTENT_BUY_LABEL,
        _PERSISTENT_BUG_REPORT_LABEL,
        _PERSISTENT_ADMIN_LABEL,
        _PERSISTENT_ENGINEER_LABEL,
        _PERSISTENT_ASSISTANT_LABEL,
        _START_INTRO_LABEL,
        _START_STATICS_LABEL,
        _START_CENTER_OF_GRAVITY_LABEL,
        _START_SEND_IMAGE_LABEL,
        _START_GIVE_EXERCISE_LABEL,
    ):
        await _delete_menu_prompts(context, chat_id)
    usage_action = {
        _PERSISTENT_MAIN_LABEL: "main",
        _START_INTRO_LABEL: "intro",
        _PERSISTENT_FORMULAS_LABEL: "formulas",
        _PERSISTENT_BUY_LABEL: "buy",
        "רכישת חבילה": "buy",
    }.get(text)
    if usage_action:
        _track_usage(update, usage_action)

    chat_data = getattr(context, "chat_data", None)
    active_inclined = chat_data.get("inclined_practice_active") if isinstance(chat_data, dict) else None
    if isinstance(active_inclined, dict):
        if text in (
            _PERSISTENT_MAIN_LABEL,
            _START_INTRO_LABEL,
            _PERSISTENT_FORMULAS_LABEL,
            _PERSISTENT_BUY_LABEL,
            _PERSISTENT_ASSISTANT_LABEL,
            _PERSISTENT_QUOTA_LABEL,
            _PERSISTENT_BUG_REPORT_LABEL,
        ):
            context.chat_data.pop("inclined_practice_active", None)
        else:
            _track_sent_message(chat_id, update.message)
            parts = text.replace(" ", "").split(",")
            u1, u2 = None, None
            if len(parts) == 2:
                try:
                    u1 = float(parts[0])
                    u2 = float(parts[1])
                except ValueError:
                    u1, u2 = None, None

            if u1 is not None and u2 is not None:
                fy = active_inclined["fy"]
                fx = active_inclined["fx"]

                is_correct = (
                    (abs(u1 - fy) < 0.15 and abs(u2 - fx) < 0.15)
                    or (abs(u1 - fx) < 0.15 and abs(u2 - fy) < 0.15)
                )

                if is_correct:
                    context.chat_data.pop("inclined_practice_active", None)
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("תרגול", callback_data="intro:practice_inclined")],
                        [InlineKeyboardButton("ראשי", callback_data="menu:main")],
                    ])
                    sent = await context.bot.send_message(
                        chat_id=chat_id,
                        text="צדקת! התוצאות שהבאת נכונים.\nאיך תרצה להמשיך?",
                        reply_markup=kb,
                    )
                    _track_sent_message(chat_id, sent)
                    return
                else:
                    active_inclined["awaiting_input"] = False
                    mag = active_inclined.get("magnitude_ton", 10.0)
                    angle = active_inclined.get("angle_deg", 30.0)
                    mag_str = f"{int(mag)}" if mag.is_integer() else f"{mag:.2f}"
                    angle_str = f"{int(angle)}" if angle.is_integer() else f"{angle:.1f}"

                    err_text = (
                        "נראה שטעית איפשהו, אולי לא הכנסת את המספרים הנכונים למחשבון.\n"
                        "זה צריך להיראות ככה:\n"
                        f"אנכי - {mag_str}sin({angle_str})\n"
                        f"צירי - {mag_str}cos({angle_str})\n"
                        "תרצה לנסות שוב או שאני יישלח את הפתרונות?"
                    )
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("אנסה שוב", callback_data="intro:inclined_try_again")],
                        [InlineKeyboardButton("הצג פתרון", callback_data="intro:inclined_show_solution")],
                    ])
                    sent = await context.bot.send_message(
                        chat_id=chat_id,
                        text=err_text,
                        reply_markup=kb,
                    )
                    _track_sent_message(chat_id, sent)
                    return
            else:
                context.chat_data["inclined_practice_active"]["awaiting_input"] = True
                try:
                    from intro.inclined_load import invalid_format_prompt_hebrew
                    format_err_text = invalid_format_prompt_hebrew()
                except ImportError:
                    format_err_text = (
                        "בשביל שאצליח להבין את התשובות שרשמת, זה צריך להיראות בנוסח הבא - מספר,מספר.\n"
                        "לדוגמא - 4.67,5"
                    )
                sent = await context.bot.send_message(
                    chat_id=chat_id,
                    text=format_err_text,
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent)
                return

    active_dist = chat_data.get("distributed_practice_active") if isinstance(chat_data, dict) else None
    if isinstance(active_dist, dict):
        if text in (
            _PERSISTENT_MAIN_LABEL,
            _START_INTRO_LABEL,
            _PERSISTENT_FORMULAS_LABEL,
            _PERSISTENT_BUY_LABEL,
            _PERSISTENT_ASSISTANT_LABEL,
            _PERSISTENT_QUOTA_LABEL,
            _PERSISTENT_BUG_REPORT_LABEL,
        ):
            context.chat_data.pop("distributed_practice_active", None)
        else:
            _track_sent_message(chat_id, update.message)
            parts = text.replace(" ", "").split(",")
            u1, u2 = None, None
            if len(parts) == 2:
                try:
                    u1 = float(parts[0])
                    u2 = float(parts[1])
                except ValueError:
                    u1, u2 = None, None

            if u1 is not None and u2 is not None:
                req_force = active_dist["equivalent_force"]
                req_dist = active_dist.get("mid_x", 0.0)

                is_correct = (
                    (abs(u1 - req_force) < 0.15 and abs(u2 - req_dist) < 0.15)
                    or (abs(u1 - req_dist) < 0.15 and abs(u2 - req_force) < 0.15)
                )

                if is_correct:
                    context.chat_data.pop("distributed_practice_active", None)
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("תרגול", callback_data="intro:practice_distributed")],
                        [InlineKeyboardButton("ראשי", callback_data="menu:main")],
                    ])
                    sent = await context.bot.send_message(
                        chat_id=chat_id,
                        text="צדקת! התוצאות שהבאת נכונים.\nאיך תרצה להמשיך?",
                        reply_markup=kb,
                    )
                    _track_sent_message(chat_id, sent)
                    return
                else:
                    active_dist["awaiting_input"] = False
                    w = active_dist["w"]
                    dist = active_dist["dist"]
                    w_str = f"{int(w)}" if w.is_integer() else f"{w:.2f}"
                    dist_str = f"{int(dist)}" if dist.is_integer() else f"{dist:.2f}"

                    err_text = (
                        "נראה שטעית איפשהו, אולי לא הכנסת את המספרים הנכונים למחשבון.\n"
                        "זה צריך להיראות ככה:\n"
                        f"כח שקול - {w_str}*{dist_str}\n"
                        f"מרחק מצד שמאל - המרחק מ-0 עד אמצע העומס\n"
                        "תרצה לנסות שוב או שאני יישלח את הפתרונות?"
                    )
                    kb = InlineKeyboardMarkup([
                        [InlineKeyboardButton("אנסה שוב", callback_data="intro:distributed_try_again")],
                        [InlineKeyboardButton("הצג פתרון", callback_data="intro:distributed_show_solution")],
                    ])
                    sent = await context.bot.send_message(
                        chat_id=chat_id,
                        text=err_text,
                        reply_markup=kb,
                    )
                    _track_sent_message(chat_id, sent)
                    return
            else:
                context.chat_data["distributed_practice_active"]["awaiting_input"] = True
                try:
                    from intro.distributed_load import invalid_format_prompt_hebrew
                    format_err_text = invalid_format_prompt_hebrew()
                except ImportError:
                    format_err_text = (
                        "בשביל שאצליח להבין את התשובות שרשמת, זה צריך להיראות בנוסח הבא - מספר,מספר.\n"
                        "לדוגמא - 4.67,5"
                    )
                sent = await context.bot.send_message(
                    chat_id=chat_id,
                    text=format_err_text,
                    reply_markup=build_persistent_keyboard(),
                )
                _track_sent_message(chat_id, sent)
                return

    if text.upper() == _GENERATED_EXERCISE_TRIGGER:
        await _deliver_generated_exercise(
            context,
            chat_id,
            user_id=telegram_user_id(update),
        )
        return

    if text == _PERSISTENT_ASSISTANT_LABEL:
        leave_session = get_solution_session(chat_id)
        if has_practice_chat_trail(chat_id) or (
            leave_session is not None and leave_session.from_practice
        ):
            await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        access = check_guide_access(telegram_user_id(update))
        if access.status != ImageAccessStatus.OK:
            _track_usage(update, "denied")
            await _reply_denied_with_purchase(
                update.message,
                context,
                chat_id,
                image_access_reply_hebrew(access),
                show_purchase=access.status != ImageAccessStatus.COOLDOWN,
            )
            return
        prompt = select_solve_mode(chat_id, SolveMode.ASSISTANT)
        _track_usage(update, "assistant")
        await _reply_text_safe(update.message, prompt)
        return


    if text in (_PERSISTENT_ADMIN_LABEL, "/admin", "מנהל"):
        user_id = telegram_user_id(update)
        if not is_admin_user(user_id):
            await update.message.reply_text("גישה נדחתה.")
            return
        await cmd_admin(update, context)
        return

    if text in (_PERSISTENT_ENGINEER_LABEL, "/engineer", "למהנדס"):
        await cmd_engineer(update, context)
        return

    if is_admin_user(telegram_user_id(update)):
        from bot.admin_bot import (
            ADMIN_KB_COUPONS,
            ADMIN_KB_OVERVIEW,
            ADMIN_KB_USERS,
            cmd_coupons,
            cmd_overview,
            cmd_users,
        )
        if text == ADMIN_KB_OVERVIEW:
            await cmd_overview(update, context)
            return
        if text in (ADMIN_KB_USERS, "רשימת משתמשים") or (
            "משתמשים" in text and len(text) < 20
        ):
            await cmd_users(update, context)
            return
        if text == ADMIN_KB_COUPONS:
            await cmd_coupons(update, context)
            return

        pending_pkg_id = context.user_data.get("admin_awaiting_custom_qty")
        if pending_pkg_id:
            if text.isdigit() and 1 <= int(text) <= 500:
                count = int(text)
                from bot.purchase import get_package
                from bot.generate_coupons import generate_coupon_codes
                pkg = get_package(pending_pkg_id)
                context.user_data.pop("admin_awaiting_custom_qty", None)
                if not pkg:
                    await update.message.reply_text("חבילה לא נמצאה.")
                    return
                codes = generate_coupon_codes(
                    count=count,
                    daily_quota=pkg.daily_quota,
                    period_days=pkg.period_days,
                )
                code_text = "\n".join(f"<code>{c}</code>" for c in codes)
                await update.message.reply_text(code_text, parse_mode="HTML")
                return
            else:
                await update.message.reply_text("אנא הכנס מספר תקין בין 1 ל-500.")
                return

        from bot.purchase import ADMIN_PACKAGE_CATALOG
        from bot.admin_bot import build_quantity_keyboard
        for pkg in ADMIN_PACKAGE_CATALOG:
            if text == pkg.label_hebrew() or text == pkg.label_admin_keyboard() or text == f"₪{pkg.price_ils}" or pkg.package_id in text:
                await update.message.reply_text(
                    f"נבחרה חבילה: <b>{pkg.label_hebrew()}</b>\nכמה קודים תרצה לייצר?",
                    reply_markup=build_quantity_keyboard(pkg.package_id),
                    parse_mode="HTML",
                )
                return

    if text == _PERSISTENT_MAIN_LABEL:
        through_mid = getattr(update.message, "message_id", None)
        uid = telegram_user_id(update)
        await _wipe_and_reset_to_main(
            update,
            context,
            chat_id=chat_id,
            user_id=uid,
            incoming_mid=int(through_mid) if through_mid is not None else None,
        )
        return

    if text == _START_INTRO_LABEL:
        leave_session = get_solution_session(chat_id)
        if has_practice_chat_trail(chat_id) or (
            leave_session is not None and leave_session.from_practice
        ):
            await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        await _send_intro_opening(context, chat_id)
        return

    if text == _PERSISTENT_FORMULAS_LABEL:
        leave_session = get_solution_session(chat_id)
        if has_practice_chat_trail(chat_id) or (
            leave_session is not None and leave_session.from_practice
        ):
            await cleanup_practice_chat(context, chat_id)
        await cleanup_formulas_chat(context, chat_id)
        await _send_formulas_menu(
            context,
            chat_id,
            user_id=telegram_user_id(update),
            message=update.message,
        )
        return
    if text == _START_STATICS_LABEL:
        await _send_main_action_menu(context, chat_id, user_id=telegram_user_id(update))
        return
    if text == _START_CENTER_OF_GRAVITY_LABEL:
        return

    clean_cmd = text.strip()
    if clean_cmd.startswith("/"):
        profile_key = clean_cmd[1:].upper()
        for key in profile_command_names():
            if key.upper() == profile_key:
                user_mid = getattr(update.message, "message_id", None)
                await _open_named_profile(context, chat_id, key, message_to_delete_id=user_mid)
                return

    if text in (_PERSISTENT_BUY_LABEL, "רכישת חבילה"):
        leave_session = get_solution_session(chat_id)
        if has_practice_chat_trail(chat_id) or (
            leave_session is not None and leave_session.from_practice
        ):
            await cleanup_practice_chat(context, chat_id)
        await _leave_formulas_chat_if_needed(context, chat_id)
        await _send_purchase_menu(context, chat_id, message=update.message)
        return

    if text == _PERSISTENT_BUG_REPORT_LABEL:
        await _leave_formulas_chat_if_needed(context, chat_id)
        await _prompt_bug_report(update.message)
        return

    if has_active_how_to_solve(context):
        await _reply_text_safe(
            update.message,
            "מעולה, כאן משתמשים בכפתור למעלה — «המשך».",
        )
        return

    if chat_id in _bug_report_prompt_chats:
        user_mid = getattr(update.message, "message_id", None)
        if user_mid:
            _bug_report_message_ids.setdefault(chat_id, []).append(int(user_mid))

        if text in (_BUG_REPORT_CANCEL, _PERSISTENT_BUG_REPORT_LABEL):
            if text == _BUG_REPORT_CANCEL:
                _bug_report_prompt_chats.discard(chat_id)
                await _cleanup_bug_report_messages(context, chat_id)
                await update.message.reply_text(
                    "הדיווח בוטל.",
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("ראשי", callback_data="menu:main")],
                    ]),
                )
                return
            # לחיצה חוזרת על הכפתור — פשוט מזכירים לכתוב, נשארים במצב הדיווח
            sent = await update.message.reply_text(
                "כתוב/י עכשיו את תיאור הבעיה, או לחץ/י «ביטול».",
                reply_markup=build_bug_report_cancel_keyboard(),
            )
            if sent and getattr(sent, "message_id", None):
                _bug_report_message_ids.setdefault(chat_id, []).append(int(sent.message_id))
            return

        _bug_report_prompt_chats.discard(chat_id)
        await _cleanup_bug_report_messages(context, chat_id)
        user = update.effective_user
        report = _bug_report_admin_text(
            user_id=telegram_user_id(update),
            chat_id=chat_id,
            username=user.username if user else None,
            first_name=user.first_name if user else None,
            report_text=text,
        )
        sent = await _forward_bug_report_via_admin_bot(
            report, fallback_bot=context.bot
        )
        _track_usage(update, "bug")
        kb_done = InlineKeyboardMarkup([
            [InlineKeyboardButton("ראשי", callback_data="menu:main")],
        ])
        if sent:
            await update.message.reply_text(
                "תודה! הדיווח נשלח לצוות. נטפל בזה בהקדם.",
                reply_markup=kb_done,
            )
        else:
            log.warning("Bug report could not be delivered (chat=%s)", chat_id)
            await update.message.reply_text(
                "קיבלנו את הדיווח מקומית, אבל השליחה לצוות נכשלה זמנית. "
                "נסי/ה שוב עוד רגע או כתוב/י לנו בוואטסאפ אם דחוף.",
                reply_markup=kb_done,
            )
        return

    if text == _PERSISTENT_QUOTA_LABEL:
        await _leave_formulas_chat_if_needed(context, chat_id)
        await cmd_quota(update, context)
        return

    if is_draft_pending(chat_id):
        from bot.draft_session import get_add_load_wizard_state, register_draft_cleanup_id
        wizard_state = get_add_load_wizard_state(chat_id)
        if wizard_state:
            user_mid = int(update.message.message_id) if update.message else None
            if user_mid:
                register_draft_cleanup_id(chat_id, user_mid)
            handled = await _apply_add_load_wizard_text(
                context, chat_id, text, wizard_state, user_mid
            )
            if handled:
                return

        if is_approval_message(text):
            # לפני approve — ids למחיקה (בלי תמונת מקור של המשתמש)
            ref = get_draft_message_ref(chat_id)
            msg_id = ref[1] if ref else None
            cleanup_ids = get_draft_cleanup_message_ids(
                chat_id, keep_user_source=True
            )
            if msg_id is not None:
                cleanup_ids.append(int(msg_id))
            if update.message is not None:
                cleanup_ids.append(int(update.message.message_id))
            cleanup_ids = list(dict.fromkeys(cleanup_ids))
            draft_result = handle_draft_text(chat_id, text)
            if draft_result.handled and draft_result.approved:
                access = check_solution_entry_access(telegram_user_id(update))
                if access.status != ImageAccessStatus.OK:
                    _track_usage(update, "denied")
                    await _reply_denied_with_purchase(
                        update.message,
                        context,
                        chat_id,
                        image_access_reply_hebrew(access),
                        show_purchase=access.status != ImageAccessStatus.COOLDOWN,
                    )
                    return
                extracted = draft_result.extracted or get_stored_vision_extracted(chat_id) or {}
                if (draft_result.solved or {}).get("result"):
                    await wipe_draft_conversation(
                        context, chat_id, message_ids=cleanup_ids
                    )
                    set_draft_edit(chat_id, None)
                    set_pending_bank_exercise(chat_id, _GENERATED_EXERCISE_ID, extracted)
                    sent = await context.bot.send_message(
                        chat_id=chat_id,
                        text="איך תרצה/י לפתור את התרגיל?",
                        reply_markup=build_bank_solve_mode_keyboard(),
                    )
                    _track_sent_message(chat_id, sent)
                    return
            return

        extracted = get_stored_vision_extracted(chat_id) or {}
        user_mid = int(update.message.message_id) if update.message else None
        register_draft_cleanup_id(chat_id, user_mid)

        edit = get_draft_edit(chat_id)
        if edit:
            handled = await _apply_pending_edit(
                context,
                chat_id,
                text,
                pending_edit=edit,
                user_message_id=user_mid,
            )
            if handled:
                return

        err_msg = await _reply_text_safe(
            update.message,
            "כדי לערוך את הטיוטה השתמש/י בכפתורים שמתחתיה, או שלח/י תמונה חדשה.",
        )
        if err_msg is not None:
            register_draft_cleanup_id(chat_id, getattr(err_msg, "message_id", None))
        return

    if COUPON_ACCESS_ENABLED:
        in_coupon_prompt = chat_id in _coupon_prompt_chats
        if in_coupon_prompt or looks_like_coupon_code(text):
            if in_coupon_prompt:
                _coupon_prompt_chats.discard(chat_id)
            result = redeem_coupon(text, telegram_user_id(update))
            if result.status == RedeemStatus.OK:
                _track_usage(update, "coupon")
            await _reply_text_safe(
                update.message,
                redeem_reply_hebrew(result),
            )
            return

    await _reply_text_safe(
        update.message,
        IMAGE_ONLY_TEXT_REPLY,
    )



async def reply_from_vision_extract(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    image_bytes: bytes,
    mime_type: str,
) -> None:
    """מסלול סינכרוני (VISION_ASYNC_ENABLED=0) — מחכה עד סיום החילוץ."""
    if not update.message:
        return

    chat_id = telegram_chat_id(update)
    stop_typing = asyncio.Event()
    typing_task = asyncio.create_task(typing_while_waiting(context, chat_id, stop_typing))

    reply: str | None = None
    use_draft = False
    extracted_partial: dict | None = None
    try:
        result = await run_vision_extract(chat_id, image_bytes, mime_type)
        use_draft = result.use_draft
        extracted_partial = result.extracted
        reply = result.reply
        log.info("Vision extract chat %s OK (sync)", chat_id)
    except Exception as exc:
        log.warning("Vision extract failed: %s", exc)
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
                "• ודא שכל המספרים, החצים והסמכים בתוך המסגרת"
            )
    finally:
        stop_typing.set()
        typing_task.cancel()

    if use_draft and extracted_partial is not None:
        if reply:
            ready_msg = await _reply_text_safe(update.message, reply)
            register_draft_cleanup_id(chat_id, getattr(ready_msg, "message_id", None))
        await send_draft_with_keyboard(
            update.message, context, chat_id, extracted_partial
        )
        return

    if reply is None:
        reply = "לא הצלחתי לעבד את התמונה."

    if len(reply) > 4000:
        reply = reply[:3997] + "..."
    await _reply_text_safe(update.message, reply)


async def on_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return

    chat_id = telegram_chat_id(update)
    msg_id = int(update.message.message_id)
    dedup_key = (chat_id, msg_id)
    now = time.monotonic()
    prev = _recent_image_keys.get(dedup_key)
    if prev is not None and now - prev < _IMAGE_DEDUP_SEC:
        log.info("Skipping duplicate image update chat=%s msg=%s", chat_id, msg_id)
        return
    _recent_image_keys[dedup_key] = now
    if len(_recent_image_keys) > 500:
        cutoff = now - _IMAGE_DEDUP_SEC
        for key, ts in list(_recent_image_keys.items()):
            if ts < cutoff:
                _recent_image_keys.pop(key, None)

    reload_system_instruction_if_changed()

    log.info("Image from chat %s", chat_id)

    leave_session = get_solution_session(chat_id)
    if has_practice_chat_trail(chat_id) or (
        leave_session is not None and leave_session.from_practice
    ):
        await cleanup_practice_chat(context, chat_id)
    await _leave_formulas_chat_if_needed(context, chat_id)

    pending_mode = consume_pending_solve_mode(chat_id)
    solve_mode = pending_mode or SolveMode.NOTEBOOK
    # הוספת תרגיל למאגר לא צורכת מכסה — לא שייכת לפתרון תרגיל בפועל.
    is_bank_submission = pending_mode == SolveMode.ADD_TO_BANK

    if not is_bank_submission:
        user_id = telegram_user_id(update)
        _track_usage(update, "solve")
        access = check_solution_entry_access(user_id)
        if access.status != ImageAccessStatus.OK:
            log.info(
                "Image blocked user=%s status=%s",
                user_id,
                access.status.value,
            )
            _track_usage(update, "denied")
            await _reply_denied_with_purchase(
                update.message,
                context,
                chat_id,
                image_access_reply_hebrew(access),
                show_purchase=access.status != ImageAccessStatus.COOLDOWN,
            )
            return
        log.info(
            "Image allowed user=%s phase=%s feature=%s",
            user_id,
            getattr(access.phase, "value", None),
            access.feature,
        )


    begin_image_session(chat_id, solve_mode=solve_mode)
    if DRAFT_APPROVAL_MODE and not is_bank_submission:
        set_draft_source_user_message_id(chat_id, msg_id)

    if VISION_ASYNC_ENABLED and update.message:
        await send_vision_ack(update.message)

    temp_image: TempImageFile | None = None
    try:
        temp_image = await save_message_image_to_temp(update, context)
        if is_bank_submission:
            # שומרים עותק של תמונת המקור לפני prepare_image_for_vision שמוחק אותה.
            bank_copy = temp_image.path.with_name(
                f"bank_src_{chat_id}_{msg_id}_{int(time.time() * 1000)}"
                f"{temp_image.path.suffix or '.jpg'}"
            )
            try:
                shutil.copy2(temp_image.path, bank_copy)
                set_pending_bank_submission_image(chat_id, bank_copy)
                log.info("Preserved bank submission image: %s", bank_copy.name)
            except OSError as exc:
                log.warning(
                    "Failed to preserve bank submission image chat=%s: %s",
                    chat_id,
                    exc,
                )
        temp_image = await asyncio.to_thread(prepare_image_for_vision, temp_image)
        image_bytes = temp_image.read_bytes()
        mime_type = temp_image.mime_type
        if VISION_ASYNC_ENABLED:
            schedule_vision_job(context, chat_id, image_bytes, mime_type)
        else:
            await reply_from_vision_extract(
                update,
                context,
                image_bytes,
                mime_type,
            )
    except Exception as exc:
        log.exception("Failed to process image")
        await _reply_text_safe(
            update.message,
            f"לא הצלחתי לעבד את התמונה:\n{exc}",
        )
    finally:
        if temp_image is not None:
            temp_image.cleanup()
            log.info("Deleted temp image: %s", temp_image.path.name)



async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.exception("Telegram handler error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "אירעה שגיאה פנימית. נסה לשלוח את התמונה שוב."
            )
        except Exception:
            pass


async def _deliver_package_payment(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    pkg,
    *,
    query=None,
) -> None:
    """מציג הוראות ביט — מעדיף לערוך את הודעת תפריט הרכישה במקום שלב אישור."""
    text = payment_instructions_hebrew(pkg)
    keyboard = build_payment_keyboard()
    message = getattr(query, "message", None) if query is not None else None
    if message is not None:
        try:
            await message.edit_text(
                text,
                reply_markup=keyboard,
                parse_mode="HTML",
            )
            return
        except BadRequest as exc:
            log.debug("Package payment edit failed chat=%s: %s", chat_id, exc)
        await _delete_callback_message(query)
    await _send_text_safe(
        context,
        chat_id,
        text,
        reply_markup=keyboard,
        parse_mode="HTML",
    )


async def _send_purchase_menu(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    *,
    message=None,
) -> None:
    text = purchase_menu_intro_hebrew()
    keyboard = build_purchase_menu_keyboard()
    try:
        if message is not None:
            await message.reply_text(
                text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
        else:
            await context.bot.send_message(
                chat_id=chat_id,
                text=text,
                reply_markup=keyboard,
                parse_mode="Markdown",
            )
    except BadRequest:
        if message is not None:
            await message.reply_text(text, reply_markup=keyboard)
        else:
            await context.bot.send_message(
                chat_id=chat_id, text=text, reply_markup=keyboard
            )


async def on_buy_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query or not query.data:
        return
    parsed = parse_buy_callback(query.data)
    if parsed is None:
        await query.answer()
        return
    action, arg = parsed

    chat_id = query.message.chat_id if query.message else telegram_chat_id(update)
    leave_session = get_solution_session(chat_id)
    if has_practice_chat_trail(chat_id) or (
        leave_session is not None and leave_session.from_practice
    ):
        await cleanup_practice_chat(context, chat_id)
    await _leave_formulas_chat_if_needed(context, chat_id)

    if action == "cancel":
        await query.answer()
        await _delete_callback_message(query)
        await _send_text_safe(context, chat_id, "הפעולה בוטלה.")
        return

    if action == "menu":
        _track_usage(update, "buy")
        await query.answer()
        await _delete_callback_message(query)
        await _send_purchase_menu(context, chat_id)
        return

    if action in ("pkg", "confirm"):
        pkg = get_package(arg)
        if pkg is None:
            await query.answer("החבילה לא נמצאה", show_alert=True)
            return
        _track_usage(update, "pay")
        await query.answer()
        await _deliver_package_payment(context, chat_id, pkg, query=query)
        return


