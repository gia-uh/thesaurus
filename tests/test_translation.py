from __future__ import annotations

import pytest

from thesaurus.compiler.schemas import TranslatedText, TranslationBatch, TranslationRequest
from thesaurus.compiler.services import LingoTranslator


class FakeLLM:
    def __init__(self, batch: TranslationBatch) -> None:
        self.batch = batch

    async def create(self, model, messages, **kwargs):
        return self.batch


def translator_with(batch: TranslationBatch) -> LingoTranslator:
    translator = object.__new__(LingoTranslator)
    translator._llm = FakeLLM(batch)
    return translator


async def test_translation_accepts_exact_keys() -> None:
    translator = translator_with(
        TranslationBatch(items=[TranslatedText(key="text", text="Hello")])
    )
    request = TranslationRequest(
        texts={"text": "Hola"},
        source_language="es",
        target_language="en",
    )

    assert await translator.translate(request) == {"text": "Hello"}


async def test_translation_recovers_when_model_echoes_source_as_key() -> None:
    translator = translator_with(
        TranslationBatch(
            items=[TranslatedText(key="Pabellón de robótica", text="Robotics pavilion")]
        )
    )
    request = TranslationRequest(
        texts={"text": "Pabellón de robótica"},
        source_language="es",
        target_language="en",
    )

    assert await translator.translate(request) == {"text": "Robotics pavilion"}


async def test_translation_falls_back_to_order() -> None:
    translator = translator_with(
        TranslationBatch(
            items=[
                TranslatedText(key="x", text="One"),
                TranslatedText(key="y", text="Two"),
            ]
        )
    )
    request = TranslationRequest(
        texts={"first": "Uno", "second": "Dos"},
        source_language="es",
        target_language="en",
    )

    assert await translator.translate(request) == {
        "first": "One",
        "second": "Two",
    }


async def test_translation_still_rejects_missing_items() -> None:
    translator = translator_with(
        TranslationBatch(items=[TranslatedText(key="x", text="One")])
    )
    request = TranslationRequest(
        texts={"first": "Uno", "second": "Dos"},
        source_language="es",
        target_language="en",
    )

    with pytest.raises(ValueError, match="omitted keys"):
        await translator.translate(request)
