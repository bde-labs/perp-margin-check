from decimal import Decimal
from typing import List

from .calc import (
    ZERO,
    amounts,
    apr_compounded,
    apr_simple,
    bankruptcy,
    funding_cash,
    liquidation,
    maint,
)
from .model import Case, Finding, fmt


def audit(case: Case) -> List[Finding]:
    found: List[Finding] = []
    w0 = case.label + "/" if case.label else ""
    tol = case.tolerance
    tiers = case.tiers
    amts = amounts(tiers)

    def add(where: str, check: str, severity: str, message: str) -> None:
        found.append(Finding(w0 + where, check, severity, message))

    def differs(a: Decimal, b: Decimal) -> bool:
        return abs(a - b) > tol

    used = [t.stated_amount if t.stated_amount is not None else amts[n] for n, t in enumerate(tiers)]
    for n, t in enumerate(tiers):
        if t.stated_amount is not None and differs(t.stated_amount, amts[n]):
            msg = "tier " + str(n + 1) + " amount stated " + fmt(t.stated_amount) + ", expected " + fmt(amts[n])
            if n > 0:
                here = t.floor * t.mmr - used[n]
                before = t.floor * tiers[n - 1].mmr - used[n - 1]
                msg += "; maintenance margin jumps by " + fmt(here - before) + " at floor " + fmt(t.floor)
            add("table", "tier-amount", "error", msg)
    for p in case.positions:
        notional = p.size * p.mark
        got = maint(tiers, amts, notional)
        if p.stated_mm is not None:
            if got is None:
                add(p.ident, "maint-margin", "error", "notional " + fmt(notional) + " at the mark price is above the last tier cap " + fmt(tiers[-1].cap))
            elif differs(p.stated_mm, got[1]):
                add(p.ident, "maint-margin", "error", "maintenance margin stated " + fmt(p.stated_mm) + ", expected " + fmt(got[1]) + " (tier " + str(got[0] + 1) + ", notional " + fmt(notional) + " at the mark price)")
                at_entry = maint(tiers, amts, p.size * p.entry)
                if at_entry is not None and not differs(p.stated_mm, at_entry[1]) and differs(at_entry[1], got[1]):
                    add(p.ident, "maint-margin", "warning", "the stated value equals the margin at the entry price (" + fmt(at_entry[1]) + "); use the mark price")
        lp, tier_no, why = liquidation(p, tiers, amts)
        bp = bankruptcy(p)
        if lp is None:
            add(p.ident, "liq-bankruptcy", "error", why)
        else:
            if p.stated_lp is not None and differs(p.stated_lp, lp):
                add(p.ident, "liq-bankruptcy", "error", "liquidation price stated " + fmt(p.stated_lp) + ", expected " + fmt(lp) + " (tier " + str((tier_no or 0) + 1) + ")")
            shown = p.stated_lp if p.stated_lp is not None else lp
            ok = bp < shown < p.entry if p.sign > 0 else p.entry < shown < bp
            if not ok:
                order = "bankruptcy < liquidation < entry" if p.sign > 0 else "entry < liquidation < bankruptcy"
                add(p.ident, "liq-bankruptcy", "error", "liquidation price " + fmt(shown) + " is out of order with bankruptcy " + fmt(bp) + " and entry " + fmt(p.entry) + " (need " + order + ")")
        if p.stated_bp is not None and differs(p.stated_bp, bp):
            add(p.ident, "liq-bankruptcy", "error", "bankruptcy price stated " + fmt(p.stated_bp) + ", expected " + fmt(bp) + " (rounded " + ("up" if p.sign > 0 else "down") + " to the tick " + fmt(p.tick) + ")")
    for f in case.funding:
        cash = funding_cash(f)
        simple = apr_simple(f)
        comp = apr_compounded(f)
        if f.stated_cash is not None and differs(f.stated_cash, cash):
            msg = "cash flow stated " + fmt(f.stated_cash) + ", expected " + fmt(cash) + " (" + f.basis + " price, rate " + fmt(f.rate) + ")"
            if f.stated_cash * cash < ZERO:
                msg += "; the sign is opposite (a positive rate is paid by longs to shorts)"
            add(f.ident, "funding", "error", msg)
        apart = differs(simple, comp)
        if f.stated_simple is not None and differs(f.stated_simple, simple):
            note = "; this is the compounded value, the labels look swapped" if apart and not differs(f.stated_simple, comp) else ""
            add(f.ident, "funding", "error", "simple APR stated " + fmt(f.stated_simple) + ", expected " + fmt(simple) + note)
        if f.stated_compounded is not None and differs(f.stated_compounded, comp):
            note = "; this is the simple value, the labels look swapped" if apart and not differs(f.stated_compounded, simple) else ""
            add(f.ident, "funding", "error", "compounded APR stated " + fmt(f.stated_compounded) + ", expected " + fmt(comp) + note)
    return found
