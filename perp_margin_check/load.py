import json
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional

from .model import (
    BASES,
    DEFAULT_TOLERANCE,
    HOURS_PER_YEAR,
    MIN_INTERVAL,
    SIDES,
    Case,
    Funding,
    InputError,
    Position,
    Tier,
)


def read_text(raw: bytes, limit: int) -> str:
    if len(raw) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def obj(value: Any, what: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(what + " must be an object")
    return value


def need(data: Dict[str, Any], key: str, what: str) -> Any:
    if data.get(key) is None:
        raise InputError(what + " is missing " + key)
    return data[key]


def dec(value: Any, what: str) -> Decimal:
    if isinstance(value, str):
        if value == "" or value.strip() != value or "_" in value or not value.isascii():
            raise InputError(what + " is not a number")
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise InputError(what + " is not a number")
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise InputError(what + " must be a number")
    value = Decimal(value)
    if not value.is_finite():
        raise InputError(what + " must be finite")
    if value != 0 and (value.adjusted() > 12 or value.adjusted() < -12):
        raise InputError(what + " is out of range")
    return value


def number(data: Dict[str, Any], key: str, what: str, kind: str) -> Decimal:
    d = dec(need(data, key, what), what + "." + key)
    if kind == "positive" and d <= 0:
        raise InputError(what + "." + key + " must be greater than zero")
    if kind == "nonneg" and d < 0:
        raise InputError(what + "." + key + " must not be negative")
    return d


def optional(data: Dict[str, Any], key: str, what: str) -> Optional[Decimal]:
    if data.get(key) is None:
        return None
    return dec(data[key], what + "." + key)


def ident(data: Dict[str, Any], what: str, seen: List[str]) -> str:
    value = need(data, "id", what)
    if not isinstance(value, str) or value == "" or not value.isascii() or ":" in value or "/" in value or " " in value:
        raise InputError(what + " id must be a plain ASCII string")
    if value in seen:
        raise InputError(what + " id " + value + " is used twice")
    seen.append(value)
    return value


def side(data: Dict[str, Any], what: str) -> int:
    value = need(data, "side", what)
    if value not in SIDES:
        raise InputError(what + ".side must be long or short")
    return 1 if value == "long" else -1


def load_tiers(raw: Any) -> List[Tier]:
    if not isinstance(raw, list) or not raw:
        raise InputError("tiers must be a non-empty list")
    tiers: List[Tier] = []
    for n, item in enumerate(raw, 1):
        what = "tier " + str(n)
        data = obj(item, what)
        floor = number(data, "floor", what, "nonneg")
        cap = number(data, "cap", what, "positive")
        mmr = number(data, "mmr", what, "positive")
        stated = optional(data, "stated_amount", what)
        if cap <= floor:
            raise InputError(what + " cap must be above its floor")
        if mmr >= 1:
            raise InputError(what + " mmr must be below 1")
        if n == 1 and floor != 0:
            raise InputError("tier 1 floor must be 0")
        if tiers:
            prev = tiers[-1]
            if floor <= prev.floor:
                raise InputError("tiers are not sorted by floor")
            if floor != prev.cap:
                raise InputError("tier " + str(n) + " floor does not match the cap of tier " + str(n - 1) + " (gap or overlap)")
            if mmr < prev.mmr:
                raise InputError("tier " + str(n) + " mmr is lower than tier " + str(n - 1))
        tiers.append(Tier(floor, cap, mmr, stated))
    return tiers


def load_positions(raw: Any) -> List[Position]:
    if not isinstance(raw, list):
        raise InputError("positions must be a list")
    out: List[Position] = []
    seen: List[str] = []
    for n, item in enumerate(raw, 1):
        what = "position " + str(n)
        data = obj(item, what)
        name = ident(data, what, seen)
        stated = obj(data.get("stated") or {}, what + ".stated")
        fee = dec(data["taker_fee"], what + ".taker_fee") if data.get("taker_fee") is not None else Decimal(0)
        if fee < 0 or fee >= 1:
            raise InputError(what + ".taker_fee must be from 0 up to 1")
        leverage = number(data, "leverage", what, "positive")
        if leverage < 1:
            raise InputError(what + ".leverage must be at least 1")
        out.append(
            Position(
                name,
                side(data, what),
                number(data, "size", what, "positive"),
                number(data, "entry", what, "positive"),
                number(data, "mark", what, "positive"),
                number(data, "isolated_margin", what, "nonneg"),
                number(data, "tick", what, "positive"),
                leverage,
                fee,
                optional(stated, "mm", what + ".stated"),
                optional(stated, "liq_price", what + ".stated"),
                optional(stated, "bankruptcy_price", what + ".stated"),
            )
        )
    return out


def load_funding(raw: Any) -> List[Funding]:
    if not isinstance(raw, list):
        raise InputError("funding must be a list")
    out: List[Funding] = []
    seen: List[str] = []
    for n, item in enumerate(raw, 1):
        what = "funding row " + str(n)
        data = obj(item, what)
        name = ident(data, what, seen)
        stated = obj(data.get("stated") or {}, what + ".stated")
        basis = need(data, "basis", what)
        if basis not in BASES:
            raise InputError(what + ".basis must be mark or oracle")
        rate = number(data, "rate", what, "any")
        if rate <= -1 or rate > 1:
            raise InputError(what + ".rate must be above -1 and at most 1")
        hours = number(data, "interval_hours", what, "positive")
        if hours < MIN_INTERVAL or hours > HOURS_PER_YEAR:
            raise InputError(what + ".interval_hours must be from 0.01 to 8760")
        out.append(
            Funding(
                name,
                side(data, what),
                number(data, "size", what, "positive"),
                number(data, "mark", what, "positive"),
                number(data, "oracle", what, "positive"),
                basis,
                rate,
                hours,
                optional(stated, "cash_flow", what + ".stated"),
                optional(stated, "apr_simple", what + ".stated"),
                optional(stated, "apr_compounded", what + ".stated"),
            )
        )
    return out


def load_case(raw: Any) -> Case:
    data = obj(raw, "case")
    label = data.get("case", "")
    if not isinstance(label, str) or not label.isascii() or ":" in label or " " in label:
        raise InputError("case name must be a plain ASCII string")
    tol = dec(data["tolerance"], "tolerance") if data.get("tolerance") is not None else DEFAULT_TOLERANCE
    if tol < 0:
        raise InputError("tolerance must not be negative")
    return Case(label, load_tiers(data.get("tiers")), tol, load_positions(data.get("positions", [])), load_funding(data.get("funding", [])))


def load_cases(text: str) -> List[Case]:
    try:
        raw = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError):
        raise InputError("not valid JSON")
    items = raw if isinstance(raw, list) else [raw]
    if not items:
        raise InputError("the file holds no cases")
    cases = [load_case(i) for i in items]
    labels = [c.label for c in cases if c.label]
    if len(set(labels)) != len(labels):
        raise InputError("a case name is used twice")
    if len(cases) > 1 and len(labels) != len(cases):
        raise InputError("every case in a list needs a case name")
    return cases
