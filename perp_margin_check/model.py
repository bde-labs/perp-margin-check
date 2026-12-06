from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, getcontext
from typing import List, Optional

getcontext().prec = 60

NL = chr(10)
MAX_BYTES = 1000000
HOURS_PER_YEAR = Decimal(8760)
DEFAULT_TOLERANCE = Decimal("0.000001")
MICRO = Decimal("0.000001")
SIDES = ("long", "short")
BASES = ("mark", "oracle")
MIN_INTERVAL = Decimal("0.01")


class InputError(Exception):
    pass


def fmt(value: Decimal) -> str:
    if value.adjusted() > 40:
        return format(value, ".6e")
    text = format(value.quantize(MICRO, rounding=ROUND_HALF_UP), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


@dataclass
class Tier:
    floor: Decimal
    cap: Decimal
    mmr: Decimal
    stated_amount: Optional[Decimal]


@dataclass
class Position:
    ident: str
    sign: int
    size: Decimal
    entry: Decimal
    mark: Decimal
    margin: Decimal
    tick: Decimal
    leverage: Decimal
    fee: Decimal
    stated_mm: Optional[Decimal]
    stated_lp: Optional[Decimal]
    stated_bp: Optional[Decimal]


@dataclass
class Funding:
    ident: str
    sign: int
    size: Decimal
    mark: Decimal
    oracle: Decimal
    basis: str
    rate: Decimal
    interval: Decimal
    stated_cash: Optional[Decimal]
    stated_simple: Optional[Decimal]
    stated_compounded: Optional[Decimal]


@dataclass
class Case:
    label: str
    tiers: List[Tier]
    tolerance: Decimal
    positions: List[Position] = field(default_factory=list)
    funding: List[Funding] = field(default_factory=list)


@dataclass
class Finding:
    where: str
    check: str
    severity: str
    message: str
