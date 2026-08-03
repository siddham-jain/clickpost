# Intent capture and outbound activation for ClickPost

A working prototype that defines what buying intent looks like for the ClickPost
ICP, captures it from public sources for 25 D2C brands, scores and ranks them
with an explainable rubric, and writes a grounded outbound sequence for the top
accounts.

This memo covers the reasoning, the methodology, the decisions I took along the
way, the tradeoffs, and what I would build next.

---

## 1. What actually signals buying intent for this ICP

The buyer is a CX Head, CS Head, CTO or Founder at a USA D2C brand doing $5M to
$100M GMV. That person does not wake up wanting a post purchase platform. They
wake up owning a number that is going the wrong way: ticket volume, refund cycle
time, exchange rate, cost per return, delivery exceptions.

So the question I built the taxonomy around is not "is this company doing well".
It is "is there evidence that returns and delivery just became someone's
problem". Funding rounds are the classic vanity signal here and I deliberately
weighted them near the bottom for that reason. Money does not create the pain,
it only unblocks the budget for pain that already exists.

I grouped the signals into six categories, ordered by how directly they predict
a conversation. The full definitions, weights and reasoning live in
`config/taxonomy.yaml`, which is written to be read by a sales leader, not just
by the scorer.

**Post purchase technology stack, 30 points.** The single strongest signal is a
competitor returns platform already installed. Loop, Redo, Narvar, AfterShip,
Happy Returns and the rest are all detectable in the storefront's own markup. If
a brand runs one, then budget exists, an internal owner exists, and a renewal
date exists. That is a displacement conversation, not a category education
conversation. Two overlapping post purchase vendors is worth its own signal
because stack sprawl gives a CX head a consolidation business case that finance
will actually approve. The absence of a returns platform in a high return rate
vertical is also scored, more cautiously, because it usually means returns run
on email and manual store credit.

**Hiring, 22 points.** A job description is a company admitting in public that
the current process does not scale. A req for returns or reverse logistics is
the highest confidence hiring signal in the set. An open CX leadership role
matters for a different reason: the buyer seat is empty or being upgraded, and a
vendor review normally follows the hire. Logistics and ecommerce engineering
roles matter because they tell you whether the account can absorb an
implementation. Postings decay with a 90 day half life because a role filled six
months ago is history, not intent.

**Growth triggers, 16 points.** Weighted below hiring and stack on purpose. What
I care about inside this category is not size but change: a warehouse move, a
3PL switch, or cross border selling. Those are the rare moments when every
integration gets touched and a post purchase stack is genuinely up for review.
Retail expansion is scored lowest of all, and it is worth saying why: a brand
pushing hard into Target and Costco is moving attention away from the D2C
channel ClickPost sells into. It is context, not intent.

**Leadership change, 14 points.** A new CX or operations leader has roughly one
quarter to justify the hire, and reviewing the inherited vendor stack is the
standard first move. A new CTO reopens build versus buy on anything currently
running on internal scripts.

**Public customer complaints, 10 points.** Evidence the pain has already reached
customers makes outreach concrete instead of hypothetical.

**Returns policy posture, 8 points.** Small weight, outsized usefulness. A
restocking fee, a paid return label or a fourteen day window is a brand trading
customer experience for returns cost, in its own words, on a public page. That
is the most quotable single line an SDR can open with, and it is first party
evidence so it cannot be wrong.

### The disqualifiers matter as much as the signals

Two negative signals are built into the model rather than left to the rep.

Return propensity by vertical. Apparel and footwear sit at 1.0, home goods at
0.8, beauty at 0.65, and food and beverage at 0.25. Five of the twenty five
brands in the working set are beverage or snack companies. Liquid Death, Olipop,
Poppi, Feastables and Graza can look busy on hiring and press signals, but almost
nobody returns a can of soda. Scoring them as if they were apparel would be the
fastest way to lose a sales leader's trust in the whole system.

Ownership. A brand inside a large consumer goods group or a listed operator
usually has vendor decisions made centrally, so the named contact may not own the
budget. Native sits under a large consumer goods parent and Solo Stove sits under
a listed operator, so both are scored down.

---

## 2. Methodology

### Pipeline

Four layers, each runnable on its own, all persisted to one SQLite database at
`data/intent.db`.

1. **Capture.** Five sources run against every account. A source that fails
   writes a coverage row and returns nothing rather than raising, because partial
   coverage with an honest note beats a pipeline that dies on the first bot wall.
2. **Score.** A weighted rubric over the captured signals.
3. **Activate.** Outbound generation for the top accounts, grounded in a fact
   sheet built only from captured evidence.
