# Capture coverage

Generated 2026-08-03 10:09 UTC across 25 accounts.

## What each source managed

| Source | ok | empty | not_found | blocked | error | skipped |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| brand_newsroom | 1 | 2 | 22 | 0 | 0 | 0 |
| gdelt_news | 0 | 6 | 0 | 16 | 3 | 0 |
| job_boards | 10 | 0 | 15 | 0 | 0 | 0 |
| returns_policy | 11 | 8 | 4 | 2 | 0 | 0 |
| tech_stack | 23 | 0 | 0 | 2 | 0 | 0 |

## Signal types defined but not collected

These stay in the taxonomy because they are real buying signals. They are not in the score because no free and permitted source could supply them in this run.

* **forum_returns_complaints**: Reddit robots.txt disallows all automated access, and Trustpilot returns 403 to non browser clients. Both were tested and neither was worked around. The permitted routes are the official Reddit Data API with registered credentials and the Trustpilot Business API.
* **forum_shipping_complaints**: Same blocked sources as forum_returns_complaints.

## Per account detail

### Beardbrand

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 1
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Blueland

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **ok** lever board, 4 open roles, 0 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Brooklinen

* `tech_stack` **ok** 3 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **ok** greenhouse board, 6 open roles, 0 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Caraway

* `tech_stack` **blocked** storefront not readable: home page returned 403 http_403
* `returns_policy` **blocked** storefront not readable: home page returned 403 http_403
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Chubbies

* `tech_stack` **ok** 3 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **not_found** storefront linked no readable returns policy page
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **empty** no articles in the window

### Feastables

* `tech_stack` **ok** 1 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **not_found** storefront linked no readable returns policy page
* `job_boards` **ok** greenhouse board, 16 open roles, 2 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Graza

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Jones Road Beauty

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 1
* `returns_policy` **ok** policy page read, 1 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Kosas

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Liquid Death

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **ok** greenhouse board, 1 open roles, 0 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Magic Spoon

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **empty** no articles in the window

### Manscaped

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **ok** greenhouse board, 4 open roles, 0 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **error** news api returned 0 ConnectionError

### Momofuku Goods

* `tech_stack` **blocked** storefront not readable: home page was too small to read
* `returns_policy` **blocked** storefront not readable: home page was too small to read
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Native Deodorant

* `tech_stack` **ok** 3 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 1
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **ok** 12 entries in feed, 4 signals
* `gdelt_news` **error** news api returned 0 ConnectionError

### Olipop

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **ok** greenhouse board, 10 open roles, 1 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### Our Place

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Outdoor Voices

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **empty** no articles in the window

### Parade Underwear

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 1
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Poppi

* `tech_stack` **ok** 1 pages read, platform: Shopify, returns vendors: 0, tracking vendors: 0
* `returns_policy` **not_found** storefront linked no readable returns policy page
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 ReadTimeout

### Ridge Wallet

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 1
* `returns_policy` **empty** policy page read, 0 policy signals
* `job_boards` **ok** greenhouse board, 22 open roles, 1 signals
* `brand_newsroom` **empty** 4 entries in feed, 0 signals
* `gdelt_news` **error** news api returned 0 ConnectionError

### Rothys

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 2, tracking vendors: 0
* `returns_policy` **ok** policy page read, 1 policy signals
* `job_boards` **ok** ashby board, 75 open roles, 1 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **empty** no articles in the window

### Solo Stove

* `tech_stack` **ok** 3 pages read, platform: Salesforce Commerce, returns vendors: 1, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 429 http_429

### True Classic

* `tech_stack` **ok** 4 pages read, platform: Shopify, returns vendors: 2, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **ok** ashby board, 15 open roles, 1 signals
* `brand_newsroom` **empty** 23 entries in feed, 0 signals
* `gdelt_news` **empty** 1 articles, 0 name matched, 0 signals

### Tushy

* `tech_stack` **ok** 2 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **ok** policy page read, 2 policy signals
* `job_boards` **not_found** no public job board found on the careers page
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **blocked** news api returned 0 host_circuit_open

### Vuori

* `tech_stack` **ok** 1 pages read, platform: Shopify, returns vendors: 1, tracking vendors: 0
* `returns_policy` **not_found** storefront linked no readable returns policy page
* `job_boards` **ok** greenhouse board, 1 open roles, 0 signals
* `brand_newsroom` **not_found** no readable blog or press feed advertised by the storefront
* `gdelt_news` **empty** no articles in the window
