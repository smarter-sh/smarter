"""Test the regions that the Add New Account page suggests, :mod:`smarter.apps.core.account.api.web.regions`."""

from http import HTTPStatus

import pycountry
from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.api.web.regions import country_regions
from smarter.apps.core.account.api.web.urls import AccountApiWebReverseNames
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.lib import json


class TestRegions(TestAccountMixin):
    """
    Test the list of a country's regions, and that only staff can request it.

    Regions are sorted by name, each with its code. A country without regions, or an unknown country code, has an empty
    list. The admin user is signed in.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.admin_user)
        self.url = reverse(f"{AccountApiWebReverseNames.namespace}:{AccountApiWebReverseNames.regions}")

    def test_regions(self):
        """A country's regions are by name, each with its code."""
        self.assertEqual(self.url, "/api/web/account/regions/")
        response = self.client.get(self.url, {"country": "CA"})
        regions = json.loads(response.content)["regions"]
        self.assertEqual(len(regions), 13)
        self.assertEqual(regions[:2], [{"code": "AB", "name": "Alberta"}, {"code": "BC", "name": "British Columbia"}])

    def test_no_regions(self):
        """A country without regions, and a code that isn't a country's, have none."""
        for country in ("AI", "Canada", ""):
            with self.subTest(country=country):
                response = self.client.get(self.url, {"country": country})
                self.assertEqual(response.status_code, HTTPStatus.OK)
                self.assertEqual(json.loads(response.content), {"regions": []})

    def test_every_country(self):
        """Every country's names are unique, and have no notes."""
        for country in pycountry.countries:
            names = [region.name for region in country_regions(country.alpha_2).regions]
            with self.subTest(country=country.alpha_2):
                self.assertEqual(len(names), len(set(names)))
                for name in names:
                    self.assertTrue(name)
                    self.assertNotRegex(name, r"[\[\]*†]")
        self.assertIn("Catalunya", [region.name for region in country_regions("ES").regions])

    def test_only_staff(self):
        """Any other signed-in user is refused, and a visitor is sent to sign in."""
        self.client.force_login(self.non_admin_user)
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FORBIDDEN)
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, HTTPStatus.FOUND)