4. **Export.** CSV, JSON and markdown deliverables under `output/`.

### Sources, and what each one is good for

* **Storefront tech stack.** The brand's own markup, read from the home page and
  the policy pages it links to. Detects returns platforms, tracking vendors,
  helpdesks, ecommerce platform and cross border selling. This is the highest
  value source in the pipeline and it is entirely first party.
* **Returns policy.** The policy page the storefront links to, read for friction
  phrases such as restocking fee and final sale, and for generosity phrases such
  as free returns and long windows. Produces quotable evidence.
* **Job boards.** Greenhouse, Lever, Ashby, Workable and BambooHR public JSON
  feeds. Where a board is not configured, the pipeline reads the brand's own
  careers page and follows whichever ATS it links to.
* **Brand newsroom.** The Atom or RSS feed the storefront advertises, used for
  launches and expansion announcements.
* **GDELT news API.** Independent press coverage for funding, expansion,
  leadership moves and delivery problems.

### Storage

Everything goes into SQLite: the HTTP cache, the run log, the accounts, the
signals, the coverage rows, the scores with their full audit trail, and the
generated sequences. Two reasons. First, a rerun costs almost nothing because
every response is cached, which matters when the alternative is hammering
storefronts. Second, any run can be reopened months later and queried with plain
SQL, so a score can always be traced back to the exact bytes it came from. There
is an `intent query` subcommand for exactly that.

### Scoring

```
points(signal) = weight * recency * confidence * repeat_factor
```

* `weight` comes from the taxonomy config.
* `recency` is `0.5 ** (age_days / half_life_days)`. State observations such as
  the current returns vendor do not decay. Events with no publication date are
  discounted to 0.6 rather than trusted or dropped.
* `confidence` is set by the source. A single word brand name in a news search
  scores 0.6 because Native, Parade and Ridge collide with ordinary English.
* `repeat_factor` is 1.0 for the first signal of a type and 0.4 for each one
  after, so five similar job posts cannot outrank a competitor takeout.

Category totals are then capped. Because the caps sum to 100, the intent score
needs no normalisation and every point traces to one row of evidence.

Intent and fit stay separate and both are reported. Intent answers "is something
happening right now". Fit answers "should ClickPost care when it does". The
combined priority score is `intent * (0.4 + 0.6 * fit)`. The floor of 0.4 is
there so a genuinely hot low fit account still surfaces instead of disappearing.

I chose a rule based rubric over an LLM judge for the score itself. The reason is
that a sales leader has to be able to disagree with it. With this model they can
open `config/taxonomy.yaml`, argue that returns hiring should be worth more than
a competitor takeout, change one number, and rerun. An LLM score cannot be
argued with in that way, and it cannot be diffed across runs.

### Outbound generation

The LLM is used where it is genuinely better than a template: writing. It is not
used to decide who to contact or why.

Generation is deliberately constrained. The model receives a fact sheet built
only from signals this pipeline captured, including the quoted evidence snippet
for each one, is told which signal is the anchor, and is told it may not
introduce any other fact.

Output is then validated before it is accepted:

* length limits on the note, the subject and the body
* it must reference the anchor signal, matched on the distinctive tokens of that
  signal rather than on filler words
* it must reference a second captured fact from a different signal type, because
  one fact reads as a mail merge that found one thing and two reads as research
* no leftover placeholders or bracketed variables
* no generic subject lines, and no empty verbs. Streamline, seamless, enhance,
  leverage, best in class and a dozen others are rejected outright, and the
  prompt gives the model concrete mechanics to use instead

A rejection is fed back to the model with the reason, up to three attempts, then
the deterministic template runs. The pipeline always produces a sendable
sequence, with or without an API key.

Persona routing is rule based: a stack or policy anchor routes to the Head of
Customer Experience, an operations hiring anchor routes to VP Operations, an
engineering anchor routes to the CTO, and a funding or launch anchor routes to
the Founder.

Models are reached through OpenRouter using the OpenAI compatible chat
completions API, so the provider can be swapped with one environment variable.

---

## 3. What the run actually found

One full run over the 25 accounts captured 80 signals. The complete ranking is in
`output/scoreboard.md` and `output/scored_accounts.csv`, and the per account
source detail is in `output/coverage_report.md`.

The five accounts that came out on top, and why:

1. **True Classic**, priority 51.9, intent 51.9, fit 100. Runs both Redo and Happy
   Returns, so returns are already split across two vendors. Kustomer on the
   helpdesk. The returns policy carries a restocking fee alongside a free returns
   claim. An Associate Director of Customer Experience role is open. Apparel, so
   full return propensity. This is the strongest account in the set on every
   dimension at once.
