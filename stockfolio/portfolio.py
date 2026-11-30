"""Portfolio arithmetic: weight bounding and rounding, dollar allocation, returns, comparisons."""

from __future__ import annotations

import math
from collections.abc import Sequence

from stockfolio import config
from stockfolio.models import Comparison, DeclineScenario, ScenarioLine

_TOLERANCE = 1e-12
# Scaled shares are rounded to this many places before flooring, so float noise such as
# 2899.9999999999995 (from 0.29 * 10000) is treated as 2900 rather than 2899 plus a remainder.
_SHARE_PLACES = 6


def _largest_remainder(shares: dict[str, float], total_units: int) -> dict[str, int]:
    """Split `total_units` into integers close to `shares`: floor each, then hand the leftover
    units to the largest remainders (ties go to the earlier key)."""
    cleaned = {key: round(share, _SHARE_PLACES) for key, share in shares.items()}
    units = {key: math.floor(share) for key, share in cleaned.items()}
    leftover = total_units - sum(units.values())
    if not 0 <= leftover <= len(units):
        raise ValueError("Shares do not add up to the total being split.")
    position = {key: index for index, key in enumerate(cleaned)}
    by_remainder = sorted(cleaned, key=lambda key: (units[key] - cleaned[key], position[key]))
    for key in by_remainder[:leftover]:
        units[key] += 1
    return units


def _normalized(raw: dict[str, float], allow_zero: bool = True) -> dict[str, float]:
    if not raw:
        raise ValueError("At least one weight is required.")
    if any(not math.isfinite(v) or v < 0 or (v == 0 and not allow_zero) for v in raw.values()):
        raise ValueError("Weights must be finite and positive.")
    total = math.fsum(raw.values())
    if total <= 0:
        raise ValueError("Weights must not all be zero.")
    return {key: float(value) / total for key, value in raw.items()}


def bound_weights(
    raw: dict[str, float],
    min_w: float = config.MIN_WEIGHT,
    max_w: float = config.MAX_WEIGHT,
) -> dict[str, float]:
    """Normalize positive raw weights to sum to 1, then bound each to [min_w, max_w].

    Iterative capping: weights outside a bound are set to that bound and the leftover is
    spread over the unbounded weights in proportion to their size, repeating until nothing
    moves. When one pass breaks both bounds, only the side with the larger total violation
    is fixed in that pass: spreading the money freed by the caps can lift small weights back
    above the floor (and vice versa), so fixing both at once could lock a weight wrongly.
    The result is the unique split where unbounded weights stay proportional to the raw ones.
    Raises ValueError when no split satisfies the bounds (e.g. 4 weights with max_w = 0.2).
    """
    weights = _normalized(raw, allow_zero=False)
    count = len(weights)
    if not 0 <= min_w <= max_w:
        raise ValueError("Weight bounds must satisfy 0 <= min_w <= max_w.")
    if count * min_w > 1 + _TOLERANCE or count * max_w < 1 - _TOLERANCE:
        raise ValueError(
            f"{count} weights cannot each lie in [{min_w:.0%}, {max_w:.0%}] and sum to 100%."
        )

    fixed: dict[str, float] = {}
    while len(fixed) < count:
        free = [key for key in weights if key not in fixed]
        budget = 1.0 - math.fsum(fixed.values())
        free_total = math.fsum(weights[key] for key in free)
        proposal = {key: weights[key] * budget / free_total for key in free}
        excess = math.fsum(w - max_w for w in proposal.values() if w > max_w + _TOLERANCE)
        shortfall = math.fsum(min_w - w for w in proposal.values() if w < min_w - _TOLERANCE)
        if excess == 0 and shortfall == 0:
            fixed.update(proposal)
            break
        if excess >= shortfall:
            fixed.update({k: max_w for k, w in proposal.items() if w > max_w + _TOLERANCE})
        else:
            fixed.update({k: min_w for k, w in proposal.items() if w < min_w - _TOLERANCE})
    return {key: float(fixed[key]) for key in weights}


def round_weights(
    weights: dict[str, float], decimals: int = config.WEIGHT_DECIMALS
) -> dict[str, float]:
    """Round weights to `decimals` places with the largest-remainder method so they sum to
    exactly 1 (exactly 10**decimals units)."""
    normalized = _normalized(weights)
    factor = 10**decimals
    units = _largest_remainder({k: w * factor for k, w in normalized.items()}, factor)
    return {key: units[key] / factor for key in weights}


def _to_cents(amount: float) -> int:
    return int(round(round(amount, 2) * 100))


def allocate_dollars(amount: float, weights: dict[str, float]) -> dict[str, float]:
    """Split `amount` by weight in whole cents (largest remainder); the parts sum to exactly
    round(amount, 2)."""
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("The amount to allocate must be a positive number.")
    total_cents = _to_cents(amount)
    normalized = _normalized(weights)
    cents = _largest_remainder({k: w * total_cents for k, w in normalized.items()}, total_cents)
    return {key: cents[key] / 100 for key in weights}


def portfolio_return(weights: dict[str, float], returns: dict[str, float]) -> float:
    """Weighted historical return: sum(w_i * r_i)."""
    return math.fsum(weight * returns[ticker] for ticker, weight in weights.items())


def final_value(amount: float, portfolio_ret: float) -> float:
    """What `amount` would have grown to at the given return, rounded to cents."""
    return round(amount * (1.0 + portfolio_ret), 2)


def equal_weight_comparison(
    amount: float,
    tickers: Sequence[str],
    returns: dict[str, float],
    label: str,
    description: str,
) -> Comparison:
    """The same amount split equally (1/n each) across `tickers`, for comparison."""
    if not tickers:
        raise ValueError("A comparison needs at least one ticker.")
    weights = {ticker: 1.0 / len(tickers) for ticker in tickers}
    ret = portfolio_return(weights, returns)
    value = final_value(amount, ret)
    return Comparison(
        label=label,
        description=description,
        tickers=tuple(tickers),
        weights=weights,
        portfolio_return=ret,
        final_value=value,
        gain=round(value - amount, 2),
    )


def decline_scenario(
    allocations: dict[str, float], decline: float = config.DECLINE_SCENARIO
) -> DeclineScenario:
    """Estimate the loss if every holding fell by `decline` (0.10 = 10%).

    The total loss is round(starting value * decline, 2); it is split across holdings in whole
    cents by largest remainder, so each line's loss is its amount * decline to the cent and the
    lines add up exactly to the totals.
    """
    if not allocations:
        raise ValueError("A scenario needs at least one holding.")
    if not 0 <= decline <= 1:
        raise ValueError("The decline must be a fraction between 0 and 1.")
    amount_cents = {ticker: _to_cents(value) for ticker, value in allocations.items()}
    starting_cents = sum(amount_cents.values())
    loss_total_cents = int(round(starting_cents * decline))
    loss_cents = _largest_remainder(
        {ticker: cents * decline for ticker, cents in amount_cents.items()}, loss_total_cents
    )
    lines = tuple(
        ScenarioLine(
            ticker=ticker,
            amount=cents / 100,
            loss=loss_cents[ticker] / 100,
            remaining=(cents - loss_cents[ticker]) / 100,
        )
        for ticker, cents in amount_cents.items()
    )
    return DeclineScenario(
        decline_pct=float(decline),
        starting_value=starting_cents / 100,
        estimated_loss=loss_total_cents / 100,
        remaining_value=(starting_cents - loss_total_cents) / 100,
        lines=lines,
    )
