"""Test :mod:`smarter.common.helpers.text_helpers`."""

from smarter.common.helpers.text_helpers import escape
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestEscape(SmarterTestBase):
    """Test escape()."""

    def test_escape(self):
        self.assertEqual(escape("a & b <!channel> c > d"), "a &amp; b &lt;!channel&gt; c &gt; d")

    def test_quotes_are_kept(self):
        self.assertEqual(escape("say \"hi\" & 'bye'"), "say \"hi\" &amp; 'bye'")