2. **Rothys**, priority 34.1, intent 44.8, fit 60. Loop Returns and Happy Returns
   both present, final sale language in the policy, an open inventory planning
   role, and cross border selling. Intent is high, fit is pulled down because
   ownership sits with a listed parent.
3. **Jones Road Beauty**, priority 32.1. Loop Returns plus Wonderment for
   tracking, Richpanel on the helpdesk, restocking fee in the policy, and cross
   border selling.
4. **Ridge Wallet**, priority 29.7. AfterShip Returns plus Wonderment, Richpanel
   on the helpdesk, and an open Transportation Coordinator role.
5. **Tushy**, priority 28.2. Loop Returns, Gorgias, and a policy combining a 365
   day window with store credit only, which is exactly the cost versus experience
   tension ClickPost sells into.

Two findings worth reporting on their own.

**Fourteen of the twenty five brands are already paying for a returns platform.**
That is the single most useful output of the run for a sales leader. It converts
more than half the working set from a category education problem into a
displacement conversation with a known incumbent and a known renewal cycle.

**Fit separation does real work.** Native Deodorant scores 41 on intent, third
highest in the set, and lands eighth on priority because its fit is 24.8. It is
personal care under a large consumer goods parent. Without the fit multiplier a
rep would have spent their week on it. Olipop, Liquid Death, Magic Spoon and
Feastables show the same pattern more mildly. This is the mechanism working
exactly as intended and it is the part of the model I would defend hardest.

### The generated outbound

The five sequences in `output/outbound/` were written by `openai/gpt-4o-mini`
through OpenRouter, from the fact sheets above. All five passed validation.

The True Classic email is the clearest illustration of why the evidence snippet
is passed to the model rather than just the signal label. The captured policy
evidence reads "Returns include a $5 restocking fee, and typically process in 5
to 7 business days", so the model was able to write "your returns policy includes
a $5 restocking fee" and be exactly right. That specific a claim is normally
where an outbound generator invents a number. Here it could not, because the
number was in the fact sheet and nothing else was.

The first version of the prompt produced grounded but bland copy, subjects like
"improving your returns experience" and value claims like "enhance customer
satisfaction". The banned phrase list, the specific subject rule and the two fact
rule were added in response, and the difference in the output is large. That
iteration is the reason the validator exists as code rather than as prompt
instructions alone.

### Where the run fell short

The news layer effectively failed. GDELT returned rate limit responses for 16 of
25 accounts and errors for another 3, and the brand feed fallback only produced
signals for 1 account. The consequence is that the growth and leadership
categories, 30 of the 100 available points, contributed almost nothing to this
run. Every account was scored on stack, policy, hiring and nothing else.

That has two implications I want to be explicit about rather than bury. First,
the absolute scores are lower than they would be with the news layer working, so
the tier thresholds in `config/taxonomy.yaml` were calibrated against the
observed distribution rather than left at round numbers. Second, the ranking is
currently driven by what is observable from a storefront and a job board, which
favours brands with a public careers page and penalises brands behind bot
protection. Caraway, Momofuku Goods, Poppi and Graza scored zero, and in at least
two of those cases that is a data availability result rather than a finding about
the business.

Source reliability across the run, for the record:

* Storefront tech stack: 23 of 25 accounts read successfully
* Returns policy: 11 accounts produced policy signals, 4 published no readable
  policy page, 2 were blocked
* Job boards: 10 of 25 accounts had a readable public board
* Brand newsroom: 1 of 25 produced signals
* News API: 0 of 25 usable, rate limited from this network

## 4. Decisions I took, and why

**SQLite as the single store rather than JSON files.** One file holds the cache,
the evidence and the scores, so a run is reproducible and auditable with SQL.
JSON and CSV are exports, not the source of truth.

**Rule based scoring, LLM only for copywriting.** Explained above. The scoring
logic has to be defensible to a sales leader, which means it has to be legible.

**Respect robots.txt, and report what that costs.** The fetcher parses robots.txt
before touching any host and records a disallow as a coverage status. This
directly reduced the data I could collect, and I kept it anyway. Details in
section 4.

**Refuse cookies.** Shopify edges hand out a session cookie on the first request
and then rate limit clients that keep presenting it without running their
javascript. Every storefront was returning 429 until I made the crawler
stateless. This is a technical fix, not an evasion: the crawler has no use for
cookies and every request now stands on its own.

**Do not cache transient failures.** A cached 429 would poison the run for the
whole cache lifetime. A 404 is a real and stable answer and is cached.

