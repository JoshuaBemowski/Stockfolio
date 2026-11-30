"""Weight bounding/rounding, cent-exact allocation, returns, comparisons and the decline scenario."""

import random

import pytest

from stockfolio import config
from stockfolio.models import Comparison
from stockfolio.portfolio import (
    allocate_dollars,
    bound_weights,
    decline_scenario,
    equal_weight_comparison,
    final_value,
    portfolio_return,
    round_weights,
)

FAKE_WEIGHTS = {"EEE": 0.4, "HHH": 0.3213, "BBB": 0.146, "CCC": 0.1327}


def cents(values) -> int:
    return sum(round(v * 100) for v in values)


def basis_points(weights: dict[str, float]) -> int:
    return sum(round(w * 10_000) for w in weights.values())


def assert_bounded(weights: dict[str, float]) -> None:
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-12)
    for w in weights.values():
        assert config.MIN_WEIGHT - 1e-12 <= w <= config.MAX_WEIGHT + 1e-12


def reference_bounded(raw: dict[str, float], low: float, high: float) -> dict[str, float]:
    """Independent solver: bisect for the scale s with sum(clip(s * raw_i)) == 1."""

    def clipped(scale: float) -> dict[str, float]:
        return {k: min(max(scale * v, low), high) for k, v in raw.items()}

    lo, hi = 0.0, 1.0
    while sum(clipped(hi).values()) < 1:
        hi *= 2
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if sum(clipped(mid).values()) < 1 else (lo, mid)
    return clipped(hi)


def random_raw_weights(rng: random.Random, count: int) -> dict[str, float]:
    return {f"s{i}": rng.uniform(0.05, 3.0) ** 3 for i in range(count)}


class TestBoundWeights:
    def test_weights_already_within_bounds_are_unchanged(self):
        raw = {"a": 0.3, "b": 0.3, "c": 0.2, "d": 0.2}
        assert bound_weights(raw) == pytest.approx(raw)

    def test_raw_weights_are_normalized_first(self):
        assert bound_weights({"a": 3, "b": 3, "c": 2, "d": 2}) == pytest.approx(
            {"a": 0.3, "b": 0.3, "c": 0.2, "d": 0.2}
        )

    def test_dominant_weight_is_capped_and_excess_spread_proportionally(self):
        result = bound_weights({"a": 0.55, "b": 0.15, "c": 0.15, "d": 0.15})
        assert result == pytest.approx({"a": 0.4, "b": 0.2, "c": 0.2, "d": 0.2})

    def test_tiny_weight_is_floored_and_the_rest_scaled_down(self):
        result = bound_weights({"a": 0.3, "b": 0.3, "c": 0.35, "d": 0.05})
        scale = 0.9 / 0.95
        assert result == pytest.approx({"a": 0.3 * scale, "b": 0.3 * scale, "c": 0.35 * scale, "d": 0.1})

    def test_money_freed_by_the_cap_can_lift_a_small_weight_above_the_floor(self):
        # d starts below 10%, but after a is capped the leftover lifts it to 12%.
        result = bound_weights({"a": 0.6, "b": 0.2, "c": 0.12, "d": 0.08})
        assert result == pytest.approx({"a": 0.4, "b": 0.3, "c": 0.18, "d": 0.12})

    def test_capping_cascades_until_nothing_moves(self):
        # Pass 1 caps a; spreading its excess pushes d further under the floor, so pass 2 floors d.
        result = bound_weights({"a": 0.45, "b": 0.35, "c": 0.12, "d": 0.08})
        assert result == pytest.approx({"a": 0.4, "b": 0.5 * 35 / 47, "c": 0.5 * 12 / 47, "d": 0.1})

    def test_two_weights_can_end_up_capped(self):
        result = bound_weights({"a": 0.5, "b": 0.38, "c": 0.06, "d": 0.06})
        assert result == pytest.approx({"a": 0.4, "b": 0.4, "c": 0.1, "d": 0.1})

    def test_unbounded_weights_keep_their_raw_proportions(self):
        raw = {"a": 9.0, "b": 3.0, "c": 2.0, "d": 1.5}
        result = bound_weights(raw)
        assert result["a"] == pytest.approx(0.4)
        assert result["b"] / result["c"] == pytest.approx(3.0 / 2.0)
        assert result["c"] / result["d"] == pytest.approx(2.0 / 1.5)

    @pytest.mark.parametrize(
        "raw",
        [
            {"a": 100.0, "b": 1.0, "c": 1.0, "d": 1.0},
            {"a": 1.0, "b": 1.0, "c": 1.0, "d": 1.0},
            {"a": 18.55, "b": 5.88, "c": 2.67, "d": 2.43},
            {"a": 0.51, "b": 0.21, "c": 0.11, "d": 0.11},
            {"a": 5.0, "b": 4.0, "c": 0.01, "d": 0.01},
            {"a": 1.0, "b": 2.0, "c": 3.0, "d": 4.0, "e": 50.0},
        ],
    )
    def test_results_always_sum_to_one_within_bounds(self, raw):
        assert_bounded(bound_weights(raw))

    @pytest.mark.parametrize("seed", range(20))
    def test_matches_an_independent_solver_on_random_inputs(self, seed):
        rng = random.Random(seed)
        for _ in range(25):
            raw = random_raw_weights(rng, rng.randint(3, 10))
            result = bound_weights(raw)
            assert_bounded(result)
            assert result == pytest.approx(reference_bounded(raw, 0.10, 0.40), abs=1e-9)

    def test_keeps_key_order(self):
        assert list(bound_weights({"z": 1.0, "a": 2.0, "m": 3.0})) == ["z", "a", "m"]

    def test_bounds_that_force_equal_weights(self):
        assert bound_weights({"a": 5, "b": 1, "c": 1, "d": 1}, max_w=0.25) == pytest.approx(
            {"a": 0.25, "b": 0.25, "c": 0.25, "d": 0.25}
        )

    @pytest.mark.parametrize(
        "raw, min_w, max_w",
        [
            ({"a": 1, "b": 1, "c": 1, "d": 1}, 0.1, 0.2),
            ({k: 1.0 for k in "abcdefghijk"}, 0.1, 0.4),
            ({"a": 1.0}, 0.1, 0.4),
        ],
    )
    def test_infeasible_bounds_raise(self, raw, min_w, max_w):
        with pytest.raises(ValueError):
            bound_weights(raw, min_w=min_w, max_w=max_w)

    @pytest.mark.parametrize(
        "raw", [{}, {"a": 1.0, "b": 0.0}, {"a": 1.0, "b": -1.0}, {"a": 1.0, "b": float("nan")}]
    )
    def test_invalid_raw_weights_raise(self, raw):
        with pytest.raises(ValueError):
            bound_weights(raw, min_w=0.0, max_w=1.0)

    def test_inverted_bounds_raise(self):
        with pytest.raises(ValueError):
            bound_weights({"a": 1.0, "b": 1.0}, min_w=0.6, max_w=0.4)


