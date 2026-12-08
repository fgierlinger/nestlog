from types import SimpleNamespace

import pytest

from nestlog.core.llm import (
    SCHEMA,
    AnalysisError,
    AnalysisInput,
    AnthropicAnalyst,
    build_request,
)


def make_input(images=2):
    return AnalysisInput(text="## Haus\nHaus am Bach", images=[b"\xff\xd8jpeg"] * images)


def test_request_asks_for_structured_json_with_high_effort():
    request = build_request(make_input(), "claude-opus-5-5")

    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"] == {
        "effort": "high",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert set(SCHEMA["required"]) == {
        "summary",
        "questions_for_makler",
        "advice",
        "verdict",
        "verdict_reason",
        "verdict_explanation",
        "valuation",
        "facts",
        "address",
    }
    assert SCHEMA["properties"]["verdict"]["enum"] == ["+", "~", "-"]
    assert SCHEMA["additionalProperties"] is False


def test_photos_come_before_the_text_as_base64_jpeg():
    content = build_request(make_input(images=2), "claude-opus-5-5")["messages"][0]["content"]

    assert [block["type"] for block in content] == ["image", "image", "text"]
    assert content[0]["source"] == {
        "type": "base64",
        "media_type": "image/jpeg",
        "data": "/9hqcGVn",
    }
    assert content[2]["text"].startswith("## Haus")


def test_system_prompt_asks_for_the_language_of_the_source():
    system = build_request(make_input(), "claude-opus-5-5")["system"]

    assert "same language as the listing" in system


def test_refusal_fallback_only_where_the_model_offers_one():
    opus = build_request(make_input(), "claude-opus-5-5")
    haiku = build_request(make_input(), "claude-haiku-5-5")

    assert opus["fallbacks"] == "default"
    assert opus["betas"] == ["server-side-fallback-2026-07-01"]
    assert "fallbacks" not in haiku and "betas" not in haiku


def test_the_valuation_assumptions_are_part_of_the_answer():
    valuation = SCHEMA["properties"]["valuation"]

    assert "valuation" in SCHEMA["required"]
    assert set(valuation["required"]) == {
        "land_price_eur_m2",
        "land_price_reason",
        "construction_cost_eur_m2",
        "construction_cost_reason",
        "condition_factor",
        "condition_factor_reason",
    }
    assert valuation["properties"]["land_price_eur_m2"]["anyOf"] == [
        {"type": "number"},
        {"type": "null"},
    ]
    assert valuation["additionalProperties"] is False


def test_each_valuation_reason_comes_before_its_number():
    order = list(SCHEMA["properties"]["valuation"]["properties"])

    for name, reason in [
        ("land_price_eur_m2", "land_price_reason"),
        ("construction_cost_eur_m2", "construction_cost_reason"),
        ("condition_factor", "condition_factor_reason"),
    ]:
        assert order.index(reason) < order.index(name), name
    assert list(SCHEMA["properties"]["valuation"]["required"]) == order


def test_pdfs_come_first_as_documents_with_their_names():
    request = build_request(
        AnalysisInput(text="Haus", images=[b"jpeg"], documents=[("Exposé.pdf", b"%PDF")]),
        "claude-opus-5-5",
    )

    content = request["messages"][0]["content"]
    assert [block["type"] for block in content] == ["document", "image", "text"]
    assert content[0]["title"] == "Exposé.pdf"
    assert content[0]["source"] == {
        "type": "base64",
        "media_type": "application/pdf",
        "data": "JVBERg==",
    }


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


def analyst_answering(stop_reason, text='{"summary": "ok"}'):
    message = SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=1, output_tokens=1),
    )
    analyst = AnthropicAnalyst(api_key="test", model="claude-opus-5-5")
    sent = []

    def stream(**request):
        sent.append(request)
        return FakeStream(message)

    analyst.client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    return analyst, sent


def test_the_answer_is_streamed_with_room_for_long_thinking():
    analyst, sent = analyst_answering("end_turn")

    reply = analyst.analyse(make_input())

    assert reply.data == {"summary": "ok"}
    assert sent[0]["max_tokens"] == 64000


def test_a_cut_off_answer_is_still_reported():
    analyst, _ = analyst_answering("max_tokens", text='{"summ')

    with pytest.raises(AnalysisError, match="cut off"):
        analyst.analyse(make_input())
