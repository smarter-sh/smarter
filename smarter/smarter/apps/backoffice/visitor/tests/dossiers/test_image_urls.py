"""Test :mod:`smarter.apps.backoffice.visitor.dossiers.image_urls`."""

from smarter.apps.backoffice.visitor.dossiers.image_urls import (
    MAXIMUM_URL_WORDS,
    site_of,
    url_words,
)
from smarter.lib.unittest.base_classes import SmarterTestBase

from .data import IMAGE_URL


class TestImageUrls(SmarterTestBase):
    """Test what an image's url says about it."""

    def test_url_words(self):
        self.assertEqual(url_words(IMAGE_URL), ["alpine", "lake", "sunset"])
        self.assertEqual(url_words("https://example.com/a1b2c3/0042.png"), [])
        long_path = "https://example.com/" + "-".join(f"word{chr(97 + i)}x" for i in range(20)) + ".jpg"
        self.assertEqual(len(url_words(long_path)), MAXIMUM_URL_WORDS)

    def test_site_of(self):
        self.assertEqual(site_of(IMAGE_URL), "example.com")
        self.assertEqual(site_of("https://unsplash.com/x.jpg"), "unsplash.com")
        self.assertIsNone(site_of("https://localhost/x.jpg"))
        self.assertIsNone(site_of("not a url"))