class TestRoundWeights:
    def test_thirds_sum_to_exactly_one(self):
        result = round_weights({"a": 1 / 3, "b": 1 / 3, "c": 1 / 3})
        assert result == {"a": 0.3334, "b": 0.3333, "c": 0.3333}
        assert basis_points(result) == 10_000

    def test_largest_remainder_gets_the_extra_unit(self):
        result = round_weights({"a": 0.12344, "b": 0.12347, "c": 0.75309})
        # Floors 1234 + 1234 + 7530 = 9998: the two largest remainders (.9 and .7) get +1.
        assert result == {"a": 0.1234, "b": 0.1235, "c": 0.7531}

    def test_exact_weights_are_unchanged(self):
        assert round_weights(FAKE_WEIGHTS) == FAKE_WEIGHTS

    def test_other_precisions(self):
        assert round_weights({"a": 0.333, "b": 0.333, "c": 0.334}, decimals=2) == {
            "a": 0.33, "b": 0.33, "c": 0.34
        }

    def test_input_is_normalized(self):
        assert round_weights({"a": 1, "b": 1, "c": 2}) == {"a": 0.25, "b": 0.25, "c": 0.5}

    def test_zero_weights_are_allowed_but_not_all_zero(self):
        assert round_weights({"a": 0.0, "b": 1.0}) == {"a": 0.0, "b": 1.0}
        with pytest.raises(ValueError):
            round_weights({"a": 0.0, "b": 0.0})

    @pytest.mark.parametrize("count", [3, 4, 6, 7, 9, 11])
    def test_equal_splits_sum_to_exactly_one(self, count):
        result = round_weights({str(i): 1 / count for i in range(count)})
        assert basis_points(result) == 10_000
        assert sum(result.values()) == pytest.approx(1.0, abs=1e-12)
        assert max(result.values()) - min(result.values()) <= 0.0001 + 1e-12

    @pytest.mark.parametrize("seed", range(10))
    def test_random_bounded_weights_round_to_exactly_one(self, seed):
        rng = random.Random(seed)
        for _ in range(50):
            bounded = bound_weights(random_raw_weights(rng, rng.randint(3, 10)))
            rounded = round_weights(bounded)
            assert basis_points(rounded) == 10_000
            for key, value in rounded.items():
                assert abs(value - bounded[key]) < 0.0001
                assert config.MIN_WEIGHT <= value <= config.MAX_WEIGHT

    def test_float_noise_does_not_steal_a_unit(self):
        # 0.29 * 10000 is 2899.9999999999995 in binary floating point.
        assert round_weights({"a": 0.29, "b": 0.71}) == {"a": 0.29, "b": 0.71}


