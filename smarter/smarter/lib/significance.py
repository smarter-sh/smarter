"""
Tests of statistical significance, for the reports of A/B tests, with Python's standard library alone.

A test answers one question: if the two things being compared were in fact equally good, how likely is a difference
at least as large as the one that was seen? That probability is the test's p-value. A small one, below
:data:`SIGNIFICANCE_LEVEL`, means that the difference is unlikely to be chance.

- :func:`sign_test_p_value` compares two things that people picked between, one pick at a time: a side-by-side test's
  pairs of answers.
- :func:`two_proportion_p_value` compares two rates, each from its own group of people: a split test's like rates.
"""

import math

SIGNIFICANCE_LEVEL = 0.05
"""The p-value below which a difference is taken to be real: a 1 in 20 chance that it is not."""


def sign_test_p_value(wins: int, losses: int) -> float:
    """
    Return the two-sided p-value of a sign test: how likely a split at least this uneven is, if each pick were a coin's.

    toss.

    Picks that preferred neither, or both, say nothing about which is better, and are left out by the caller.

    :param wins: How many picks preferred the first thing.
    :param losses: How many preferred the second.
    :returns: The p-value, from 0 to 1. It is 1 without any picks.
    """
    picks = wins + losses
    if picks == 0:
        return 1.0
    fewer = min(wins, losses)
    # the chance of a split this uneven or more, toward the side that got fewer picks: the sum of the binomial
    # probabilities of 0 to "fewer" picks out of "picks", each 1 in 2. math.comb(n, k) is the number of ways to choose
    # k of n.
    ways = 0
    for count in range(fewer + 1):
        ways += math.comb(picks, count)
    one_side = ways / 2**picks
    # two-sided: a split this uneven toward either side.
    p_value = min(1.0, 2 * one_side)
    return p_value


def two_proportion_p_value(successes_a: int, total_a: int, successes_b: int, total_b: int) -> float:
    """
    Return the two-sided p-value of a two-proportion z-test: how likely a difference between two rates at least this.

    large is, if both groups had the same rate.

    :param successes_a: How many of the first group succeeded, e.g. the likes of the control's answers.
    :param total_a: The size of the first group, e.g. the control's likes and dislikes.
    :param successes_b: How many of the second group succeeded.
    :param total_b: The size of the second group.
    :returns: The p-value, from 0 to 1. It is 1 when either group is empty, or every answer of both is the same.
    """
    if total_a == 0 or total_b == 0:
        return 1.0
    rate_a = successes_a / total_a
    rate_b = successes_b / total_b
    # the rate of both groups together, which is what each would be if there were no difference.
    pooled = (successes_a + successes_b) / (total_a + total_b)
    variance = pooled * (1 - pooled) * (1 / total_a + 1 / total_b)
    if variance == 0:
        return 1.0
    z = (rate_b - rate_a) / math.sqrt(variance)
    # the chance that a normal variable is at least |z| away from 0, either way: erfc(|z| / sqrt(2)).
    p_value = math.erfc(abs(z) / math.sqrt(2))
    return p_value


__all__ = ["SIGNIFICANCE_LEVEL", "sign_test_p_value", "two_proportion_p_value"]
