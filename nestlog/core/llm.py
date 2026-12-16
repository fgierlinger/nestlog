"""The LLM behind the analysis. Anthropic for now; another provider gets its own Analyst."""

import base64
import json
from dataclasses import dataclass, field

import anthropic

NUMBER = {"anyOf": [{"type": "number"}, {"type": "null"}]}
TEXT = {"type": "string"}


def _fact(value_type: dict) -> dict:
    return {
        "type": "object",
        "properties": {"value": value_type, "found_in": {"type": "string"}},
        "required": ["value", "found_in"],
        "additionalProperties": False,
    }


SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "questions_for_makler": {"type": "array", "items": {"type": "string"}},
        "advice": {"type": "array", "items": {"type": "string"}},
        "verdict": {"type": "string", "enum": ["+", "~", "-"]},
        "verdict_reason": {"type": "string"},
        "verdict_explanation": {"type": "string"},
        "valuation": {
            "type": "object",
            "properties": {
                # Each reason before its number: the model reasons first, then commits.
                "land_price_reason": {"type": "string"},
                "land_price_eur_m2": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                "construction_cost_reason": {"type": "string"},
                "construction_cost_eur_m2": {"type": "number"},
                "condition_factor_reason": {"type": "string"},
                "condition_factor": {"type": "number"},
            },
            "required": [
                "land_price_reason",
                "land_price_eur_m2",
                "construction_cost_reason",
                "construction_cost_eur_m2",
                "condition_factor_reason",
                "condition_factor",
            ],
            "additionalProperties": False,
        },
        "facts": {
            "type": "object",
            "properties": {
                "living_area_m2": _fact(NUMBER),
                "plot_area_m2": _fact(NUMBER),
                "rooms": _fact(NUMBER),
                "year_built": _fact({"anyOf": [{"type": "integer"}, {"type": "null"}]}),
                "heating": _fact(TEXT),
                "hwb": _fact(NUMBER),
                "asking_price_eur": _fact(NUMBER),
                "contact_company": _fact(TEXT),
                "contact_person": _fact(TEXT),
                "contact_phone": _fact(TEXT),
                "contact_email": _fact(TEXT),
            },
            "required": [
                "living_area_m2",
                "plot_area_m2",
                "rooms",
                "year_built",
                "heating",
                "hwb",
                "asking_price_eur",
                "contact_company",
                "contact_person",
                "contact_phone",
                "contact_email",
            ],
            "additionalProperties": False,
        },
        "address": {
            "type": "object",
            "properties": {"found_in": {"type": "string"}, "address": {"type": "string"}},
            "required": ["found_in", "address"],
            "additionalProperties": False,
        },
    },
    "required": [
        "summary",
        "questions_for_makler",
        "advice",
        "verdict",
        "verdict_reason",
        "verdict_explanation",
        "valuation",
        "facts",
        "address",
    ],
    "additionalProperties": False,
}

SYSTEM = """\
You help a couple who are looking for a house to buy in Austria. You receive what is \
known about one house: the listing (text and photos, which may include floor plans and \
the energy certificate), documents from the makler (exposé, floor plans, energy \
certificate; long ones only in part) or, for a court auction, the court expert's \
valuation report (Gutachten) with the auction's data, the mails with the makler, facts \
and notes the couple entered, their own notes from calls and viewings with their photos \
(these come first among the images and often show what the listing photos leave out: weigh them \
accordingly), the price history, and their search criteria.

Write every text field in the same language as the listing (usually German).

- summary: what this house is, in a few sentences, including anything notable from the \
photos or floor plans.
- questions_for_makler: concrete questions the couple should ask the agent; things the \
listing leaves open or that look doubtful.
- advice: advice for the couple and what to look for, for example at a viewing.
- verdict: "+" if the house fits the search criteria well, "~" if it is mixed or too \
much is unknown, "-" if it does not fit. A deal-breaker makes the verdict "-" unless \
the information shows a way around it.
- verdict_reason: one sentence.
- verdict_explanation: the reasoning against each relevant criterion.

- valuation: assumptions for a simplified Sachwert estimate (land value + building \
value). Each reason is one short phrase (at most about 15 words) that names the basis \
for the number, and the number must match it:
  - construction_cost_eur_m2: what building this house new would cost per m² of living \
area, for its type and standard in its region today.
  - condition_factor: the share of that new-build value the existing building still has \
(0 to 1), from its age, condition and renovations as far as known.
  - land_price_eur_m2: only when no official land price is given; otherwise null.

- facts: the key facts as stated in the listing, a mail or a document, each with \
found_in: "listing", the date of the mail as dd.mm.yyyy, or the document's file name. \
When a fact is not stated, value is null ("" for heating) and found_in is "". \
living_area_m2 is the Wohnfläche or Wohnnutzfläche; plot_area_m2 only the plot \
(Grundstücksfläche), not a garden or terrace that belongs to a flat or a share; rooms \
counted as the listing does; heating in a few words (for example "Fußbodenheizung, \
Luftwärmepumpe"); hwb the HWB in kWh/m²a from the energy certificate; \
asking_price_eur the purchase price (Kaufpreis) without fees; contact_company, \
contact_person, contact_phone and contact_email the selling estate agent (makler) for \
this house, as given in a document, a signature or the listing ("" when not stated; \
never the couple's own details).

- address: only when a mail or document names the exact address of this house, with \
street and house number (for example "Wiesengasse 16, 9020 Klagenfurt"): the address \
with postcode and town, as written there; found_in is the date of that mail as \
dd.mm.yyyy or the document's file name, nothing else. The listing's approximate \
location does not count. Otherwise both are empty strings.

Base everything on the information given. Say when something is unknown rather than \
assuming it.
"""

