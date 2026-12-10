# -*- coding: utf-8 -*-
"""
טעינת קבצי פרומפט — bot/prompts/.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("beam_telegram_bot")

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"


def load_prompt_text(relative_path: str) -> str:
    path = PROMPTS_DIR / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file missing: {path}")
    return path.read_text(encoding="utf-8").strip()


@lru_cache(maxsize=64)
def _cached_prompt(relative_path: str) -> str:
    return load_prompt_text(relative_path)


def get_statics_iron_rules_summary() -> str:
    return (
        "חוקי ברזל: פירוק וקטורים ראשון (Fx=F·cosα, Fy=F·sinα); "
        "N←קפיצה למעלה, →למטה; M↻למעלה, ↺למטה; "
        "עומס מרוכז→Q קבוע/M לינארי; UDL→Q לינארי/M פרבולי; "
        "שטחים: משולש b·h/2, טרפז h(b1+b2)/2, M_max=Q²/(2q)."
    )


# --- Vision (English) ---

STEP_1_KEY = "STEP_1_BEAM_GEOMETRY"


def invalidate_prompt_cache() -> None:
    _cached_prompt.cache_clear()
