"""Test the tests of statistical significance: :mod:`smarter.lib.significance`."""

from smarter.lib.significance import (
    SIGNIFICANCE_LEVEL,
    mann_whitney_p_value,
    sign_test_p_value,
    sign_test_with_ties_p_value,
    two_proportion_p_value,
)
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSignificance(SmarterTestBase):
    """Test the sign tests, the Mann-Whitney U test and the two-proportion z-test against values worked out by hand."""

    def test_sign_test(self):
        # ten picks out of ten, either way: 2 * (1 / 1024).
        self.assertAlmostEqual(sign_test_p_value(10, 0), 2 / 1024)
        self.assertAlmostEqual(sign_test_p_value(0, 10), 2 / 1024)
        # an even split is what chance gives.
        self.assertEqual(sign_test_p_value(5, 5), 1.0)
        self.assertEqual(sign_test_p_value(0, 0), 1.0)
        # 30 to 5 is significant, 20 to 15 isn't.
        self.assertLess(sign_test_p_value(30, 5), SIGNIFICANCE_LEVEL)
        self.assertGreater(sign_test_p_value(20, 15), SIGNIFICANCE_LEVEL)

    def test_sign_test_with_ties(self):
        # without ties, it is the exact sign test.
        self.assertEqual(sign_test_with_ties_p_value(10, 0, 0), sign_test_p_value(10, 0))
        # 22 to 8 with 30 ties: z = 14 / sqrt(60), about 1.807, so p is about 0.0707.
        self.assertAlmostEqual(sign_test_with_ties_p_value(22, 8, 30), 0.0707, places=4)
        self.assertAlmostEqual(sign_test_with_ties_p_value(8, 22, 30), 0.0707, places=4)
        # ties alone are an even split.
        self.assertEqual(sign_test_with_ties_p_value(0, 0, 20), 1.0)

    def test_mann_whitney(self):
        # the same votes in both groups: no difference at all.
        self.assertEqual(mann_whitney_p_value((10, 10, 10), (10, 10, 10)), 1.0)
        # (7, 3, 5) against (2, 4, 9): U = 156.5 of 225 pairs, and the tie-corrected z is about 1.834, so p is about
        # 0.0666. A count of every pair of votes, one from each group, gives the same U.
        self.assertAlmostEqual(mann_whitney_p_value((7, 3, 5), (2, 4, 9)), 0.0666, places=4)
        self.assertEqual(mann_whitney_p_value((7, 3, 5), (2, 4, 9)), mann_whitney_p_value((2, 4, 9), (7, 3, 5)))
        self.assertLess(mann_whitney_p_value((60, 20, 20), (20, 20, 60)), SIGNIFICANCE_LEVEL)
        # an empty group, and groups whose every vote is the same.
        self.assertEqual(mann_whitney_p_value((0, 0, 0), (1, 2, 3)), 1.0)
        self.assertEqual(mann_whitney_p_value((0, 5, 0), (0, 7, 0)), 1.0)
        with self.assertRaises(ValueError):
            mann_whitney_p_value((1, 2), (1, 2, 3))

    def test_two_proportions(self):
        # 50 of 100 against 70 of 100: z is about 2.887, so p is about 0.0039.
        self.assertAlmostEqual(two_proportion_p_value(50, 100, 70, 100), 0.0039, places=4)
        self.assertAlmostEqual(two_proportion_p_value(70, 100, 50, 100), 0.0039, places=4)
        self.assertGreater(two_proportion_p_value(50, 100, 55, 100), SIGNIFICANCE_LEVEL)
        self.assertEqual(two_proportion_p_value(0, 0, 5, 10), 1.0)
        # every vote of both groups is a like: there is nothing to compare.
        self.assertEqual(two_proportion_p_value(10, 10, 20, 20), 1.0)
