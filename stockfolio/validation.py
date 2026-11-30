"""Parsing and validation of the two user inputs: investment amount and risk profile."""

from __future__ import annotations

import math
import re
from decimal import Decimal

from stockfolio import config
from stockfolio.models import ValidatedInput, ValidationError

AMOUNT_REQUIRED = "Enter an investment amount."
AMOUNT_NOT_A_NUMBER = "Enter the amount as a number, for example 10000."
AMOUNT_NOT_POSITIVE = "The amount must be greater than $0."
AMOUNT_TOO_PRECISE = "Use at most two decimal places (cents)."
PROFILE_REQUIRED = "Choose a risk profile."
PROFILE_UNKNOWN = "Choose Conservative, Balanced, or Growth."

# Optional sign/dollar prefix, then plain digits or correctly grouped thousands, then decimals.
# A minus sign is recognised only so that negative amounts get the "greater than $0" message.
_AMOUNT_PATTERN = re.compile(
    r"(?P<prefix>-\$|\$-|-|\$)?"
    r"(?P<whole>[1-9][0-9]{0,2}(?:,[0-9]{3})+|[0-9]+)"
    r"(?:\.(?P<fraction>[0-9]+))?",
    re.ASCII,
)


def format_money(value: float) -> str:
    """Format dollars with thousands separators and cents, e.g. `$10,000.00`."""
    return f"${value:,.2f}"


AMOUNT_TOO_SMALL = f"The amount must be at least {format_money(config.MIN_AMOUNT)}."
AMOUNT_TOO_LARGE = f"The amount must be at most {format_money(config.MAX_AMOUNT)}."


def _amount_error(message: str) -> ValidationError:
    return ValidationError({"amount": message})


def _to_decimal(raw: object) -> tuple[Decimal, int]:
    """Return the exact value and its number of decimal places, or raise ValidationError."""
    if raw is None:
        raise _amount_error(AMOUNT_REQUIRED)
    if isinstance(raw, bool):
        raise _amount_error(AMOUNT_NOT_A_NUMBER)
    if isinstance(raw, int):
        return Decimal(raw), 0
    if isinstance(raw, float):
        if not math.isfinite(raw):
            raise _amount_error(AMOUNT_NOT_A_NUMBER)
        exact = Decimal(repr(raw))
        return exact, max(0, -int(exact.as_tuple().exponent))
    if not isinstance(raw, str):
        raise _amount_error(AMOUNT_NOT_A_NUMBER)

    text = raw.strip()
    if not text:
        raise _amount_error(AMOUNT_REQUIRED)
    match = _AMOUNT_PATTERN.fullmatch(text)
    if match is None:
        raise _amount_error(AMOUNT_NOT_A_NUMBER)
    fraction = match["fraction"] or ""
    digits = match["whole"].replace(",", "") + (f".{fraction}" if fraction else "")
    value = Decimal(digits)
    if "-" in (match["prefix"] or ""):
        value = -value
    return value, len(fraction)


def parse_amount(raw: object) -> float:
    """Parse an investment amount from form text or a JSON number; return dollars as a float."""
    value, decimals = _to_decimal(raw)
    if value <= 0:
        raise _amount_error(AMOUNT_NOT_POSITIVE)
    if decimals > 2:
        raise _amount_error(AMOUNT_TOO_PRECISE)
    if value < Decimal(str(config.MIN_AMOUNT)):
        raise _amount_error(AMOUNT_TOO_SMALL)
    if value > Decimal(str(config.MAX_AMOUNT)):
        raise _amount_error(AMOUNT_TOO_LARGE)
    return float(value)


def parse_profile(raw: object) -> str:
    """Match a risk profile name case-insensitively; return its key in `config.RISK_PROFILES`."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise ValidationError({"profile": PROFILE_REQUIRED})
    key = raw.strip().lower() if isinstance(raw, str) else None
    if key not in config.RISK_PROFILES:
        raise ValidationError({"profile": PROFILE_UNKNOWN})
    return key


def validate_inputs(amount_raw: object, profile_raw: object) -> ValidatedInput:
    """Validate both fields, reporting every field error together."""
    errors: dict[str, str] = {}
    amount = profile_key = None
    try:
        amount = parse_amount(amount_raw)
    except ValidationError as exc:
        errors.update(exc.errors)
    try:
        profile_key = parse_profile(profile_raw)
    except ValidationError as exc:
        errors.update(exc.errors)
    if errors:
        raise ValidationError(errors)
    return ValidatedInput(amount=amount, profile_key=profile_key)
