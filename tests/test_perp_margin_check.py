import contextlib
import copy
import io
import json
import math
import os
import unittest
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from perp_margin_check import cli
from perp_margin_check.calc import (
    amounts,
    apr_compounded,
    apr_simple,
    bankruptcy,
    funding_cash,
    liquidation,
    maint,
)
from perp_margin_check.checks import audit
from perp_margin_check.load import load_cases
from perp_margin_check.model import Finding, fmt

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
D = Decimal
Raw = Dict[str, Any]

TABLE_T = [
    {"floor": "0", "cap": "50000", "mmr": "0.004"},
    {"floor": "50000", "cap": "250000", "mmr": "0.005"},
    {"floor": "250000", "cap": "1000000", "mmr": "0.01"},
    {"floor": "1000000", "cap": "5000000", "mmr": "0.025"},
]
BYBIT = [
    {"floor": "0", "cap": "1000", "mmr": "0.02"},
    {"floor": "1000", "cap": "2000", "mmr": "0.025"},
    {"floor": "2000", "cap": "3000", "mmr": "0.03"},
    {"floor": "3000", "cap": "4000", "mmr": "0.035"},
    {"floor": "4000", "cap": "5000", "mmr": "0.04"},
]
SINGLE = [{"floor": "0", "cap": "1000000", "mmr": "0.05"}]


def pos(ident: str, side: str, size: str, entry: str, margin: str, lev: str, mark: Optional[str] = None, tick: str = "0.01", **extra: Any) -> Raw:
    out: Raw = {"id": ident, "side": side, "size": size, "entry": entry, "mark": mark or entry, "isolated_margin": margin, "tick": tick, "leverage": lev}
    out.update(extra)
    return out


def fund(ident: str, side: str = "long", size: str = "3", mark: str = "60000", oracle: str = "59900", basis: str = "mark", rate: str = "0.0001", hours: str = "8", **stated: Any) -> Raw:
    out: Raw = {"id": ident, "side": side, "size": size, "mark": mark, "oracle": oracle, "basis": basis, "rate": rate, "interval_hours": hours}
    if stated:
        out["stated"] = stated
    return out


def raw_case(tiers: List[Raw], positions: Optional[List[Raw]] = None, funding: Optional[List[Raw]] = None, **extra: Any) -> Raw:
    out: Raw = {"tiers": copy.deepcopy(tiers), "positions": positions or [], "funding": funding or []}
    out.update(extra)
    return out


def findings(raw: Any) -> List[Finding]:
    out: List[Finding] = []
    for c in load_cases(json.dumps(raw)):
        out.extend(audit(c))
    return out


def one(raw: Any):
    return load_cases(json.dumps(raw))[0]


def run(text: str, args: Optional[List[str]] = None) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main((args or []) + ["f.json"], lambda p: text.encode("utf-8"))
    return code, out.getvalue(), err.getvalue()


def sample(name: str) -> str:
    with open(os.path.join(SAMPLES, name), "r", encoding="utf-8") as fh:
        return fh.read()


def errs(fs: List[Finding]) -> List[Finding]:
    return [f for f in fs if f.severity == "error"]


