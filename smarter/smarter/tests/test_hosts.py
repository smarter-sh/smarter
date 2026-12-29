"""Test :mod:`smarter.hosts`: the django-hosts patterns that route a request's host to a urlconf."""

from http import HTTPStatus

from django.test import Client
from django.urls import resolve, reverse
from django_hosts.resolvers import get_host_patterns

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments
from smarter.lib.unittest.base_classes import SmarterTestBase

API_DOMAIN = smarter_settings.root_api_domain
API_URLCONF = "smarter.urls.api"


def matching_host(hostname: str):
    """The first host pattern that matches the hostname, as django-hosts resolves it, or None."""
    for pattern in get_host_patterns():
        if pattern.compiled_regex.match(hostname):
            return pattern
    return None


def urlconf_name(pattern) -> str:
    """The dotted name of a host pattern's urlconf, which smarter.hosts passes as a module."""
    return getattr(pattern.urlconf, "__name__", pattern.urlconf)


class TestHostPatterns(SmarterTestBase):
    """Test that each host is routed to its urlconf, and that the api's urlconf serves what its hosts need."""

    def test_api_hosts(self):
        """The api's domain, as the settings and DNS have it, is routed to smarter.urls.api."""
        hostnames = [
            API_DOMAIN,
            f"{SmarterEnvironments.ALPHA}.{API_DOMAIN}",
            f"{SmarterEnvironments.BETA}.{API_DOMAIN}",
            f"{SmarterEnvironments.NEXT}.{API_DOMAIN}",
            "api.localhost:9357",
            smarter_settings.environment_api_domain,
        ]
        for hostname in hostnames:
            with self.subTest(hostname=hostname):
                pattern = matching_host(hostname)
                self.assertIsNotNone(pattern, hostname)
                self.assertEqual(urlconf_name(pattern), API_URLCONF)

    def test_console_hosts(self):
        """The web console's domain is routed to smarter.urls.console."""
        console_domain = smarter_settings.root_platform_domain
        for hostname in (console_domain, f"{SmarterEnvironments.ALPHA}.{console_domain}", "localhost:9357"):
            with self.subTest(hostname=hostname):
                pattern = matching_host(hostname)
                self.assertIsNotNone(pattern, hostname)
                self.assertEqual(urlconf_name(pattern), "smarter.urls.console")

    def test_api_host_responses(self):
        """The api's host serves the api with and without its prefix, and the health checks."""
        client = Client(headers={"host": "api.localhost:9357"})
        for path in ("/v1/openapi.json", "/api/v1/openapi.json", "/healthz/", "/readiness/"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, HTTPStatus.OK)

    def test_api_urls_are_reversed_without_the_prefix(self):
        """The second mount of the api doesn't change what reverse() returns."""
        name = "api:v1:cli:api_v1_cli_status_api_view"
        path = reverse(name, urlconf=API_URLCONF)
        self.assertEqual(path, "/v1/cli/status/")
        view = resolve(path, urlconf=API_URLCONF).func
        prefixed_view = resolve(f"/api{path}", urlconf=API_URLCONF).func
        self.assertIs(view, prefixed_view)

    def test_deployed_llmclient_hosts(self):
        for prefix in (
            "",
            f"{SmarterEnvironments.ALPHA}.",
            f"{SmarterEnvironments.BETA}.",
            f"{SmarterEnvironments.NEXT}.",
        ):
            hostname = f"stackademy-sql.3141-5926-5359.{prefix}{API_DOMAIN}"
            with self.subTest(hostname=hostname):
                pattern = matching_host(hostname)
                self.assertIsNotNone(pattern, hostname)
                self.assertEqual(urlconf_name(pattern), "smarter.urls.llmclients")
                match = pattern.compiled_regex.match(hostname)
                self.assertEqual(match.group("llmclient_name"), "stackademy-sql")
                self.assertEqual(match.group("account_number"), "3141-5926-5359")

    def test_other_hosts_are_not_llmclients(self):
        for hostname in (
            # a two-part account number, and a dot that isn't one.
            f"stackademy.3141-5926.{API_DOMAIN}",
            f"stackademy.3141-5926-5359.{API_DOMAIN.replace('.', 'x', 1)}",
            "stackademy.3141-5926-5359.example.com",
            # the api domain without the platform subdomain.
            f"stackademy.3141-5926-5359.{smarter_settings.api_subdomain}.{smarter_settings.platform_root_domain}",
        ):
            with self.subTest(hostname=hostname):
                pattern = matching_host(hostname)
                self.assertTrue(pattern is None or urlconf_name(pattern) != "smarter.urls.llmclients", hostname)