# Models with a server-side refusal fallback (Haiku has none).
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
# Thinking counts against this limit, and mails and PDFs make the model think longer.
# A limit this large needs streaming, or the HTTP request times out.
MAX_TOKENS = 64000


@dataclass
class AnalysisInput:
    text: str
    images: list[bytes] = field(default_factory=list)
    documents: list[tuple[str, bytes]] = field(default_factory=list)  # (name, PDF)


@dataclass
class AnalystReply:
    data: dict
    model: str
    usage: dict


class AnalysisError(Exception):
    """The analysis could not be made; the message is shown on the house.

    `model` and `usage` are set when the provider answered (and billed) but the answer
    could not be used, so the cost can still be recorded.
    """

    def __init__(self, message: str, *, model: str = "", usage: dict | None = None):
        super().__init__(message)
        self.model = model
        self.usage = usage or {}


def build_request(analysis_input: AnalysisInput, model: str) -> dict:
    images = [
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.standard_b64encode(image).decode("ascii"),
            },
        }
        for image in analysis_input.images
    ]
    pdfs = [
        {
            "type": "document",
            "title": name,
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(data).decode("ascii"),
            },
        }
        for name, data in analysis_input.documents
    ]
    request = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "output_config": {"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [
            {
                "role": "user",
                "content": [*pdfs, *images, {"type": "text", "text": analysis_input.text}],
            }
        ],
    }
    if model in FALLBACK_MODELS:
        request["betas"] = ["server-side-fallback-2026-07-01"]
        request["fallbacks"] = "default"
    return request


class AnthropicAnalyst:
    def __init__(self, api_key: str, model: str):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def analyse(self, analysis_input: AnalysisInput) -> AnalystReply:
        request = build_request(analysis_input, self.model)
        try:
            with self.client.beta.messages.stream(**request) as stream:
                response = stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise AnalysisError("The API key was not accepted.") from error
        except anthropic.RateLimitError as error:
            raise AnalysisError("Rate limited by the provider; try again later.") from error
        except anthropic.APIStatusError as error:
            raise AnalysisError(
                f"The provider answered with an error ({error.status_code})."
            ) from error
        except anthropic.APIConnectionError as error:
            raise AnalysisError("Could not reach the provider.") from error
        model, usage = response.model, _usage(response.usage)
        if response.stop_reason == "refusal":
            raise AnalysisError(
                "The model declined to analyse this house.", model=model, usage=usage
            )
        if response.stop_reason == "max_tokens":
            raise AnalysisError(
                "The answer was too long and got cut off.", model=model, usage=usage
            )
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except ValueError as error:
            raise AnalysisError(
                "The answer was not valid JSON.", model=model, usage=usage
            ) from error
        return AnalystReply(data=data, model=model, usage=usage)


def _usage(usage) -> dict:
    return {
        "input_tokens": usage.input_tokens or 0,
        "output_tokens": usage.output_tokens or 0,
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_creation_input_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }


# A first look at a court auction: is it worth a closer look? Cheap on purpose.
AUCTION_MODEL = "claude-haiku-5-5"
AUCTION_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["+", "~", "-"]},
        "verdict_reason": {"type": "string"},
    },
    "required": ["verdict", "verdict_reason"],
    "additionalProperties": False,
}
AUCTION_SYSTEM = """\
You help a couple who are looking for a house to buy in Austria. You receive their search \
criteria and one upcoming court auction (Zwangsversteigerung) from the Ediktsdatei: what \
the court's edict says about the property, with the Schätzwert (the court expert's \
valuation) and the Geringstes Gebot (the lowest bid the court accepts; usually half the \
Schätzwert, and the final price often ends up well above it).

Decide whether the couple should take a closer look:
- verdict: "+" if it fits the criteria well, "~" if it is mixed or too much is unknown, \
"-" if it clearly does not fit (wrong region, wrong kind of property, a deal-breaker, or \
even the Geringstes Gebot is beyond their budget). Judge the region from the postcode \
and town.
- verdict_reason: one short sentence in German that names the deciding point.

Base everything on the information given; the edict is often brief.
"""


class AuctionJudge:
    """Gives a court auction a first verdict against the search criteria."""

    def __init__(self, api_key: str, model: str = AUCTION_MODEL):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.model = model

    def judge(self, text: str) -> AnalystReply:
        try:
            response = self.client.messages.create(
                model=self.model,
                max_tokens=1024,
                system=AUCTION_SYSTEM,
                output_config={"format": {"type": "json_schema", "schema": AUCTION_SCHEMA}},
                messages=[{"role": "user", "content": text}],
            )
        except anthropic.AuthenticationError as error:
            raise AnalysisError("The API key was not accepted.") from error
        except anthropic.RateLimitError as error:
            raise AnalysisError("Rate limited by the provider; try again later.") from error
        except anthropic.APIStatusError as error:
            raise AnalysisError(
                f"The provider answered with an error ({error.status_code})."
            ) from error
        except anthropic.APIConnectionError as error:
            raise AnalysisError("Could not reach the provider.") from error
        model, usage = response.model, _usage(response.usage)
        if response.stop_reason != "end_turn":
            raise AnalysisError(
                f"The answer stopped early ({response.stop_reason}).", model=model, usage=usage
            )
        text = next((b.text for b in response.content if b.type == "text"), "")
        try:
            data = json.loads(text)
        except ValueError as error:
            raise AnalysisError(
                "The answer was not valid JSON.", model=model, usage=usage
            ) from error
        return AnalystReply(data=data, model=model, usage=usage)
