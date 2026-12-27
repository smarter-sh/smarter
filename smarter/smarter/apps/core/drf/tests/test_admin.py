"""Test the Django admin page of API keys, :mod:`smarter.apps.core.drf.admin`."""

from http import HTTPStatus

from django.test import Client
from django.urls import reverse

from smarter.apps.core.account.admin.site import smarter_restricted_admin_site
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken


class TestSmarterAuthTokenAdmin(TestAccountMixin):
    """
    Test that the admin page of API keys is usable without showing what is stored of a key's token.

    A key is stored with a digest of its token and the token's first characters. Staff need neither to manage a key, so
    the pages must not contain a column or a form field for them. The tests open the real pages as a superuser. A
    key's digest remains in the pages' links, because it is the primary key of the table.
    """

    def setUp(self):
        super().setUp()
        self.auth_token, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user_profile=self.user_profile, name=f"test_admin_{self.hash_suffix}", user=self.admin_user
        )
        self.addCleanup(SmarterAuthToken.objects.filter(pk=self.auth_token.pk).delete)
        self.client = Client()
        self.client.force_login(self.admin_user)

    def url(self, page: str, *args) -> str:
        """
        Return the url of one of the model's admin pages.

        :param page: The page, e.g. ``changelist`` or ``change``.
        :param args: The url's arguments, e.g. the key's primary key.
        :returns: The url.
        """
        site = smarter_restricted_admin_site.name
        options = SmarterAuthToken._meta
        return reverse(f"{site}:{options.app_label}_{options.model_name}_{page}", args=args)

    def test_the_list_shows_the_key_and_not_its_token(self):
        response = self.client.get(self.url("changelist"), {"q": self.auth_token.name})
        self.assertEqual(response.status_code, HTTPStatus.OK)
        page = response.content.decode()
        self.assertIn(str(self.auth_token.key_id), page)
        columns = response.context["cl"].list_display
        for field in ("digest", "token_key", "authtoken_ptr"):
            self.assertNotIn(field, columns)
        self.assertNotIn(self.auth_token.token_key, page)

    def test_the_form_changes_the_key_and_not_its_token(self):
        """The form has no field of the token, and saving it keeps the key working."""
        url = self.url("change", self.auth_token.pk)
        response = self.client.get(url)
        self.assertEqual(response.status_code, HTTPStatus.OK)
        form = response.context["adminform"].form
        self.assertNotIn("digest", form.fields)
        self.assertNotIn("token_key", form.fields)

        data = {}
        for name in form.fields:
            value = form[name].value()
            if value is not None and value is not False:
                data[name] = value
        data["description"] = "changed in the admin"
        data["tags"] = ""
        data["allowed_networks"] = "[]"
        # Django's date and time widgets are two inputs.
        data.pop("expiry", None)
        data.pop("last_used_at", None)
        for formset in response.context["inline_admin_formsets"]:
            prefix = formset.formset.prefix
            data[f"{prefix}-TOTAL_FORMS"] = "0"
            data[f"{prefix}-INITIAL_FORMS"] = "0"
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, HTTPStatus.FOUND, getattr(response, "context", None))
        saved = SmarterAuthToken.objects.get(name=self.auth_token.name, user=self.admin_user)
        self.assertEqual(saved.description, "changed in the admin")
        self.assertEqual(saved.digest, self.auth_token.digest)
        self.assertEqual(saved.token_key, self.auth_token.token_key)

    def test_a_key_cannot_be_added(self):
        """A key that the page saved would have no token."""
        response = self.client.get(self.url("add"))
        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