class TestAllocateDollars:
    @pytest.mark.parametrize("amount", [1.0, 100.01, 33.33, 10_000.0, 1_000_000.0, 99_999_999.99])
    @pytest.mark.parametrize(
        "weights",
        [
            FAKE_WEIGHTS,
            {"a": 0.25, "b": 0.25, "c": 0.25, "d": 0.25},
            {"a": 0.3334, "b": 0.3333, "c": 0.3333},
        ],
    )
    def test_parts_sum_exactly_and_respect_weights_to_the_cent(self, amount, weights):
        parts = allocate_dollars(amount, weights)
        assert list(parts) == list(weights)
        assert cents(parts.values()) == round(amount * 100)
        assert round(sum(parts.values()), 2) == round(amount, 2)
        for ticker, value in parts.items():
            assert round(value * 100) == pytest.approx(value * 100, abs=1e-6)
            assert abs(value - amount * weights[ticker]) < 0.01

    @pytest.mark.parametrize("seed", range(10))
    def test_random_amounts_sum_exactly(self, seed):
        rng = random.Random(seed)
        for _ in range(50):
            amount = rng.randint(100, 10_000_000_000) / 100
            weights = round_weights(bound_weights(random_raw_weights(rng, 4)))
            parts = allocate_dollars(amount, weights)
            assert cents(parts.values()) == round(amount * 100)
            assert all(abs(v - amount * weights[k]) < 0.01 for k, v in parts.items())
            scenario = decline_scenario(parts)
            assert abs(scenario.estimated_loss - amount * 0.10) <= 0.005 + 1e-9
            assert cents(l.loss for l in scenario.lines) == round(scenario.estimated_loss * 100)

    def test_leftover_cent_goes_to_the_largest_remainder(self):
        parts = allocate_dollars(100.01, {"a": 0.25, "b": 0.25, "c": 0.25, "d": 0.25})
        assert parts == {"a": 25.01, "b": 25.0, "c": 25.0, "d": 25.0}

    def test_one_dollar_in_thirds(self):
        thirds = {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}
        assert allocate_dollars(1.0, thirds) == {"a": 0.34, "b": 0.33, "c": 0.33}

    def test_exact_split(self):
        thirds = {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}
        assert allocate_dollars(33.33, thirds) == {"a": 11.11, "b": 11.11, "c": 11.11}
        assert allocate_dollars(10_000, FAKE_WEIGHTS) == {
            "EEE": 4000.0, "HHH": 3213.0, "BBB": 1460.0, "CCC": 1327.0
        }

    @pytest.mark.parametrize("amount", [0, -10.0, float("nan")])
    def test_invalid_amount_raises(self, amount):
        with pytest.raises(ValueError):
            allocate_dollars(amount, FAKE_WEIGHTS)


def test_portfolio_return_is_weighted_sum():
    returns = {"a": 0.5, "b": -0.1, "c": 9.9}
    assert portfolio_return({"a": 0.4, "b": 0.6}, returns) == pytest.approx(0.4 * 0.5 + 0.6 * -0.1)


def test_portfolio_return_hand_checked_on_fake_growth_weights():
    weights = {"AAA": 0.4, "FFF": 0.293, "CCC": 0.1535, "GGG": 0.1535}
    returns = {"AAA": 0.5, "FFF": 0.2, "CCC": 0.1, "GGG": 0.1}
    assert portfolio_return(weights, returns) == pytest.approx(0.2 + 0.0586 + 0.01535 + 0.01535)


def test_portfolio_return_needs_every_weighted_return():
    with pytest.raises(KeyError):
        portfolio_return({"a": 1.0}, {"b": 0.1})


