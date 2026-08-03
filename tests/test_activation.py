"""Outbound guardrails and the source parsing helpers. All offline."""

from __future__ import annotations

import pytest

from intent.activation import (
    MAX_LLM_ATTEMPTS,
    _parse_json,
    _strip_dashes,
    _validate,
    choose_persona,
    generate_sequence,
)
from intent.config import DEFAULT_CONFIG_DIR, LLMSettings, Taxonomy
from intent.models import Account, AccountCapture, Signal
from intent.scoring import score_account
from intent.sources.util import days_since, first_rule, match_rules, to_iso_date, visible_text


@pytest.fixture(scope="module")
def taxonomy() -> Taxonomy:
    return Taxonomy.load(DEFAULT_CONFIG_DIR / "taxonomy.yaml")


def build_capture(signal_type: str = "competitor_returns_platform") -> AccountCapture:
    account = Account(name="Testco", domain="testco.com", vertical="apparel")
    signal = Signal(
        account="Testco",
        signal_type=signal_type,
        summary="Runs Loop Returns for returns",
        evidence="Storefront markup references 'loopreturns'.",
        source="tech_stack",
        url="https://testco.com/",
    )
    return AccountCapture(account=account, signals=[signal])


def test_persona_follows_the_strongest_signal(taxonomy: Taxonomy) -> None:
    cx = score_account(build_capture("competitor_returns_platform"), taxonomy)
    ops = score_account(build_capture("role_returns_reverse_logistics"), taxonomy)
    assert choose_persona(cx) == "Head of Customer Experience"
    assert choose_persona(ops) == "VP Operations"


def test_validator_rejects_copy_that_ignores_the_anchor() -> None:
    payload = {
        "linkedin": "Hi, I help brands improve their post purchase experience. Worth a chat?",
        "email_subject": "post purchase at testco",
        "email_body": "We work with fast growing brands on delivery and returns.",
    }
    assert "anchor" in _validate(payload, "Runs Loop Returns for returns")


def test_validator_accepts_copy_that_quotes_the_anchor() -> None:
    payload = {
        "linkedin": "Saw you run Loop Returns. How is the exchange flow holding up as volume grows?",
        "email_subject": "returns at testco",
        "email_body": "You are on Loop Returns today. Most teams hit a wall on international exchanges.",
    }
    assert _validate(payload, "Runs Loop Returns for returns") == ""


def test_validator_rejects_placeholders_and_overlong_copy() -> None:
    assert "placeholder" in _validate(
        {
            "linkedin": "Saw you run Loop Returns at [Company]. Worth a chat?",
            "email_subject": "returns",
            "email_body": "Loop Returns is fine.",
        },
        "Runs Loop Returns for returns",
    )
    assert "too long" in _validate(
        {
            "linkedin": "Loop Returns " + "word " * 80,
            "email_subject": "returns",
            "email_body": "Loop Returns is fine.",
        },
        "Runs Loop Returns for returns",
    )


def test_template_fallback_is_used_without_a_client(taxonomy: Taxonomy) -> None:
    capture = build_capture()
    score = score_account(capture, taxonomy)
    sequence = generate_sequence(score, capture, LLMSettings(), client=None)
    assert sequence.generator == "template"
    assert "Loop Returns" in sequence.linkedin_message
    assert sequence.email_subject and sequence.email_body
    assert sequence.anchor_url == "https://testco.com/"


