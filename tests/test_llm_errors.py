"""The provider bills an answer it cut off or refused; the error carries what was used."""

from types import SimpleNamespace

import pytest

from nestlog.core.llm import AnalysisError, AnalysisInput, AnthropicAnalyst


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


def analyst_answering(stop_reason, text):
    message = SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=60000, output_tokens=16000),
    )
    analyst = AnthropicAnalyst(api_key="test", model="claude-opus-5-5")
    messages = SimpleNamespace(  # both, so this holds whether the call streams or not
        create=lambda **request: message,
        stream=lambda **request: FakeStream(message),
    )
    analyst.client = SimpleNamespace(beta=SimpleNamespace(messages=messages))
    return analyst


@pytest.mark.parametrize(
    ("stop_reason", "text", "error"),
    [
        ("max_tokens", '{"summ', "cut off"),
        ("refusal", "", "declined"),
        ("end_turn", "not json", "not valid JSON"),
    ],
)
def test_an_unusable_answer_reports_its_usage(stop_reason, text, error):
    analyst = analyst_answering(stop_reason, text)

    with pytest.raises(AnalysisError, match=error) as raised:
        analyst.analyse(AnalysisInput(text="Haus"))

    assert raised.value.model == "claude-opus-5-5"
    assert raised.value.usage["input_tokens"] == 60000
    assert raised.value.usage["output_tokens"] == 16000