class TierTests(unittest.TestCase):
    def test_tier_amounts_follow_the_recurrence(self) -> None:
        got = amounts(one(raw_case(TABLE_T)).tiers)
        self.assertEqual([fmt(x) for x in got], ["0", "50", "1300", "16300"])

    def test_bybit_style_table_amounts_and_margin(self) -> None:
        c = one(raw_case(BYBIT))
        a = amounts(c.tiers)
        self.assertEqual([fmt(x) for x in a], ["0", "5", "15", "30", "50"])
        got = maint(c.tiers, a, D("3500"))
        assert got is not None
        self.assertEqual((got[0], fmt(got[1])), (3, "92.5"))

    def test_wrong_amount_reports_the_jump(self) -> None:
        t = copy.deepcopy(TABLE_T)
        t[2]["stated_amount"] = "1350"
        fs = findings(raw_case(t))
        self.assertEqual(len(fs), 1)
        self.assertEqual((fs[0].where, fs[0].check, fs[0].severity), ("table", "tier-amount", "error"))
        self.assertIn("tier 3 amount stated 1350, expected 1300", fs[0].message)
        self.assertIn("jumps by -50 at floor 250000", fs[0].message)

    def test_correct_and_near_amounts_pass(self) -> None:
        t = copy.deepcopy(TABLE_T)
        for n, v in enumerate(["0", "50", "1300.0000005", "16300"]):
            t[n]["stated_amount"] = v
        self.assertEqual(findings(raw_case(t)), [])

    def test_first_tier_amount_must_be_zero(self) -> None:
        t = copy.deepcopy(TABLE_T)
        t[0]["stated_amount"] = "5"
        fs = findings(raw_case(t))
        self.assertEqual(len(fs), 1)
        self.assertNotIn("jumps", fs[0].message)

    def test_margin_is_continuous_at_every_boundary(self) -> None:
        c = one(raw_case(TABLE_T))
        a = amounts(c.tiers)
        for n in range(1, len(c.tiers)):
            f = c.tiers[n].floor
            self.assertEqual(f * c.tiers[n].mmr - a[n], f * c.tiers[n - 1].mmr - a[n - 1])

    def test_tolerance_can_be_widened(self) -> None:
        t = copy.deepcopy(TABLE_T)
        t[1]["stated_amount"] = "50.4"
        self.assertEqual(len(findings(raw_case(t))), 1)
        self.assertEqual(findings(raw_case(t, tolerance="0.5")), [])


class MaintTests(unittest.TestCase):
    def test_margin_values_at_the_mark_price(self) -> None:
        c = one(raw_case(TABLE_T))
        a = amounts(c.tiers)
        for size, mark, want in (("4", "70000", "1500"), ("1", "40000", "160"), ("30", "40000", "13700")):
            got = maint(c.tiers, a, D(size) * D(mark))
            assert got is not None
            self.assertEqual(fmt(got[1]), want)

    def test_right_values_pass(self) -> None:
        ps = [pos("a", "long", "4", "70000", "28000", "10", mm="1500"), pos("b", "long", "1", "40000", "4000", "10", mm="160")]
        self.assertEqual([f for f in findings(raw_case(TABLE_T, ps)) if f.check == "maint-margin"], [])

    def test_entry_basis_gives_error_and_warning(self) -> None:
        ps = [pos("p", "long", "5", "52000", "26000", "10", mark="48000", stated={"mm": "1300"})]
        fs = findings(raw_case(TABLE_T, ps))
        self.assertEqual([(f.check, f.severity) for f in fs], [("maint-margin", "error"), ("maint-margin", "warning")])
        self.assertIn("stated 1300, expected 1150", fs[0].message)
        self.assertIn("equals the margin at the entry price (1300)", fs[1].message)

    def test_other_wrong_value_gets_no_warning(self) -> None:
        ps = [pos("p", "long", "5", "52000", "26000", "10", mark="48000", stated={"mm": "1000"})]
        fs = findings(raw_case(TABLE_T, ps))
        self.assertEqual([f.severity for f in fs], ["error"])

    def test_notional_above_the_last_cap_is_an_error(self) -> None:
        ps = [pos("p", "long", "200", "40000", "800000", "10", stated={"mm": "1"})]
        fs = [f for f in findings(raw_case(TABLE_T, ps)) if f.check == "maint-margin"]
        self.assertEqual(len(fs), 1)
        self.assertIn("above the last tier cap 5000000", fs[0].message)


