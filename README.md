# ClickPost intent capture and outbound activation

A working prototype that finds which D2C brands are showing signs of buying a
post purchase and returns platform right now, ranks them with an explainable
score, and writes outbound that quotes the specific evidence it found.

Read [MEMO.md](MEMO.md) for the signal taxonomy, the reasoning, the tradeoffs and
what I would build next. This file is how to run it.

## Run it with one command

```bash
docker compose up --build
```

That builds the image, runs the whole pipeline against the 25 accounts in
`config/accounts.yaml`, and writes everything to `./output` and `./data` on your
machine.

To use a model for the outbound copy, put an OpenRouter key in `.env` first:

```bash
cp .env.example .env
# edit .env and set OPENROUTER_API_KEY
docker compose up --build
```

Without a key the pipeline still runs end to end and falls back to deterministic
templates for the outbound sequences. Nothing else changes.

A full run takes roughly ten minutes. Most of that is deliberate politeness:
requests to any single host are serialised with a delay, and the news API is held
to the one request per five seconds it asks for.

## What you get

Everything lands in `output/`:

* `scored_accounts.csv` the ranked list, one row per account, ready for a CRM
* `scored_accounts.json` the same ranking with the full scoring audit trail
* `scoreboard.md` readable ranking with the evidence behind every score
* `coverage_report.md` what each source managed per account, failures included
* `outbound/*.md` one LinkedIn message and one follow up email per top account
* `outbound_sequences.json` the same sequences as data

The run itself is stored in `data/intent.db`.

## Running without Docker

Needs Python 3.10 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .
intent run --top 5
```

## Commands

Each layer runs on its own, reading the previous layer's output from SQLite.

```bash
intent capture                  # layer 2, pull signals from public sources
intent capture --only Rothys    # a single account, useful while iterating
intent capture --refresh        # ignore the HTTP cache and refetch
intent score                    # layer 3, score and rank the latest capture
intent activate --top 5         # layer 4, generate outbound for the top accounts
intent coverage                 # what each source managed, including failures
intent run --top 5              # all of the above
```

Inside Docker, pass the same arguments after the service name:

```bash
docker compose run --rm intent capture --only "True Classic"
docker compose run --rm intent score
```

## Inspecting a run

The database is the source of truth, so any question can be answered with SQL:

```bash
intent query "SELECT account, signal_type, summary FROM signals ORDER BY account"
intent query "SELECT account, tier, priority_score FROM scores ORDER BY priority_score DESC"
intent query "SELECT source, status, COUNT(*) FROM coverage GROUP BY source, status"
```

Every response the pipeline fetched is cached in the same file, so a score can
always be traced back to the bytes it came from.

## Configuration

Two files, both meant to be edited without touching code.

* `config/accounts.yaml` the working set. Add a brand with its domain, vertical
  and ownership. A job board hint is optional; without one the pipeline reads the
  brand's careers page and follows whichever ATS it links to.
* `config/taxonomy.yaml` the scoring rulebook. Every signal type, its weight, its
  recency half life and the reason it exists. Change a weight, rerun `intent
  score`, and the ranking moves. Nothing in the scoring model is hidden in code.

Environment variables, all optional, see `.env.example`:

* `OPENROUTER_API_KEY` enables model written outbound
* `OPENROUTER_MODEL` defaults to `openai/gpt-4o-mini`
* `OPENROUTER_BASE_URL` any OpenAI compatible endpoint

## How it works

```
config/accounts.yaml
        |
        v
  capture  ----> 5 sources: storefront tech stack, returns policy,
        |        job boards, brand newsroom, news API
        v
   SQLite (signals, coverage, http cache)
        |
        v
   score  ----> weighted rubric, intent and ICP fit kept separate
        |
        v
  activate ----> grounded outbound, model written or templated
        |
        v
    output/
```

## Tests

```bash
pip install -e ".[dev]"
pytest
```

The tests cover the scoring maths, the recency decay, the taxonomy config staying
in sync with the code, and the outbound validator rejecting ungrounded copy. They
run offline and hit no network.

## A note on sources

The crawler identifies itself, checks `robots.txt` before touching any host, and
paces requests per host. Several obvious sources were tested and rejected because
they disallow automated access, so the data they would have provided is missing
rather than taken. `output/coverage_report.md` lists what could not be collected
and why, and `MEMO.md` section 5 explains each decision.
