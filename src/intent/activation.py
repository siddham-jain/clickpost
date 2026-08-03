"""Layer 4. Generate outbound that is grounded in one captured signal.

The generation contract is narrow on purpose. The model is given a fact sheet
built only from signals this pipeline actually captured, told which one is the
anchor, and told it may not introduce any other fact. Output is then validated:
length, anchor mention, and no unfilled placeholders. If validation fails twice
the deterministic template runs instead, so the pipeline always produces a
sendable sequence with or without an API key.

The LLM is used through the OpenAI compatible chat completions API, pointed at
OpenRouter.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .config import LLMSettings
from .models import AccountCapture, AccountScore, OutboundSequence

# Which buyer a signal implies. First match against the highest scoring signal wins.
PERSONA_BY_SIGNAL = {
    "competitor_returns_platform": "Head of Customer Experience",
    "stack_sprawl": "Head of Customer Experience",
    "no_returns_platform": "Head of Customer Experience",
    "policy_friction": "Head of Customer Experience",
    "policy_generous_returns": "Head of Customer Experience",
    "helpdesk_platform": "Head of Customer Experience",
    "role_cx_leadership": "Head of Customer Experience",
    "forum_returns_complaints": "Head of Customer Experience",
    "role_returns_reverse_logistics": "VP Operations",
    "role_supply_chain_ops": "VP Operations",
    "ops_hiring_volume": "VP Operations",
    "fulfillment_change": "VP Operations",
    "new_cx_or_ops_leader": "VP Operations",
    "tracking_vendor": "VP Operations",
    "cross_border_selling": "VP Operations",
    "role_ecommerce_engineering": "CTO",
    "new_tech_leader": "CTO",
    "funding_round": "Founder",
    "retail_expansion": "Founder",
    "new_category_launch": "Founder",
    "international_expansion": "Founder",
    "press_delivery_issue": "Head of Customer Experience",
    "founder_post_purchase_commentary": "Founder",
}
DEFAULT_PERSONA = "Head of Customer Experience"

SYSTEM_PROMPT = """You write outbound for ClickPost, a post purchase and returns
experience platform that sells to D2C brands in the United States. You are
writing to one named buyer persona at one brand.

Absolute rules:
1. Every claim about the brand must come from the FACT SHEET. Invent nothing.
   No made up metrics, no guessed revenue, no assumed team size, no fake mutual
   connections, no claims about how they feel about their current tools.
2. Open by referencing the ANCHOR SIGNAL specifically enough that the reader can
   tell it is about them and not a mail merge.
3. The email must reference at least two different facts from the fact sheet, and
   they must come from two different signal types. A stack fact plus a hiring or
   policy fact is the pattern to aim for.
4. Never write a dash of any kind. Use commas or separate sentences instead.
5. No placeholders, no square brackets, no template variables.
6. Say what ClickPost does mechanically, never in adjectives. Allowed: one
   integration across carriers, automated exchanges, instant refund on first
   scan, delivery exception alerts, one tracking layer, self serve returns
   portal. Banned words and phrases: streamline, seamless, enhance, optimise,
   optimize, leverage, revolutionise, revolutionize, game changer, cutting edge,
   best in class, solution, synergy, empower, unlock, elevate, transform,
   hope this finds you well, reach out, touch base, circle back, just checking in.
7. The closing question must be answerable from the reader's own experience, not
   a yes or no about a meeting. Ask about their process, not their interest.
8. Plain professional English. No exclamation marks, no emoji, no flattery.

Return only a JSON object with exactly these keys:
  linkedin       a connection note, at most 55 words, ends with one question
  email_subject  at most 6 words, lower case, and it must name the specific thing
                 you found, for example the vendor, the policy term or the open
                 role. Never a generic subject about improving returns.
  email_body     a follow up email, at most 130 words, one clear call to action