class LiqTests(unittest.TestCase):
    def liq(self, tiers: List[Raw], p: Raw) -> Tuple[str, int]:
        c = one(raw_case(tiers, [p]))
        lp, n, _ = liquidation(c.positions[0], c.tiers, amounts(c.tiers))
        assert lp is not None and n is not None
        return format(lp, ".6f"), n + 1

    def test_single_tier_long(self) -> None:
        self.assertEqual(self.liq(SINGLE, pos("a", "long", "10", "100", "100", "10")), ("94.736842", 1))

    def test_long_and_short_in_the_entry_tier(self) -> None:
        self.assertEqual(self.liq(TABLE_T, pos("a", "long", "6", "50000", "30000", "10")), ("45235.690236", 3))
        self.assertEqual(self.liq(TABLE_T, pos("b", "short", "2", "50000", "5000", "20")), ("52263.681592", 2))

    def test_price_falls_into_a_lower_tier(self) -> None:
        self.assertEqual(self.liq(TABLE_T, pos("a", "long", "5", "52000", "26000", "10")), ("47025.125628", 2))

    def test_entry_tier_price_is_rejected(self) -> None:
        ps = [pos("a", "long", "5", "52000", "26000", "10", stated={"liq_price": "47010.10"})]
        fs = findings(raw_case(TABLE_T, ps))
        self.assertEqual(len(fs), 1)
        self.assertIn("stated 47010.1, expected 47025.125628 (tier 2)", fs[0].message)

    def test_stated_price_within_tolerance_passes(self) -> None:
        ps = [pos("a", "long", "5", "52000", "26000", "10", stated={"liq_price": "47025.125628"})]
        self.assertEqual(findings(raw_case(TABLE_T, ps)), [])

    def test_bankruptcy_prices(self) -> None:
        def bp(p: Raw) -> str:
            return fmt(bankruptcy(one(raw_case(TABLE_T, [p])).positions[0]))

        self.assertEqual(bp(pos("a", "long", "1", "50000", "5000", "10")), "45000")
        self.assertEqual(bp(pos("b", "short", "1", "50000", "2500", "20")), "52500")
        self.assertEqual(bp(pos("c", "long", "1", "33333", "4762", "7", tick="0.5")), "28571.5")
        self.assertEqual(bp(pos("d", "short", "1", "33333", "4762", "7", tick="0.5")), "38094.5")

    def test_exact_multiples_are_not_rounded_up(self) -> None:
        p = pos("a", "long", "1", "30000", "10000", "3", tick="1")
        self.assertEqual(fmt(bankruptcy(one(raw_case(TABLE_T, [p])).positions[0])), "20000")

    def test_bankruptcy_rounded_the_wrong_way_is_an_error(self) -> None:
        ps = [pos("a", "long", "1", "33333", "4762", "7", tick="0.5", stated={"bankruptcy_price": "28571.0"})]
        fs = findings(raw_case(TABLE_T, ps))
        self.assertEqual(len(fs), 1)
        self.assertIn("stated 28571, expected 28571.5 (rounded up to the tick 0.5)", fs[0].message)
        ps = [pos("a", "short", "1", "33333", "4762", "7", tick="0.5", stated={"bankruptcy_price": "38095"})]
        self.assertIn("rounded down", findings(raw_case(TABLE_T, ps))[0].message)

    def test_order_of_prices_is_checked(self) -> None:
        thin = pos("a", "long", "1", "50000", "100", "10")
        fs = findings(raw_case(TABLE_T, [thin]))
        self.assertEqual(len(fs), 1)
        self.assertIn("need bankruptcy < liquidation < entry", fs[0].message)
        short = pos("b", "short", "1", "50000", "100", "20")
        self.assertIn("need entry < liquidation < bankruptcy", findings(raw_case(TABLE_T, [short]))[0].message)

    def test_overcollateralised_long_has_no_positive_price(self) -> None:
        fs = findings(raw_case(SINGLE, [pos("a", "long", "1", "100", "1000", "10")]))
        self.assertEqual(len(fs), 1)
        self.assertIn("out of order", fs[0].message)

    def test_taker_fee_uses_the_bankruptcy_price(self) -> None:
        self.assertEqual(self.liq(SINGLE, pos("a", "long", "10", "100", "100", "10", taker_fee="0.001")), ("94.831579", 1))

    def test_notional_above_the_cap_is_an_error(self) -> None:
        fs = findings(raw_case(SINGLE, [pos("a", "long", "20000", "100", "200000", "10")]))
        self.assertEqual(len(fs), 1)
        self.assertIn("above the last tier cap", fs[0].message)

    def test_cap_is_the_last_notional_of_the_last_tier(self) -> None:
        c = one(raw_case(SINGLE))
        self.assertEqual(maint(c.tiers, amounts(c.tiers), D("1000000")), (0, D("50000")))
        self.assertIsNone(maint(c.tiers, amounts(c.tiers), D("1000001")))


