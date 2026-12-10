# -*- coding: utf-8 -*-
"""מסלול גוגל בשני סוכנים לתמונת תרגיל: שער מהיר -> חילוץ ברמת חשיבה נמוכה -> ולידציה -> טיוטה.

סוכן 1 (GEMINI_GATE_MODEL): בודק רק אם התמונה היא תרגיל סטטיקה. אם לא — הודעה למשתמש והעיבוד נגמר.
סוכן 2 (GEMINI_EXTRACT_MODEL, thinking_level נמוך): שולף את הנתונים לסכמה קשיחה.
הוולידציה ובניית הטיוטה: ``build_draft_from_extraction`` ב-``bot/vision_draft.py``.
"""
from __future__ import annotations

import logging
import time
from io import BytesIO

from google import genai
from google.genai import types
from PIL import Image
from pydantic import BaseModel

from bot.config import (
    GEMINI_EXTRACT_KEY_NAMES,
    GEMINI_EXTRACT_MODEL,
    GEMINI_EXTRACT_THINKING_LEVEL,
    GEMINI_GATE_KEY_NAMES,
    GEMINI_GATE_MODEL,
    GEMINI_TWO_STAGE_IMAGE_MAX_PX,
    GEMINI_TWO_STAGE_TIMEOUT_MS,
)
from bot.env import env, normalize_model_id
from bot.prompt_loader import load_prompt_text
from bot.vision_draft import DraftExtraction, ExtractionOutcome, build_draft_from_extraction

log = logging.getLogger("beam_telegram_bot")

MSG_NOT_STATICS_GEMINI = (
    "התמונה שנשלחה אינה תרגיל בסטטיקה, ולכן אני לא יכול לעזור בה.\n"
    "שלח/י תמונה של קורה עם סמכים ועומסים."
)

_USER_TEXT = "Analyze this image."


class GeminiGateVerdict(BaseModel):
    is_statics: bool
    reason: str


def _client(key_names: tuple[str, ...], label: str) -> genai.Client:
    api_key = env(*key_names)
    if not api_key:
        raise ValueError(f"חסר מפתח גוגל לסוכן {label}: הגדר אחד מ-{', '.join(key_names)}")
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            api_version="v1beta",
            timeout=GEMINI_TWO_STAGE_TIMEOUT_MS,
        ),
    )


def _prepare_image(image_bytes: bytes, mime_type: str) -> types.Part:
    """מקטין רק אם הצלע הארוכה גדולה מהמקסימום; אף פעם לא מגדיל."""
    try:
        with Image.open(BytesIO(image_bytes)) as img:
            longest = max(img.size)
            if longest > GEMINI_TWO_STAGE_IMAGE_MAX_PX:
                scale = GEMINI_TWO_STAGE_IMAGE_MAX_PX / float(longest)
                small = img.convert("RGB").resize(
                    (max(1, int(img.width * scale)), max(1, int(img.height * scale))),
                    Image.Resampling.LANCZOS,
                )
                buf = BytesIO()
                small.save(buf, format="JPEG", quality=90)
                image_bytes, mime_type = buf.getvalue(), "image/jpeg"
    except OSError as exc:
        log.warning("Gemini image downscale skipped: %s", exc)
    return types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/jpeg")


def _structured_call(
    client: genai.Client,
    *,
    model: str,
    system: str,
    image: types.Part,
    schema: type[BaseModel],
    max_tokens: int,
    thinking_level: str | None = None,
):
    """קריאה אחת עם פלט JSON קשיח; האימות הסופי ב-pydantic."""
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_schema=schema,
        max_output_tokens=max_tokens,
        thinking_config=(
            types.ThinkingConfig(thinking_level=thinking_level.upper()) if thinking_level else None
        ),
    )
    response = client.models.generate_content(
        model=normalize_model_id(model),
        contents=[image, _USER_TEXT],
        config=config,
    )
    text = (response.text or "").strip()
    if not text:
        raise ValueError("Gemini returned empty content")
    return schema.model_validate_json(text)


def analyze_exercise_image_gemini(image_bytes: bytes, mime_type: str) -> ExtractionOutcome:
    """שער -> (רק אם עבר) חילוץ -> ולידציה. סינכרוני; להריץ ב-to_thread. זורק חריגה בכשל גוגל."""
    image = _prepare_image(image_bytes, mime_type)

    started = time.monotonic()
    gate = _structured_call(
        _client(GEMINI_GATE_KEY_NAMES, "השער"),
        model=GEMINI_GATE_MODEL,
        system=load_prompt_text("vision/gemini_gate.txt"),
        image=image,
        schema=GeminiGateVerdict,
        max_tokens=500,
    )
    log.info(
        "Gemini gate (%s) %.1fs: %s",
        GEMINI_GATE_MODEL,
        time.monotonic() - started,
        gate.model_dump(),
    )
    if not gate.is_statics:
        return ExtractionOutcome("not_statics", MSG_NOT_STATICS_GEMINI)

    started = time.monotonic()
    extraction = _structured_call(
        _client(GEMINI_EXTRACT_KEY_NAMES, "החילוץ"),
        model=GEMINI_EXTRACT_MODEL,
        system=load_prompt_text("vision/gemini_extract.txt"),
        image=image,
        schema=DraftExtraction,
        max_tokens=8000,
        thinking_level=GEMINI_EXTRACT_THINKING_LEVEL or None,
    )
    log.info(
        "Gemini extraction (%s, thinking=%s) %.1fs: %s",
        GEMINI_EXTRACT_MODEL,
        GEMINI_EXTRACT_THINKING_LEVEL,
        time.monotonic() - started,
        extraction.model_dump(),
    )
    return build_draft_from_extraction(extraction)