class FakeCompletions:
    """Stands in for the OpenAI compatible client so the LLM path is testable offline."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        content = self.replies[min(len(self.calls) - 1, len(self.replies) - 1)]
        message = type("Message", (), {"content": content})()
        choice = type("Choice", (), {"message": message})()
        return type("Completion", (), {"choices": [choice]})()


class FakeClient:
    def __init__(self, replies: list[str]) -> None:
        self.completions = FakeCompletions(replies)
        self.chat = type("Chat", (), {"completions": self.completions})()


GOOD_REPLY = (
    '{"linkedin": "Saw that Testco runs Loop Returns. How is the exchange flow holding up?",'
    ' "email_subject": "loop returns at testco",'
    ' "email_body": "You run Loop Returns today. Most teams hit a wall on international exchanges,'
    ' where refunds stall and tickets pile up. Worth 20 minutes next week?"}'
)


def test_llm_output_is_used_when_it_passes_validation(taxonomy: Taxonomy) -> None:
    capture = build_capture()
    score = score_account(capture, taxonomy)
    client = FakeClient([GOOD_REPLY])
    sequence = generate_sequence(score, capture, LLMSettings(model="test/model"), client)
    assert sequence.generator == "llm:test/model"
    assert "Loop Returns" in sequence.linkedin_message
    assert len(client.completions.calls) == 1


def test_ungrounded_llm_output_is_retried_then_falls_back(taxonomy: Taxonomy) -> None:
    capture = build_capture()
    score = score_account(capture, taxonomy)
    generic = '{"linkedin": "Hi there, we help brands ship better. Chat?", "email_subject": "hello", "email_body": "We help D2C brands."}'
    client = FakeClient([generic, generic, generic])
    sequence = generate_sequence(score, capture, LLMSettings(model="test/model"), client)
    assert sequence.generator == "template"
    assert len(client.completions.calls) == MAX_LLM_ATTEMPTS


def test_the_model_only_sees_captured_evidence(taxonomy: Taxonomy) -> None:
    capture = build_capture()
    score = score_account(capture, taxonomy)
    client = FakeClient([GOOD_REPLY])
    generate_sequence(score, capture, LLMSettings(model="test/model"), client)
    prompt = client.completions.calls[0]["messages"][1]["content"]
    assert "FACT SHEET" in prompt
    assert "Runs Loop Returns for returns" in prompt
    assert "ANCHOR SIGNAL" in prompt


def test_api_failure_falls_back_to_template(taxonomy: Taxonomy) -> None:
    class ExplodingClient:
        class chat:  # noqa: N801
            class completions:  # noqa: N801
                @staticmethod
                def create(**kwargs):
                    raise RuntimeError("connection reset")

    capture = build_capture()
    score = score_account(capture, taxonomy)
    sequence = generate_sequence(score, capture, LLMSettings(model="test/model"), ExplodingClient())
    assert sequence.generator == "template"


def test_generated_copy_carries_no_dashes(taxonomy: Taxonomy) -> None:
    capture = build_capture()
    score = score_account(capture, taxonomy)
    sequence = generate_sequence(score, capture, LLMSettings(), client=None)
    for text in (sequence.linkedin_message, sequence.email_subject, sequence.email_body):
        assert "—" not in text and "–" not in text


def test_strip_dashes_leaves_urls_alone() -> None:
    cleaned = _strip_dashes("See https://example.com/return-policy for the post-purchase flow")
    assert "https://example.com/return-policy" in cleaned
    assert "post purchase" in cleaned


def test_json_parser_handles_fenced_output() -> None:
    parsed = _parse_json('```json\n{"linkedin": "hi", "email_subject": "s", "email_body": "b"}\n```')
    assert parsed == {"linkedin": "hi", "email_subject": "s", "email_body": "b"}
    assert _parse_json("not json at all") is None


def test_date_normalisation_across_source_shapes() -> None:
    assert to_iso_date("2025-04-15T10:00:00Z") == "2025-04-15"
    assert to_iso_date("Tue, 15 Apr 2025 12:00:00 GMT") == "2025-04-15"
    assert to_iso_date(1744713600000) == "2025-04-15"
    assert to_iso_date("") is None
    assert to_iso_date(None) is None
    assert days_since(None) is None


def test_keyword_routing_helpers() -> None:
    rules = {"role_cx_leadership": ["head of cx"], "role_supply_chain_ops": ["logistics"]}
    assert first_rule("Head of CX and Logistics", rules)[0] == "role_cx_leadership"
    assert {hit for hit, _ in match_rules("Head of CX and Logistics", rules)} == set(rules)
    assert first_rule("Software Engineer", rules) is None


def test_visible_text_drops_scripts_and_markup() -> None:
    html = "<html><script>var x = 'restocking fee';</script><p>A 15% restocking fee applies.</p></html>"
    text = visible_text(html)
    assert "var x" not in text
    assert "A 15% restocking fee applies." in text
