"""Scoring maths and taxonomy integrity. All offline."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from intent.config import DEFAULT_CONFIG_DIR, Taxonomy, load_accounts
from intent.models import Account, AccountCapture, Signal, SourceStatus
from intent.scoring import REPEAT_FACTOR, score_account


@pytest.fixture(scope="module")
def taxonomy() -> Taxonomy:
    return Taxonomy.load(DEFAULT_CONFIG_DIR / "taxonomy.yaml")


def make_account(**overrides) -> Account:
    defaults = dict(name="Testco", domain="testco.com", vertical="apparel", ownership="independent")
    defaults.update(overrides)
    return Account(**defaults)


def make_signal(signal_type: str, **overrides) -> Signal:
    defaults = dict(
        account="Testco",
        signal_type=signal_type,
        summary=f"summary for {signal_type}",
        evidence="evidence",
        source="test",
        url="https://testco.com/",
        observed_at=None,
        confidence=1.0,
    )
    defaults.update(overrides)
    return Signal(**defaults)


def test_category_caps_sum_to_one_hundred(taxonomy: Taxonomy) -> None:
    """The intent score is only on a 0 to 100 scale because the caps say so."""
    assert sum(spec["cap"] for spec in taxonomy.categories.values()) == 100


def test_every_signal_points_at_a_real_category(taxonomy: Taxonomy) -> None:
    for name, spec in taxonomy.signals.items():
        assert spec["category"] in taxonomy.categories, f"{name} has an unknown category"
        assert spec.get("why"), f"{name} has no stated reason to exist"


def test_rule_targets_are_declared_signals(taxonomy: Taxonomy) -> None:
    """A rule that fires a signal type the taxonomy does not know would be silently dropped."""
    for rules in (taxonomy.job_titles, taxonomy.news_rules, taxonomy.policy_rules):
        for signal_type in rules:
            assert signal_type in taxonomy.signals


def test_state_signals_do_not_decay(taxonomy: Taxonomy) -> None:
    capture = AccountCapture(
        account=make_account(), signals=[make_signal("competitor_returns_platform")]
    )
    score = score_account(capture, taxonomy)
    assert score.contributions[0].recency_multiplier == 1.0
    assert score.contributions[0].points == pytest.approx(18.0)


def test_event_signals_decay_by_half_life(taxonomy: Taxonomy) -> None:
    """A posting exactly one half life old is worth half its weight."""
    half_life = taxonomy.half_life_of("role_returns_reverse_logistics")
    assert half_life is not None
    posted = (date.today() - timedelta(days=int(half_life))).isoformat()
    capture = AccountCapture(
        account=make_account(),
        signals=[make_signal("role_returns_reverse_logistics", observed_at=posted)],
    )
    score = score_account(capture, taxonomy)
    assert score.contributions[0].recency_multiplier == pytest.approx(0.5, abs=0.02)


def test_repeated_signals_of_one_type_are_discounted(taxonomy: Taxonomy) -> None:
    """Five similar job posts must not outweigh a competitor takeout."""
    capture = AccountCapture(
        account=make_account(),
        signals=[make_signal("competitor_returns_platform", summary=f"vendor {i}") for i in range(3)],
    )
    score = score_account(capture, taxonomy)
    points = [c.points for c in score.contributions]
    assert points[0] == pytest.approx(18.0)
    assert points[1] == pytest.approx(18.0 * REPEAT_FACTOR)
    assert points[2] == pytest.approx(18.0 * REPEAT_FACTOR)


def test_category_cap_is_enforced(taxonomy: Taxonomy) -> None:
    stack_cap = taxonomy.categories["stack"]["cap"]
    capture = AccountCapture(
        account=make_account(),
        signals=[
            make_signal("competitor_returns_platform", summary="a"),
            make_signal("competitor_returns_platform", summary="b"),
            make_signal("tracking_vendor"),
            make_signal("stack_sprawl"),
            make_signal("helpdesk_platform"),
        ],
    )
    score = score_account(capture, taxonomy)
    stack = next(c for c in score.categories if c.category == "stack")
    assert stack.raw > stack_cap
    assert stack.capped == stack_cap
    assert score.intent_score <= 100


def test_fit_scales_priority_but_never_intent(taxonomy: Taxonomy) -> None:
    """A beverage brand and an apparel brand with identical evidence differ on fit only."""
    signals = [make_signal("competitor_returns_platform")]
    apparel = score_account(
        AccountCapture(account=make_account(vertical="apparel"), signals=signals), taxonomy
    )
    beverage = score_account(
        AccountCapture(account=make_account(vertical="food_beverage"), signals=signals), taxonomy
    )
    assert apparel.intent_score == beverage.intent_score
    assert beverage.fit_score < apparel.fit_score
    assert beverage.priority_score < apparel.priority_score


def test_priority_floor_keeps_low_fit_accounts_visible(taxonomy: Taxonomy) -> None:
    floor = taxonomy.fit["priority_floor"]
    capture = AccountCapture(
        account=make_account(vertical="food_beverage", ownership="cpg_parent"),
        signals=[make_signal("competitor_returns_platform")],
    )
    score = score_account(capture, taxonomy)
    assert score.priority_score >= score.intent_score * floor


def test_low_return_vertical_raises_a_caveat(taxonomy: Taxonomy) -> None:
    capture = AccountCapture(
        account=make_account(vertical="food_beverage"),
        signals=[make_signal("competitor_returns_platform")],
    )
    score = score_account(capture, taxonomy)
    assert any("Low return rate vertical" in caveat for caveat in score.caveats)


def test_blocked_sources_are_surfaced_as_a_caveat(taxonomy: Taxonomy) -> None:
    capture = AccountCapture(
        account=make_account(),
        signals=[make_signal("competitor_returns_platform")],
        coverage=[SourceStatus(source="gdelt_news", status="blocked", detail="429")],
    )
    score = score_account(capture, taxonomy)
    assert any("could not be read" in caveat for caveat in score.caveats)


def test_account_with_no_signals_scores_zero(taxonomy: Taxonomy) -> None:
    score = score_account(AccountCapture(account=make_account()), taxonomy)
    assert score.intent_score == 0
    assert score.priority_score == 0
    assert score.rationale


def test_configured_accounts_use_known_verticals_and_ownership(taxonomy: Taxonomy) -> None:
    accounts = load_accounts(DEFAULT_CONFIG_DIR / "accounts.yaml")
    assert len(accounts) == 25
    for account in accounts:
        assert account.vertical in taxonomy.fit["vertical_returns_propensity"]
        assert account.ownership in taxonomy.fit["ownership_factor"]
        assert "." in account.domain
