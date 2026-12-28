"""
Tests of statistical significance for the reports of A/B tests, implemented with the standard library.

Each function returns a p-value: the probability of a difference at least as large as the observed one, if there is no
real difference. A result below :data:`SIGNIFICANCE_LEVEL` is considered significant.

- :func:`sign_test_p_value` evaluates paired choices between two alternatives, as in a side-by-side test.
- :func:`sign_test_with_ties_p_value` also takes choices without a preference into account.
- :func:`mann_whitney_p_value` compares the votes (dislike, no opinion or like) of two independent groups, as in a split
  test.
- :func:`two_proportion_p_value` compares the rates of two independent groups.
"""

import math

SIGNIFICANCE_LEVEL = 0.05
"""The p-value below which a difference is considered significant."""


def sign_test_p_value(wins: int, losses: int) -> float:
    """
    Return the two-sided p-value of an exact sign test.

    The null hypothesis is that each choice is equally likely to favor either alternative. Choices without a preference
    must be excluded by the caller.

    :param wins: The number of choices in favor of the first alternative.
    :param losses: The number of choices in favor of the second alternative.
    :returns: The p-value, or 1 if there are no choices.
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
    Return the two-sided p-value of a two-proportion z-test.

    The null hypothesis is that both groups have the same success rate.

    :param successes_a: The number of successes in the first group, e.g. likes.
    :param total_a: The size of the first group.
    :param successes_b: The number of successes in the second group.
    :param total_b: The size of the second group.
    :returns: The p-value, or 1 if a group is empty or all outcomes of both groups are the same.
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

    Ties reduce the significance of a difference. Without ties, the result is that of :func:`sign_test_p_value`.
    Otherwise, it is calculated with the normal approximation, whose test statistic is ``(wins - losses) / sqrt(n)``,
    where ``n`` is the total number of choices, including ties.

    :param wins: The number of choices in favor of the first alternative.
    :param losses: The number of choices in favor of the second alternative.
    :param ties: The number of choices without a preference.
    :returns: The p-value, or 1 if there are no choices.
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
    Return the two-sided p-value of a Mann-Whitney U test of two groups of ordinal votes.

    The null hypothesis is that a vote of one group is equally likely to be higher or lower than a vote of the other.
    The test depends only on the order of the values: dislike, no opinion, like. The p-value is calculated with the
    normal approximation, with a correction for ties, which is accurate for groups of the size that a report requires
    for a verdict.

    :param counts_a: The number of votes for each value in the first group, in ascending order of the values, e.g.
        ``(dislikes, neutrals, likes)``.
    :param counts_b: The number of votes for each value in the second group, in the same order.
    :returns: The p-value, or 1 if a group is empty or all votes of both groups are the same.
    :raises ValueError: If the groups have different numbers of values.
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
