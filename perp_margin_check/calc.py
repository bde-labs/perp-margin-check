from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from typing import List, Optional, Tuple

from .model import HOURS_PER_YEAR, Funding, Position, Tier

ZERO = Decimal(0)
ONE = Decimal(1)


def amounts(tiers: List[Tier]) -> List[Decimal]:
    out = [ZERO]
    for n in range(1, len(tiers)):
        out.append(out[n - 1] + tiers[n].floor * (tiers[n].mmr - tiers[n - 1].mmr))
    return out


def tier_index(tiers: List[Tier], notional: Decimal) -> Optional[int]:
    for n, t in enumerate(tiers):
        if t.floor <= notional < t.cap:
            return n
    if notional == tiers[-1].cap:
        return len(tiers) - 1
    return None


def maint(tiers: List[Tier], amts: List[Decimal], notional: Decimal) -> Optional[Tuple[int, Decimal]]:
    n = tier_index(tiers, notional)
    if n is None:
        return None
    return n, notional * tiers[n].mmr - amts[n]


def bankruptcy_raw(p: Position) -> Decimal:
    if p.sign > 0:
        return p.entry * (p.leverage - ONE) / p.leverage
    return p.entry * (p.leverage + ONE) / p.leverage


def bankruptcy(p: Position) -> Decimal:
    steps = bankruptcy_raw(p) / p.tick
    mode = ROUND_CEILING if p.sign > 0 else ROUND_FLOOR
    return steps.to_integral_value(rounding=mode) * p.tick


def liq_with(p: Position, tier: Tier, amount: Decimal) -> Decimal:
    s = Decimal(p.sign)
    fee_cost = p.size * bankruptcy_raw(p) * p.fee
    top = p.margin + amount - s * p.size * p.entry - fee_cost
    return top / (p.size * tier.mmr - s * p.size)


def liquidation(p: Position, tiers: List[Tier], amts: List[Decimal]) -> Tuple[Optional[Decimal], Optional[int], str]:
    first = tier_index(tiers, p.size * p.entry)
    if first is None:
        return None, None, "the entry notional is above the last tier cap"
    price = liq_with(p, tiers[first], amts[first])
    if price <= 0:
        return price, first, ""
    second = tier_index(tiers, p.size * price)
    if second is None:
        return None, None, "the notional at the liquidation price is above the last tier cap"
    if second != first:
        return liq_with(p, tiers[second], amts[second]), second, ""
    return price, first, ""


def funding_cash(f: Funding) -> Decimal:
    price = f.mark if f.basis == "mark" else f.oracle
    return -Decimal(f.sign) * f.size * price * f.rate


def apr_simple(f: Funding) -> Decimal:
    return f.rate * HOURS_PER_YEAR / f.interval


def apr_compounded(f: Funding) -> Decimal:
    return (ONE + f.rate) ** (HOURS_PER_YEAR / f.interval) - ONE
