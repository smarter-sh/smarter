"""
Tests of statistical significance, for the reports of A/B tests, with Python's standard library alone.

A test answers one question: if the two things being compared were in fact equally good, how likely is a difference
at least as large as the one that was seen? That probability is the test's p-value. A small one, below
:data:`SIGNIFICANCE_LEVEL`, means that the difference is unlikely to be chance.

- :func:`sign_test_p_value` compares two things that people picked between, one pick at a time: a side-by-side test's
  pairs of answers. :func:`sign_test_with_ties_p_value` counts the picks that preferred neither thing too, as half a
  pick for each: a side-by-side test's "both", "neither" and "no opinion".
- :func:`mann_whitney_p_value` compares two groups of votes, each a like, a "no opinion" or a dislike, each from its own
  group of people: a split test's votes on the control's answers and on a variant's.
- :func:`two_proportion_p_value` compares two rates, each from its own group of people.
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


def sign_test_with_ties_p_value(wins: int, losses: int, ties: int) -> float:
    """
    Return the two-sided p-value of a sign test in which a tie counts as half a win and half a loss.

    A tie, a pick that preferred neither thing, weighs as much as any other pick: it makes the split nearer to even,
    and so a difference harder to call. Without ties, this is :func:`sign_test_p_value`. With them, it is the normal
    approximation of the same binomial test, whose statistic is the wins less the losses, ``(wins - losses) / sqrt(n)``
    standard deviations from 0, where ``n`` counts every pick, ties included.

    :param wins: How many picks preferred the first thing.
    :param losses: How many preferred the second.
    :param ties: How many preferred neither.
    :returns: The p-value, from 0 to 1. It is 1 without any picks.
    """
    if ties == 0:
        return sign_test_p_value(wins, losses)
    picks = wins + losses + ties
    z = (wins - losses) / math.sqrt(picks)
    # the chance that a normal variable is at least |z| away from 0, either way: erfc(|z| / sqrt(2)).
    p_value = math.erfc(abs(z) / math.sqrt(2))
    return p_value


def mann_whitney_p_value(counts_a: tuple[int, ...], counts_b: tuple[int, ...]) -> float:
    """
    Return the two-sided p-value of a Mann-Whitney U test of two groups of ordered votes, given as counts.

    The test asks whether a vote of one group tends to be higher than a vote of the other, e.g. whether the variant's
    answers get better votes than the control's. It needs no assumption about how far apart the votes are, only their
    order: a dislike, then "no opinion", then a like. Votes of the same value are ties, and share the average of their
    ranks, which the variance corrects for. It uses the normal approximation, which is close for the hundred or more
    votes per group that a verdict needs.

    :param counts_a: The first group's votes of each value, lowest value first, e.g. ``(dislikes, neutrals, likes)``.
    :param counts_b: The second group's, in the same order.
    :returns: The p-value, from 0 to 1. It is 1 when either group is empty, or every vote of both is the same.
    :raises ValueError: If the groups don't have the same number of values.
    """
    if len(counts_a) != len(counts_b):
        raise ValueError("Both groups must count the same values.")
    size_a = sum(counts_a)
    size_b = sum(counts_b)
    total = size_a + size_b
    if size_a == 0 or size_b == 0:
        return 1.0
    # rank every vote of both groups together, lowest first. The votes of one value hold the ranks after those of the
    # lower values, and each gets the average of them: its "midrank".
    rank_sum_b = 0.0
    tie_term = 0
    ranks_before = 0
    for count_a, count_b in zip(counts_a, counts_b):
        tied = count_a + count_b
        midrank = ranks_before + (tied + 1) / 2
        rank_sum_b += count_b * midrank
        tie_term += tied**3 - tied
        ranks_before += tied
    # U counts the pairs of one vote from each group in which b's is higher, a tie counting half.
    u_b = rank_sum_b - size_b * (size_b + 1) / 2
    mean = size_a * size_b / 2
    variance = size_a * size_b / 12 * ((total + 1) - tie_term / (total * (total - 1)))
    if variance <= 0:
        return 1.0
    z = (u_b - mean) / math.sqrt(variance)
    p_value = math.erfc(abs(z) / math.sqrt(2))
    return p_value


__all__ = [
    "SIGNIFICANCE_LEVEL",
    "mann_whitney_p_value",
    "sign_test_p_value",
    "sign_test_with_ties_p_value",
    "two_proportion_p_value",
]