@pytest.mark.parametrize(
    "amount, ret, expected",
    [
        (10_000, 0.14, 11_400.0),
        (1234.56, 0.1, 1358.02),
        (10_000, -0.25, 7_500.0),
        (10_000, 0.2893, 12_893.0),
    ],
)
def test_final_value_rounded_to_cents(amount, ret, expected):
    assert final_value(amount, ret) == expected


def test_equal_weight_comparison():
    returns = {"AAA": 0.5, "BBB": 0.1, "CCC": 0.1, "DDD": -0.25, "EEE": 0.05}
    result = equal_weight_comparison(10_000, ["AAA", "BBB", "CCC", "DDD"], returns, "Label", "Text")
    assert isinstance(result, Comparison)
    assert (result.label, result.description) == ("Label", "Text")
    assert result.tickers == ("AAA", "BBB", "CCC", "DDD")
    assert result.weights == {"AAA": 0.25, "BBB": 0.25, "CCC": 0.25, "DDD": 0.25}
    assert result.portfolio_return == pytest.approx((0.5 + 0.1 + 0.1 - 0.25) / 4)
    assert result.final_value == 11_125.0
    assert result.gain == 1_125.0


def test_equal_weight_comparison_gain_can_be_negative():
    result = equal_weight_comparison(1000, ["DDD"], {"DDD": -0.25}, "L", "D")
    assert (result.final_value, result.gain) == (750.0, -250.0)


def test_equal_weight_comparison_needs_tickers():
    with pytest.raises(ValueError):
        equal_weight_comparison(1000, [], {}, "L", "D")


class TestDeclineScenario:
    def test_ten_thousand_dollars_loses_one_thousand(self):
        scenario = decline_scenario({"EEE": 4000.0, "HHH": 3213.0, "BBB": 1460.0, "CCC": 1327.0})
        assert scenario.decline_pct == config.DECLINE_SCENARIO == 0.10
        assert scenario.starting_value == 10_000.0
        assert scenario.estimated_loss == 1_000.0
        assert scenario.remaining_value == 9_000.0
        assert [(l.ticker, l.amount, l.loss, l.remaining) for l in scenario.lines] == [
            ("EEE", 4000.0, 400.0, 3600.0),
            ("HHH", 3213.0, 321.3, 2891.7),
            ("BBB", 1460.0, 146.0, 1314.0),
            ("CCC", 1327.0, 132.7, 1194.3),
        ]

    @pytest.mark.parametrize(
        "allocations",
        [
            {"a": 3333.33, "b": 3333.33, "c": 3333.34},
            {"a": 2500.25, "b": 2500.25, "c": 2500.25, "d": 2500.25},
            {"a": 0.34, "b": 0.33, "c": 0.33},
            {"a": 12_345.67, "b": 8_765.43, "c": 1_111.11, "d": 999.99},
        ],
    )
    def test_lines_add_up_to_the_totals_exactly(self, allocations):
        scenario = decline_scenario(allocations)
        start = round(sum(allocations.values()), 2)
        assert scenario.starting_value == start
        assert scenario.estimated_loss == round(start * 0.10, 2)
        assert scenario.remaining_value == round(start - scenario.estimated_loss, 2)
        assert cents(l.amount for l in scenario.lines) == round(scenario.starting_value * 100)
        assert cents(l.loss for l in scenario.lines) == round(scenario.estimated_loss * 100)
        assert cents(l.remaining for l in scenario.lines) == round(scenario.remaining_value * 100)
        for line in scenario.lines:
            assert abs(line.loss - line.amount * 0.10) < 0.01
            assert round((line.amount - line.loss) * 100) == round(line.remaining * 100)

    def test_uneven_cents_go_to_the_largest_remainder(self):
        scenario = decline_scenario({"a": 3333.33, "b": 3333.33, "c": 3333.34})
        assert [l.loss for l in scenario.lines] == [333.33, 333.33, 333.34]
        assert [l.remaining for l in scenario.lines] == [3000.0, 3000.0, 3000.0]

    def test_custom_decline(self):
        scenario = decline_scenario({"a": 600.0, "b": 400.0}, decline=0.25)
        assert (scenario.estimated_loss, scenario.remaining_value) == (250.0, 750.0)
        assert [l.loss for l in scenario.lines] == [150.0, 100.0]

    @pytest.mark.parametrize("allocations, decline", [({}, 0.1), ({"a": 1.0}, 1.5), ({"a": 1.0}, -0.1)])
    def test_invalid_input_raises(self, allocations, decline):
        with pytest.raises(ValueError):
            decline_scenario(allocations, decline=decline)
