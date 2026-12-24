"""Test :mod:`smarter.apps.backoffice.visitor.dossiers.content`."""

from smarter.apps.backoffice.visitor.dossiers.content import content_key, contents_of
from smarter.lib.unittest.base_classes import SmarterTestBase

from .data import ANSWER, IMAGE_URL


class TestContent(SmarterTestBase):
    """Test reading an answer's content."""

    def test_contents_of(self):
        contents = contents_of(ANSWER)
        self.assertEqual(contents.images, [IMAGE_URL])
        self.assertEqual(contents.charts, ["flowchart TD\n  A --> B"])
        self.assertEqual(contents.text, "Here is a calm lake.\n\n\n\n\nAnd again:")
        self.assertEqual(contents_of("Just words.").images, [])

    def test_content_key(self):
        self.assertEqual(len(content_key("text", "hello")), 64)
        self.assertEqual(content_key("text", "hello"), content_key("text", "hello"))
        self.assertNotEqual(content_key("text", "hello"), content_key("image", "hello"))
