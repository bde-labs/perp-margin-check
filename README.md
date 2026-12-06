# perp-margin-check

Check synthetic perpetual futures margin and funding calculations offline.

[![Checks](https://github.com/bde-labs/perp-margin-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/perp-margin-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen) ![License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run from a checkout with the included synthetic sample:

```sh
uvx --from git+https://github.com/bde-labs/perp-margin-check perp-margin-check samples/valid.json
pipx install git+https://github.com/bde-labs/perp-margin-check
perp-margin-check samples/valid.json
python3 -B -m perp_margin_check samples/valid.json
```

Example output:

```text
files: 1, cases: 3, errors: 0, warnings: 0
```

An engineering demo on made-up data. It is not trading or investment advice, and it does not recommend any venue. It only reads files: no exchange calls, no real tier tables, no API keys.

`perp-margin-check` reads a made-up perpetual-futures tier table, a few made-up isolated positions and a few made-up funding rows. It rechecks the risk numbers a bot or dashboard says it computed.

## Use

```
python3 -B -m perp_margin_check [--json] FILE...
```

Each file is JSON: one case, or a list of cases (each with a unique `case` name). A case has `tiers` (`floor`, `cap`, `mmr`, optional `stated_amount`), an optional `tolerance` (default 0.000001, absolute), `positions` and `funding`. Numbers may be JSON numbers or decimal strings. All math uses `decimal.Decimal` with 60 digits.

Exit 1 if any finding is an `error`, else 0, and 2 for invalid input. Tiers are numbered from 1 in messages.

## Checks

- `tier-amount`: amount(1) = 0 and amount(n) = amount(n-1) + floor(n) * (mmr(n) - mmr(n-1)). This keeps maintenance margin continuous at tier boundaries. A wrong amount shows up as a jump equal to the error, and the message reports it.
- `maint-margin`: the tier is chosen by size times the mark price; margin = notional * mmr - amount. A warning is added when the stated value equals the margin at the entry price.
- `liq-bankruptcy`: liquidation price = (margin + amount - s * size * entry) / (size * mmr - s * size), with s = +1 for a long and -1 for a short, using the entry tier first and then the tier of the notional at that price. A taker fee, when given, is charged on size times the unrounded bankruptcy price. Bankruptcy price = entry * (1 - 1/leverage) for a long and entry * (1 + 1/leverage) for a short, rounded up to the tick for longs and down for shorts. A long needs bankruptcy < liquidation < entry; a short needs entry < liquidation < bankruptcy.
- `funding`: cash flow to the holder = -q * price * rate with q positive for a long and the price chosen by `basis` (mark or oracle). A positive rate is paid by longs. Simple APR = rate * 8760 / interval_hours; compounded APR = (1 + rate) ^ (8760 / interval_hours) - 1. A stated value that equals the other form is reported as a possible label swap.

## Limits

Isolated margin and one-way mode only. Cross margin, hedge mode, portfolio margin, auto-deleveraging, insurance-fund flows and real fee schedules are out of scope. A funding `rate` must be above -1 and at most 1, and `interval_hours` from 0.01 to 8760.

## Tests

`bash check` runs the unit tests and the sample files. The tests write no files.

## Contributing

Report problems in [issues](https://github.com/bde-labs/perp-margin-check/issues) or discuss changes in [discussions](https://github.com/bde-labs/perp-margin-check/discussions). Run `bash check` before submitting changes.
