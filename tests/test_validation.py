"""Input parsing and validation: every invalid class gets its documented message."""

import pytest

from stockfolio import config
from stockfolio.models import ValidatedInput, ValidationError
from stockfolio.validation import format_money, parse_amount, parse_profile, validate_inputs

REQUIRED = "Enter an investment amount."
NOT_A_NUMBER = "Enter the amount as a number, for example 10000."
NOT_POSITIVE = "The amount must be greater than $0."
TOO_PRECISE = "Use at most two decimal places (cents)."
TOO_SMALL = "The amount must be at least $1.00."
TOO_LARGE = "The amount must be at most $100,000,000.00."
PROFILE_REQUIRED = "Choose a risk profile."
PROFILE_UNKNOWN = "Choose Conservative, Balanced, or Growth."


def amount_error(raw: object) -> str:
    with pytest.raises(ValidationError) as caught:
        parse_amount(raw)
    assert set(caught.value.errors) == {"amount"}
    return caught.value.errors["amount"]


@pytest.mark.parametrize(
    "raw, message",
    [
        (None, REQUIRED),
        ("", REQUIRED),
        ("   ", REQUIRED),
        ("\t\n", REQUIRED),
        ("-5", NOT_POSITIVE),
        ("$-5", NOT_POSITIVE),
        ("-$5", NOT_POSITIVE),
        ("0", NOT_POSITIVE),
        ("0.00", NOT_POSITIVE),
        ("$0", NOT_POSITIVE),
        ("-0", NOT_POSITIVE),
        (0, NOT_POSITIVE),
        (0.0, NOT_POSITIVE),
        (-5, NOT_POSITIVE),
        (-0.01, NOT_POSITIVE),
        ("abc", NOT_A_NUMBER),
        ("12abc", NOT_A_NUMBER),
        ("1e5", NOT_A_NUMBER),
        ("nan", NOT_A_NUMBER),
        ("NaN", NOT_A_NUMBER),
        ("inf", NOT_A_NUMBER),
        ("-inf", NOT_A_NUMBER),
        ("Infinity", NOT_A_NUMBER),
        ("--5", NOT_A_NUMBER),
        ("$$5", NOT_A_NUMBER),
        ("5$", NOT_A_NUMBER),
        ("$ 5", NOT_A_NUMBER),
        ("1 000", NOT_A_NUMBER),
        ("1,00", NOT_A_NUMBER),
        ("1,0000", NOT_A_NUMBER),
        ("10,00.00", NOT_A_NUMBER),
        (",100", NOT_A_NUMBER),
        ("0,100", NOT_A_NUMBER),
        ("1.2.3", NOT_A_NUMBER),
        ("0x10", NOT_A_NUMBER),
        ("\u0663\u0663", NOT_A_NUMBER),
        (True, NOT_A_NUMBER),
        (False, NOT_A_NUMBER),
        (float("nan"), NOT_A_NUMBER),
        (float("inf"), NOT_A_NUMBER),
        (float("-inf"), NOT_A_NUMBER),
        ([100], NOT_A_NUMBER),
        ({"amount": 100}, NOT_A_NUMBER),
        ("10.123", TOO_PRECISE),
        ("$1,000.999", TOO_PRECISE),
        ("0.001", TOO_PRECISE),
        (10.123, TOO_PRECISE),
        ("0.99", TOO_SMALL),
        ("$0.50", TOO_SMALL),
        (0.5, TOO_SMALL),
        ("100000000.01", TOO_LARGE),
        ("$100,000,001", TOO_LARGE),
        (1e9, TOO_LARGE),
        (10**12, TOO_LARGE),
    ],
)
def test_invalid_amounts_get_the_documented_message(raw, message):
    assert amount_error(raw) == message


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("10000", 10000.0),
        ("$10,000.50", 10000.5),
        (" 2500 ", 2500.0),
        ("1,000,000", 1_000_000.0),
        ("$1,234,567.89", 1_234_567.89),
        ("12.3", 12.3),
        ("$5", 5.0),
        ("0001500", 1500.0),
        ("1", 1.0),
        ("1.00", 1.0),
        ("100000000", 100_000_000.0),
        ("$100,000,000.00", 100_000_000.0),
        (1000, 1000.0),
        (99.5, 99.5),
        (2500.25, 2500.25),
    ],
)
def test_valid_amounts_parse_to_float(raw, expected):
    result = parse_amount(raw)
    assert result == expected
    assert type(result) is float


def test_limit_messages_name_the_configured_limits():
    assert TOO_SMALL == f"The amount must be at least {format_money(config.MIN_AMOUNT)}."
    assert TOO_LARGE == f"The amount must be at most {format_money(config.MAX_AMOUNT)}."


def test_limits_are_inclusive():
    assert parse_amount(config.MIN_AMOUNT) == config.MIN_AMOUNT
    assert parse_amount(config.MAX_AMOUNT) == config.MAX_AMOUNT


def test_format_money():
    assert format_money(1) == "$1.00"
    assert format_money(1234567.891) == "$1,234,567.89"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("conservative", "conservative"),
        ("Conservative", "conservative"),
        ("  BALANCED  ", "balanced"),
        ("Growth\n", "growth"),
        ("gRoWtH", "growth"),
    ],
)
def test_profile_matches_case_insensitively_and_trimmed(raw, expected):
    assert parse_profile(raw) == expected


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_blank_profile(raw):
    with pytest.raises(ValidationError) as caught:
        parse_profile(raw)
    assert caught.value.errors == {"profile": PROFILE_REQUIRED}


@pytest.mark.parametrize("raw", ["aggressive", "growthh", "con", "balanced growth", 5, ["growth"]])
def test_unknown_profile(raw):
    with pytest.raises(ValidationError) as caught:
        parse_profile(raw)
    assert caught.value.errors == {"profile": PROFILE_UNKNOWN}


def test_every_configured_profile_is_accepted():
    for key, params in config.RISK_PROFILES.items():
        assert parse_profile(params["label"]) == key


def test_validate_inputs_returns_validated_input():
    assert validate_inputs("$10,000", " Growth ") == ValidatedInput(10000.0, "growth")


def test_validate_inputs_collects_both_errors():
    with pytest.raises(ValidationError) as caught:
        validate_inputs("abc", "")
    assert caught.value.errors == {"amount": NOT_A_NUMBER, "profile": PROFILE_REQUIRED}
    assert NOT_A_NUMBER in str(caught.value) and PROFILE_REQUIRED in str(caught.value)


@pytest.mark.parametrize(
    "amount, profile, expected",
    [
        ("", "growth", {"amount": REQUIRED}),
        ("10000", "risky", {"profile": PROFILE_UNKNOWN}),
        ("-1", None, {"amount": NOT_POSITIVE, "profile": PROFILE_REQUIRED}),
    ],
)
def test_validate_inputs_reports_only_failing_fields(amount, profile, expected):
    with pytest.raises(ValidationError) as caught:
        validate_inputs(amount, profile)
    assert caught.value.errors == expected