"""

# Copy that says nothing. If the model reaches for these the sequence is rejected.
BANNED_PHRASES = (
    "streamline", "seamless", "enhance", "optimise", "optimize", "leverage",
    "revolutionise", "revolutionize", "game changer", "cutting edge",
    "best in class", "synergy", "empower", "unlock your", "elevate",
    "hope this finds you well", "touch base", "circle back", "just checking in",
    "i wanted to follow up", "i hope you are well",
)
GENERIC_SUBJECTS = (
    "improving your returns", "returns experience", "quick question",
    "improving returns", "your returns process", "returns process",
)

# Words that appear in almost every signal summary, so matching on them would let
# generic copy pass the anchor check.
GENERIC_TOKENS = {
    "runs", "the", "and", "for", "with", "open", "role", "returns", "return",
    "policy", "states", "offers", "storefront", "brand", "platform", "detected",
    "separate", "stack", "vendors", "vendor", "post", "purchase", "customer",
    "service", "desk", "high", "rate", "set", "outside", "united", "states",
}

MAX_LINKEDIN_WORDS = 60
MAX_SUBJECT_WORDS = 8
# One corrective retry is usually enough; a third rarely changes the outcome and
# the template fallback is already sendable.
MAX_LLM_ATTEMPTS = 3
MAX_EMAIL_WORDS = 150
PLACEHOLDER_PATTERN = re.compile(r"[\[\]{}]|\bXX\b|\byour company\b", re.I)
SPACED_DASH = re.compile(r"\s*[‐-―\-]+\s+")
WORD_HYPHEN = re.compile(r"(?<=[A-Za-z])-(?=[A-Za-z])")
URL_LIKE = re.compile(r"https?://|www\.|@|\.com|\.co\b")


def choose_persona(score: AccountScore) -> str:
    for contribution in score.contributions:
        persona = PERSONA_BY_SIGNAL.get(contribution.signal_type)
        if persona:
            return persona
    return DEFAULT_PERSONA


def _anchor(score: AccountScore, capture: AccountCapture) -> tuple[str, str, str, str]:
    """Highest scoring signal, with its evidence and URL, as the anchor."""
    if not score.contributions:
        return ("no_signal", "no signal captured", "", "")
    top = score.contributions[0]
    evidence = ""
    for signal in capture.signals:
        if signal.signal_type == top.signal_type and signal.summary == top.summary:
            evidence = signal.evidence
            break
    return (top.signal_type, top.summary, evidence, top.url)


def _fact_sheet(score: AccountScore, capture: AccountCapture, persona: str, limit: int = 6) -> str:
    account = capture.account
    lines = [
        f"Brand: {account.name}",
        f"Storefront: {account.domain}",
        f"Category: {account.vertical}",
        f"Buyer persona to address: {persona}",
        f"Intent score: {score.intent_score} of 100. ICP fit score: {score.fit_score} of 100.",
        "",
        "FACT SHEET, the only facts you may use:",
    ]
    for index, contribution in enumerate(score.contributions[:limit], start=1):
        evidence = ""
        for signal in capture.signals:
            if signal.summary == contribution.summary:
                evidence = signal.evidence
                break
        lines.append(
            f"{index}. [{contribution.signal_type}] {contribution.summary}"
            + (f" Evidence: {evidence}" if evidence else "")
        )
    if score.caveats:
        lines.append("")
        lines.append("Do not state these as facts, they are unverified:")
        lines.extend(f"- {c}" for c in score.caveats[:3])
    return "\n".join(lines)


def _strip_dashes(text: str) -> str:
    """Belt and braces. The prompt forbids dashes, this enforces it.

    URLs and email addresses are left alone, everything else loses its dashes.
    """
    cleaned: list[str] = []
    for token in text.split(" "):
        if URL_LIKE.search(token):
            cleaned.append(token)
            continue
        cleaned.append(WORD_HYPHEN.sub(" ", token))
    text = " ".join(cleaned)
    text = SPACED_DASH.sub(", ", text)
    return text.replace("—", ", ").replace("–", ", ").replace("--", ", ")


def _word_count(text: str) -> int:
    return len(text.split())


def _validate(
    payload: dict[str, Any], anchor_summary: str, fact_summaries: list[str] | None = None
) -> str:
    for key in ("linkedin", "email_subject", "email_body"):
        if not isinstance(payload.get(key), str) or not payload[key].strip():
            return f"missing or empty field {key}"
    if _word_count(payload["linkedin"]) > MAX_LINKEDIN_WORDS:
        return "linkedin note is too long"
    if _word_count(payload["email_subject"]) > MAX_SUBJECT_WORDS:
        return "subject line is too long"
    if _word_count(payload["email_body"]) > MAX_EMAIL_WORDS:
        return "email body is too long"

    joined = f"{payload['linkedin']} {payload['email_body']}"
    lowered = joined.lower()
    if PLACEHOLDER_PATTERN.search(joined):
        return "output contains a placeholder"

    banned = next((phrase for phrase in BANNED_PHRASES if phrase in lowered), "")
    if banned:
        return f"output uses the empty phrase '{banned}'"

    subject = payload["email_subject"].lower().strip()
    if any(subject.startswith(generic) or subject == generic for generic in GENERIC_SUBJECTS):
        return "subject line is generic and names nothing specific to this account"

    distinctive = _anchor_tokens(anchor_summary)
    if distinctive and not any(token in lowered for token in distinctive):
        return "output does not reference the anchor signal"

    # A single fact reads as a mail merge that found one thing. Two facts from
    # two different signals is what makes it read as research. Only enforced when
    # the account actually gave us a second fact to use.
    if fact_summaries and len(fact_summaries) >= 2:
        grounded = sum(
            1
            for summary in fact_summaries
            if (tokens := _anchor_tokens(summary)) and any(t in lowered for t in tokens)
        )
        if grounded < 2:
            return "email references only one captured fact, it needs a second from another signal"
    return ""


def _anchor_tokens(anchor_summary: str) -> set[str]:
    """The words that make an anchor specific to this account rather than generic.

    A vendor name, a job title or a quoted policy phrase survives. Filler that
    would let a mail merge pass validation does not.
    """
    return {
        token.lower().strip(".,:()'\"")
        for token in anchor_summary.split()
        if len(token.strip(".,:()'\"")) >= 3
        and token.lower().strip(".,:()'\"") not in GENERIC_TOKENS
    }


def _parse_json(raw: str) -> dict[str, Any] | None:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text.strip())
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            return None
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


QUOTED = re.compile(r"'([^']+)'")


def _detail(summary: str, prefix: str = "") -> str:
    """Pull the specific fragment out of a signal summary for use in a sentence."""
    quoted = QUOTED.search(summary)
    if quoted:
        return quoted.group(1)
    if prefix and summary.startswith(prefix):
        return summary[len(prefix) :].strip()
    return summary


def _supporting_signal(score: AccountScore):
    """The best evidence from a different category than the anchor.

    Without this every account with a competitor platform gets the same two
    sentences. Reaching into a second category is what makes the copy read as
    written about this brand rather than about this signal type.
    """
    if len(score.contributions) < 2:
        return None
    anchor_category = score.contributions[0].category
    for contribution in score.contributions[1:]:
        if contribution.category != anchor_category:
            return contribution
    return score.contributions[1]


def _bridge(contribution) -> str:
    """Turn the supporting signal into a clause that follows the hook."""
    if contribution is None:
        return ""
    summary = contribution.summary
    detail = _detail(summary)
    clauses = {
        "policy_friction": f", and that the returns policy still has {detail} language",
        "policy_generous_returns": f", and that you offer {detail} on returns",
        "role_cx_leadership": f", and that the {_detail(summary, 'Open role: ').split(' (')[0]} seat is open",
        "role_returns_reverse_logistics": f", and that you are hiring a {_detail(summary, 'Open role: ').split(' (')[0]}",
        "role_supply_chain_ops": f", and that you are hiring a {_detail(summary, 'Open role: ').split(' (')[0]}",
        "cross_border_selling": ", and that you are shipping outside the United States",
        "helpdesk_platform": f", with {detail.replace('Runs ', '').replace(' as the customer service desk', '')} carrying the ticket load",
        "tracking_vendor": f", with {detail.replace('Runs ', '').replace(' for tracking or delivery protection', '')} on tracking",
        "ops_hiring_volume": f", and that {summary[0].lower()}{summary[1:]}",
    }
    return clauses.get(contribution.signal_type, "")


def _template_sequence(
    score: AccountScore, capture: AccountCapture, persona: str
) -> OutboundSequence:
    """Deterministic fallback. Still specific, because it quotes the anchor."""
    signal_type, summary, evidence, url = _anchor(score, capture)
    brand = capture.account.name
    second = _supporting_signal(score)

    vendor = _detail(summary, "Runs ").replace(" for returns", "").replace(
        " for tracking or delivery protection", ""
    )
    role = _detail(summary, "Open role: ").split(" (")[0]

    bridge = _bridge(second)
    hooks = {
        "competitor_returns_platform": (
            f"I saw that {brand} runs {vendor} for returns{bridge}. That combination is usually "
            "where exchanges and international returns start costing more than they should."
        ),
        "tracking_vendor": (
            f"I saw that {brand} runs {vendor} on the tracking side. Delivery exceptions are "
            "normally where that stops covering the CX team."
        ),
        "stack_sprawl": (
            f"It looks like {brand} is running {vendor} across returns and tracking. Splitting "
            "post purchase across tools is usually where duplicate spend creeps in."
        ),
        "no_returns_platform": (
            f"I could not find a returns platform running on {capture.account.domain}, which "
            "usually means the CX team is issuing refunds and store credit by hand."
        ),
        "policy_friction": (
            f"Your returns policy mentions {vendor}. That is normally a sign returns cost is being "
            "managed through policy rather than through process."
        ),
        "policy_generous_returns": (
            f"{brand} offers {vendor} on returns, which is great for customers and expensive to "
            "run once volume climbs."
        ),
        "role_returns_reverse_logistics": (
            f"I saw {brand} is hiring a {role}. That req normally gets opened once returns volume "
            "has outgrown the process behind it."
        ),
        "role_cx_leadership": (
            f"I saw the open {role} role at {brand}. Whoever takes it inherits a post purchase "
            "stack they did not choose."
        ),
        "role_supply_chain_ops": (
            f"I saw {brand} is hiring a {role}. Shipment volume growth is usually what puts that "
            "role on the plan."
        ),
        "cross_border_selling": (
            f"{brand} is selling outside the United States. Cross border is where single carrier "
            "tracking and return economics start to break."
        ),
    }
    hook = hooks.get(
        signal_type,
        f"I came across this about {brand}: {summary}. It usually means post purchase volume is "
        "growing faster than the process behind it.",
    )

    # What the persona actually owns, so the value line is not the same for a CX
    # lead and a VP of Operations.
    value = {
        "Head of Customer Experience": (
            "ClickPost puts tracking, delivery exceptions and automated exchanges in one place, so "
            "refunds close faster and where is my order tickets drop."
        ),
        "VP Operations": (
            "ClickPost handles multi carrier tracking and delivery exception workflows, so the ops "
            "team stops chasing carriers manually and returns move without a person in the loop."
        ),
        "CTO": (
            "ClickPost is one integration across carriers, tracking and returns, so the team stops "
            "maintaining per carrier logic and the post purchase flows stay out of the roadmap."
        ),
        "Founder": (
            "ClickPost runs tracking, delivery exceptions and automated exchanges as one layer, so "
            "post purchase stops scaling headcount with order volume."
        ),
    }.get(persona, "")

    linkedin = (
        f"Hi, {hook} {value} Worth a short conversation about what your returns cycle looks like "
        "today?"
    )
    email_body = (
        f"Hi,\n\n{hook}\n\n"
        f"{value}\n\n"
        "Would 20 minutes next week be useful? I can walk through what this looks like for a brand "
        f"shipping like {brand}.\n\nThanks"
    )

    subject_detail = vendor if signal_type.startswith(("competitor", "policy", "tracking")) else role
    subject = f"{subject_detail.lower()} at {brand.lower()}" if subject_detail else f"returns at {brand.lower()}"

    return OutboundSequence(
        account=brand,
        persona=persona,
        anchor_signal=signal_type,
        anchor_evidence=evidence or summary,
        anchor_url=url,
        linkedin_message=_strip_dashes(linkedin),
        email_subject=_strip_dashes(subject),
        email_body=_strip_dashes(email_body),
        generator="template",
    )


def generate_sequence(
    score: AccountScore,
    capture: AccountCapture,
    llm: LLMSettings,
    client: Any | None = None,
) -> OutboundSequence:
    persona = choose_persona(score)
    signal_type, summary, evidence, url = _anchor(score, capture)

    if client is None or not score.contributions:
        return _template_sequence(score, capture, persona)

    user_prompt = (
        f"{_fact_sheet(score, capture, persona)}\n\n"
        f"ANCHOR SIGNAL: [{signal_type}] {summary}"
        + (f"\nANCHOR EVIDENCE: {evidence}" if evidence else "")
        + "\n\nWrite the sequence now."
    )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]
    fact_summaries = [c.summary for c in score.contributions[:6]]

    for attempt in range(MAX_LLM_ATTEMPTS):
        try:
            completion = client.chat.completions.create(
                model=llm.model,
                messages=messages,
                temperature=llm.temperature,
                max_tokens=llm.max_tokens,
                extra_headers={"HTTP-Referer": llm.referer, "X-Title": llm.title},
            )
        except Exception:
            return _template_sequence(score, capture, persona)

        raw = completion.choices[0].message.content or ""
        payload = _parse_json(raw)
        if payload is None:
            messages.append({"role": "assistant", "content": raw})
            messages.append(
                {"role": "user", "content": "That was not valid JSON. Return only the JSON object."}
            )
            continue

        problem = _validate(payload, summary, fact_summaries)
        if problem:
            if attempt < MAX_LLM_ATTEMPTS - 1:
                messages.append({"role": "assistant", "content": raw})
                messages.append({"role": "user", "content": f"Rejected: {problem}. Fix it and return only JSON."})
                continue
            return _template_sequence(score, capture, persona)

        return OutboundSequence(
            account=capture.account.name,
            persona=persona,
            anchor_signal=signal_type,
            anchor_evidence=evidence or summary,
            anchor_url=url,
            linkedin_message=_strip_dashes(payload["linkedin"].strip()),
            email_subject=_strip_dashes(payload["email_subject"].strip()),
            email_body=_strip_dashes(payload["email_body"].strip()),
            generator=f"llm:{llm.model}",
        )

    return _template_sequence(score, capture, persona)


def build_client(llm: LLMSettings) -> Any | None:
    if not llm.enabled:
        return None
    try:
        from openai import OpenAI
    except ImportError:
        return None
    return OpenAI(api_key=llm.api_key, base_url=llm.base_url, timeout=llm.timeout)