class FundingTests(unittest.TestCase):
    def cash(self, **kw: str) -> str:
        return fmt(funding_cash(one(raw_case(TABLE_T, None, [fund("f", **kw)])).funding[0]))

    def test_cash_flow_sign_and_basis(self) -> None:
        self.assertEqual(self.cash(), "-18")
        self.assertEqual(self.cash(side="short"), "18")
        self.assertEqual(self.cash(basis="oracle"), "-17.97")
        self.assertEqual(self.cash(rate="-0.0001"), "18")

    def test_wrong_sign_is_named(self) -> None:
        fs = findings(raw_case(TABLE_T, None, [fund("f", cash_flow="18")]))
        self.assertEqual(len(fs), 1)
        self.assertIn("stated 18, expected -18", fs[0].message)
        self.assertIn("the sign is opposite", fs[0].message)

    def test_wrong_size_without_sign_flip(self) -> None:
        fs = findings(raw_case(TABLE_T, None, [fund("f", cash_flow="-17.97")]))
        self.assertEqual(len(fs), 1)
        self.assertNotIn("opposite", fs[0].message)

    def test_simple_apr(self) -> None:
        for rate, hours, want in (("0.0001", "8", "0.1095"), ("0.0000125", "1", "0.1095"), ("0.0002", "4", "0.438")):
            f = one(raw_case(TABLE_T, None, [fund("f", rate=rate, hours=hours)])).funding[0]
            self.assertEqual(fmt(apr_simple(f)), want)

    def test_compounded_apr(self) -> None:
        f = one(raw_case(TABLE_T, None, [fund("f", rate="0.0000125", hours="1")])).funding[0]
        self.assertEqual(format(apr_compounded(f), ".6f"), "0.115719")
        ok = fund("f", rate="0.0000125", hours="1", apr_compounded="0.115719", apr_simple="0.1095")
        self.assertEqual(findings(raw_case(TABLE_T, None, [ok])), [])

    def test_simple_label_on_the_compounded_value(self) -> None:
        bad = fund("f", rate="0.0000125", hours="1", apr_simple="0.115719")
        fs = findings(raw_case(TABLE_T, None, [bad]))
        self.assertEqual(len(fs), 1)
        self.assertIn("the labels look swapped", fs[0].message)
        near = fund("f", rate="0.0000125", hours="1", apr_simple="0.1157")
        self.assertNotIn("swapped", findings(raw_case(TABLE_T, None, [near]))[0].message)

    def test_compounded_label_on_the_simple_value(self) -> None:
        bad = fund("f", rate="0.0000125", hours="1", apr_compounded="0.1095")
        fs = findings(raw_case(TABLE_T, None, [bad]))
        self.assertEqual(len(fs), 1)
        self.assertIn("compounded APR stated 0.1095, expected 0.115719; this is the simple value", fs[0].message)

    def test_tiny_rate_has_no_swap_note(self) -> None:
        bad = fund("f", rate="0.000000001", hours="8", apr_simple="0.5")
        self.assertNotIn("swapped", findings(raw_case(TABLE_T, None, [bad]))[0].message)

    def test_interval_that_does_not_divide_a_year(self) -> None:
        f = one(raw_case(TABLE_T, None, [fund("f", rate="0.0001", hours="7")])).funding[0]
        want = math.pow(1.0001, 8760 / 7) - 1
        self.assertAlmostEqual(float(apr_compounded(f)), want, places=9)


class SampleTests(unittest.TestCase):
    def test_valid_sample_passes(self) -> None:
        code, out, err = run(sample("valid.json"))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.strip(), "files: 1, cases: 3, errors: 0, warnings: 0")

    def test_fail_sample_has_one_finding_per_mistake(self) -> None:
        code, out, err = run(sample("fail.json"))
        self.assertEqual((code, err), (1, ""))
        self.assertIn("errors: 8, warnings: 1", out)
        fs = findings(json.loads(sample("fail.json")))
        self.assertEqual(sorted(f.where for f in errs(fs)), sorted(["table-t/table", "table-t/wrong-basis", "table-t/entry-tier-lp", "table-t/bp-rounded-down", "table-t/thin-margin", "table-t/wrong-sign", "table-t/simple-is-compounded", "table-t/compounded-is-simple"]))

    def test_samples_are_ascii_and_end_with_a_newline(self) -> None:
        for name in ("valid.json", "fail.json"):
            text = sample(name)
            self.assertTrue(text.endswith(chr(10)))
            self.assertTrue(text.isascii())

    def test_valid_cases_cover_every_check(self) -> None:
        raw = json.loads(sample("valid.json"))
        self.assertEqual([c["case"] for c in raw], ["table-t", "single-tier", "bybit-style"])
        self.assertEqual(len(raw[0]["positions"]), 8)
        self.assertEqual(len(raw[0]["funding"]), 5)


