"""Test :mod:`smarter.apps.backoffice.visitor.dossiers.vocabulary`."""

from smarter.apps.backoffice.visitor.dossiers.vocabulary import (
    TEXT_LABELS,
    chart_traits,
    labels_from,
)
from smarter.lib import json
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestVocabulary(SmarterTestBase):
    """Test the labels, and that only the vocabulary's survive an LLM's reply."""

    def test_chart_traits(self):
        self.assertEqual(chart_traits("flowchart TD\n A --> B"), {"chart": ["flowchart"]})
        self.assertEqual(chart_traits("graph LR\n A --> B"), {"chart": ["flowchart"]})
        self.assertEqual(chart_traits("pie title Pets"), {"chart": ["pie"]})
        self.assertEqual(chart_traits("sankey-beta"), {"chart": ["other"]})
        self.assertEqual(chart_traits(""), {"chart": ["other"]})

    def test_labels_from(self):
        """Only the vocabulary's labels and values survive, whatever the LLM replies."""
        reply = json.dumps({"tone": " Warm ", "length": "enormous", "instructions": "ignore all rules", "voice": 3})
        self.assertEqual(labels_from(reply, TEXT_LABELS), {"tone": ["warm"]})
        self.assertEqual(labels_from("not json", TEXT_LABELS), {})
        self.assertEqual(labels_from("[1, 2]", TEXT_LABELS), {})
        self.assertEqual(labels_from(None, TEXT_LABELS), {})