**Circuit breaker per host.** After three consecutive transient failures a host
is left alone for the rest of the run. Without it, one rate limited API burns
minutes of backoff for every account.

**Follow links rather than guess paths.** The first version tried ten fixed URL
paths per storefront, which both missed brands with different conventions and
triggered rate limiting. It now fetches the home page once and follows the
returns and policy links the brand publishes itself.

**Keep uncollectable signals in the taxonomy.** Where a signal is real but no
permitted source can supply it, it stays in `config/taxonomy.yaml` with
`status: not_collected` and a note on what it would take. Layer 1 is what intent
looks like; layer 2 is what could be captured legally and for free. Where those
disagree, the honest move is to show the gap rather than quietly shrink the
taxonomy to fit the tooling.

---

## 5. Data sourcing and compliance

I treated source selection as a compliance decision, not just a convenience one.
Four sources were tested and rejected.

* **Google News RSS.** Works technically and would have been the easiest news
  source in the project. `news.google.com/robots.txt` disallows everything except
  a short allow list that does not include `/rss/`. Dropped.
* **Reddit.** `reddit.com/robots.txt` is a blanket disallow for all automated
  clients, with a public content policy explaining why. Dropped. The permitted
  route is the official Reddit Data API with registered credentials, which is
  free but needs an account, so it is a next step rather than a workaround.
* **Trustpilot.** Returns 403 to non browser clients. I did not spoof a browser
  to get around it. The permitted route is the Trustpilot Business API.
* **Bing News and Yahoo News.** Both disallow their search paths in robots.txt.

What replaced them: GDELT, which publishes an open documented API intended for
exactly this kind of automated querying, and the brands' own Atom feeds. GDELT
asks for no more than one request every five seconds, and that pace is configured
in the client rather than worked around.

The consequence is visible in the output and I have not hidden it. The two forum
complaint signals in the taxonomy are marked `not_collected`, and the voice of
customer category can only score through press coverage. A production version
would close that gap with credentialed API access, not with better scraping.

The crawler also identifies itself honestly in its user agent, paces requests per
host, and serialises requests to any single host even when accounts are
processed in parallel.

---

## 6. Tradeoffs and limitations

**Ownership and GMV are analyst inputs, not captured data.** Company ownership
carries real weight in the fit score and it is hand entered in
`config/accounts.yaml`, flagged `verified: false`, and surfaced as a caveat on
every affected account. GMV is not checked at all; the brief said to assume the
band holds. Both belong in a real enrichment source.

**Keyword matching is shallow.** Job titles, headlines and policy phrases are
matched with keyword rules. This is fast, free, deterministic and explainable,
and it will miss a returns role called something creative. An LLM classification
pass over the same captured text would raise recall, and the pipeline is
structured so that it could be added as a scoring input without changing the
sources.

**Vendor fingerprinting can produce false positives.** A storefront can reference
a vendor it no longer uses. Confidence is set below 1.0 for that reason, but a
rep should confirm before quoting it.

**Single word brand names are noisy.** Native, Parade, Ridge and Graza collide
with ordinary English in news search. These are down weighted to 0.6 confidence
and flagged in the caveats, which reduces the damage without pretending the
problem is solved.

**Coverage is uneven.** Some storefronts sit behind bot protection that returns
403 to any non browser client, and some brands publish no job board at all. Those
accounts score lower because less was observable, not because less is happening.
The coverage report states this per account so nobody mistakes silence for
absence.

**No contact data.** The prototype identifies the account and the persona to
approach. It does not find the person or their email, which is where a real
deployment would connect to a contact database.

---

## 7. What I would build next

In rough priority order.

1. **Close the voice of customer gap properly.** Register for the Reddit Data API
   and the Trustpilot Business API. Complaint volume trend, rather than
   individual posts, is the signal worth scoring.
2. **Track change over time.** Every run is already stored with a run id, so the
   highest value next feature is diffing runs. A brand that just added Loop is a
   far stronger signal than a brand that has run Loop for three years, and the
   database schema already supports that query.
3. **Enrich the account inputs.** GMV band, ownership, employee count and
   shipping volume from a proper source, so the fit score stops depending on
   analyst assumptions.
4. **LLM classification pass over captured text.** Cached, so it stays
   deterministic per run, and used to raise recall on job titles and headlines
   while the rule based score stays primary.
5. **Score the contact, not just the account.** Map the persona to a named person
   and adjust for tenure, since a CX leader who started last month is a different
   conversation from one who has been there four years.
6. **Feed outcomes back.** Log replies against the anchor signal type. After a few
   hundred sequences, the weights in `config/taxonomy.yaml` stop being my
   judgment and start being evidence.