class InputTests(unittest.TestCase):
    def bad(self, text: str, needle: str = "") -> None:
        code, out, err = run(text)
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("error: f.json: "), err)
        self.assertIn(needle, err)
        self.assertEqual(len(err.splitlines()), 1)

    def change(self, fn: Any, base: Optional[Raw] = None) -> str:
        raw = base or raw_case(TABLE_T, [pos("a", "long", "1", "50000", "5000", "10")], [fund("f")])
        fn(raw)
        return json.dumps(raw)

    def test_invalid_json(self) -> None:
        self.bad("{not json", "not valid JSON")
        self.bad("", "not valid JSON")

    def test_tier_gap_and_overlap(self) -> None:
        def gap(r: Raw) -> None:
            r["tiers"][1]["floor"] = "60000"

        def overlap(r: Raw) -> None:
            r["tiers"][1]["floor"] = "40000"

        self.bad(self.change(gap), "gap or overlap")
        self.bad(self.change(overlap), "gap or overlap")

    def test_unsorted_and_decreasing_tiers(self) -> None:
        def swap(r: Raw) -> None:
            r["tiers"][1], r["tiers"][2] = r["tiers"][2], r["tiers"][1]

        def down(r: Raw) -> None:
            r["tiers"][2]["mmr"] = "0.004"

        self.bad(self.change(swap), "gap or overlap")
        self.bad(self.change(lambda r: r["tiers"][1].update({"floor": "0"})), "not sorted")
        self.bad(self.change(down), "lower than tier 2")

    def test_tier_shape(self) -> None:
        def first(r: Raw) -> None:
            r["tiers"][0]["floor"] = "10"

        def cap(r: Raw) -> None:
            r["tiers"][0]["cap"] = "0"

        def rate(r: Raw) -> None:
            r["tiers"][3]["mmr"] = "1"

        self.bad(self.change(first), "tier 1 floor must be 0")
        self.bad(self.change(cap), "greater than zero")
        self.bad(self.change(rate), "below 1")
        self.bad(json.dumps({"tiers": [], "positions": []}), "non-empty list")
        self.bad(json.dumps({"positions": []}), "tiers must be")

    def test_non_positive_numbers(self) -> None:
        for key in ("size", "entry", "mark", "tick"):
            self.bad(self.change(lambda r, k=key: r["positions"][0].update({k: "0"})), "greater than zero")
        for key in ("size", "mark", "oracle", "interval_hours"):
            self.bad(self.change(lambda r, k=key: r["funding"][0].update({k: "0"})), "greater than zero")
        self.bad(self.change(lambda r: r["positions"][0].update({"size": "-1"})), "greater than zero")
        self.bad(self.change(lambda r: r["positions"][0].update({"isolated_margin": "-1"})), "negative")
        self.bad(self.change(lambda r: r["positions"][0].update({"leverage": "0.5"})), "at least 1")
        self.bad(self.change(lambda r: r["funding"][0].update({"rate": "-1"})), "above -1 and at most 1")

    def test_rate_and_interval_limits(self) -> None:
        self.bad(self.change(lambda r: r["funding"][0].update({"rate": "2"})), "at most 1")
        self.bad(self.change(lambda r: r["funding"][0].update({"interval_hours": "0.001"})), "0.01 to 8760")
        self.bad(self.change(lambda r: r["funding"][0].update({"interval_hours": "9000"})), "0.01 to 8760")

    def test_extreme_values_do_not_crash(self) -> None:
        big = "999999999999"
        raw = raw_case(TABLE_T, [pos("a", "long", big, big, big, big, "1")], [fund("f", rate="1", hours="0.01", size=big, mark=big, apr_compounded="1")])
        code, out, err = run(json.dumps(raw))
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.isascii())
        self.assertIn("e+263702", out)

    def test_missing_keys_and_bad_enums(self) -> None:
        self.bad(self.change(lambda r: r["positions"][0].pop("tick")), "missing tick")
        self.bad(self.change(lambda r: r["funding"][0].pop("basis")), "missing basis")
        self.bad(self.change(lambda r: r["positions"][0].update({"side": "flat"})), "long or short")
        self.bad(self.change(lambda r: r["funding"][0].update({"basis": "index"})), "mark or oracle")
        self.bad(self.change(lambda r: r["positions"][0].update({"size": True})), "must be a number")
        self.bad(self.change(lambda r: r["positions"][0].update({"size": "abc"})), "not a number")
        self.bad(self.change(lambda r: r["positions"][0].update({"taker_fee": "1"})), "taker_fee")
        self.bad(self.change(lambda r: r.update({"tolerance": "-1"})), "tolerance")

    def test_ids_and_case_names(self) -> None:
        self.bad(self.change(lambda r: r["positions"].append(copy.deepcopy(r["positions"][0]))), "used twice")
        self.bad(self.change(lambda r: r["positions"][0].update({"id": "a b"})), "plain ASCII")
        self.bad(json.dumps([raw_case(TABLE_T), raw_case(TABLE_T)]), "needs a case name")
        self.bad(json.dumps([raw_case(TABLE_T, case="x"), raw_case(TABLE_T, case="x")]), "used twice")
        self.bad("[]", "no cases")
        self.bad("[1]", "must be an object")

    def test_json_numbers_and_strings_agree(self) -> None:
        a = raw_case(TABLE_T, [pos("a", "long", "6", "50000", "30000", "10", stated={"liq_price": "45235.690236"})])
        text = json.dumps(a).replace('"6"', "6").replace('"0.004"', "0.004")
        self.assertEqual(findings(json.loads(text)), [])
        code, out, err = run(text)
        self.assertEqual((code, err), (0, ""))

    def test_files_that_cannot_be_read(self) -> None:
        def boom(path: str) -> bytes:
            raise OSError("no")

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["x.json"], boom), 2)
        self.assertEqual(err.getvalue().strip(), "error: x.json: cannot read file")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["x.json"], lambda p: bytes([255, 254])), 2)
        self.assertIn("not valid UTF-8", err.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main(["x.json"], lambda p: b"x" * (cli.MAX_BYTES + 1)), 2)
        self.assertIn("larger than", err.getvalue())

    def test_usage_errors(self) -> None:
        for argv in ([], ["--bogus"], ["--json"], [""], ["--json", "--json", "--x"]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli.main(argv, lambda p: b"[]"), 2)
            self.assertEqual(err.getvalue().strip(), "error: expected [--json] FILE...")

    def test_exit_two_stops_before_any_output(self) -> None:
        files = {"a.json": sample("fail.json").encode("utf-8"), "b.json": b"nope"}
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["a.json", "b.json"], lambda p: files[p])
        self.assertEqual((code, out.getvalue()), (2, ""))


