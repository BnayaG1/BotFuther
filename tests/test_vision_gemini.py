# -*- coding: utf-8 -*-
"""מסלול גוגל בשני סוכנים: שער -> חילוץ (thinking נמוך), בלי גיבוי."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from bot import vision_gemini, vision_queue
from bot.vision_draft import DraftExtraction, DraftLoad, DraftSupport, ExtractionOutcome


def _extraction() -> DraftExtraction:
    return DraftExtraction(
        beam_length=6.0,
        length_unit="m",
        supports=[DraftSupport(type="pin", x=0.0), DraftSupport(type="roller", x=6.0)],
        loads=[
            DraftLoad(
                type="point",
                description=None,
                x=3.0,
                x_end=None,
                magnitude=10.0,
                unit="kN",
                direction="down",
                angle_deg=None,
                shape=None,
            )
        ],
    )


def _png() -> bytes:
    from io import BytesIO

    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (40, 20), "white").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def stub_clients(monkeypatch):
    monkeypatch.setattr(vision_gemini, "_client", lambda names, label: object())


def test_not_statics_stops_before_extraction(monkeypatch, stub_clients):
    calls = []

    def fake_call(client, *, model, schema, **kwargs):
        calls.append(model)
        return vision_gemini.GeminiGateVerdict(is_statics=False, reason="selfie")

    monkeypatch.setattr(vision_gemini, "_structured_call", fake_call)
    outcome = vision_gemini.analyze_exercise_image_gemini(_png(), "image/png")
    assert outcome.status == "not_statics"
    assert outcome.message == vision_gemini.MSG_NOT_STATICS_GEMINI
    assert outcome.extracted is None
    assert calls == [vision_gemini.GEMINI_GATE_MODEL]


def test_statics_runs_extraction_with_low_thinking(monkeypatch, stub_clients):
    seen = []

    def fake_call(client, *, model, schema, thinking_level=None, **kwargs):
        seen.append((model, thinking_level))
        if schema is vision_gemini.GeminiGateVerdict:
            return vision_gemini.GeminiGateVerdict(is_statics=True, reason="beam")
        return _extraction()

    monkeypatch.setattr(vision_gemini, "_structured_call", fake_call)
    outcome = vision_gemini.analyze_exercise_image_gemini(_png(), "image/png")
    assert outcome.status == "ready"
    assert outcome.extracted["beam"]["L"] == 6.0
    assert seen[0] == (vision_gemini.GEMINI_GATE_MODEL, None)
    assert seen[1] == (vision_gemini.GEMINI_EXTRACT_MODEL, "low")


def test_structured_call_sends_thinking_level_and_schema():
    captured = {}

    class FakeModels:
        def generate_content(self, *, model, contents, config):
            captured["model"] = model
            captured["config"] = config
            return SimpleNamespace(text=_extraction().model_dump_json())

    client = SimpleNamespace(models=FakeModels())
    result = vision_gemini._structured_call(
        client,
        model="models/gemini-4-neon",
        system="sys",
        image=vision_gemini._prepare_image(_png(), "image/png"),
        schema=DraftExtraction,
        max_tokens=100,
        thinking_level="low",
    )
    assert result.beam_length == 6.0
    assert captured["model"] == "gemini-4-neon"
    assert captured["config"].thinking_config.thinking_level.value == "LOW"
    assert captured["config"].response_mime_type == "application/json"


def test_missing_key_raises(monkeypatch):
    monkeypatch.setattr(vision_gemini, "env", lambda *names: None)
    with pytest.raises(ValueError):
        vision_gemini._client(("GEMINI_GATE_API_KEY",), "השער")


def test_queue_propagates_gemini_failure(monkeypatch):
    def boom(image_bytes, mime_type):
        raise RuntimeError("503")

    monkeypatch.setattr(vision_queue, "analyze_exercise_image_gemini", boom)
    with pytest.raises(RuntimeError):
        asyncio.run(vision_queue._run_vision_extract_inner(1, b"x", "image/png"))


def test_queue_not_statics_returns_message(monkeypatch):
    monkeypatch.setattr(
        vision_queue,
        "analyze_exercise_image_gemini",
        lambda image_bytes, mime_type: ExtractionOutcome("not_statics", "msg"),
    )
    result = asyncio.run(vision_queue._run_vision_extract_inner(1, b"x", "image/png"))
    assert result.reply == "msg"
    assert not result.use_draft