class OutputTests(unittest.TestCase):
    def test_text_lines(self) -> None:
        code, out, err = run(sample("fail.json"))
        lines = out.splitlines()
        self.assertEqual(lines[0], "f.json:table-t/table tier-amount error: tier 3 amount stated 1350, expected 1300; maintenance margin jumps by -50 at floor 250000")
        self.assertEqual(lines[-1], "files: 1, cases: 1, errors: 8, warnings: 1")

    def test_json_output(self) -> None:
        code, out, err = run(sample("fail.json"), ["--json"])
        data = json.loads(out)
        self.assertEqual((code, data["errors"], data["warnings"], data["files"], data["cases"]), (1, 8, 1, 1, 1))
        self.assertEqual(sorted(data["findings"][0]), ["check", "file", "message", "severity", "where"])

    def test_output_is_ascii_even_for_odd_file_names(self) -> None:
        name = "caf" + chr(233) + ".json"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main([name], lambda p: sample("fail.json").encode("utf-8"))
        self.assertEqual(code, 1)
        self.assertTrue(out.getvalue().isascii())
        self.assertIn("caf?.json:", out.getvalue())

    def test_no_case_name_means_no_prefix(self) -> None:
        raw = raw_case(TABLE_T)
        raw["tiers"][1]["stated_amount"] = "49"
        code, out, err = run(json.dumps(raw))
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("f.json:table tier-amount error:"))


if __name__ == "__main__":
    unittest.main()
