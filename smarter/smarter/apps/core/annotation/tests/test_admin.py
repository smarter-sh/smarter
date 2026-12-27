"""Test the Django admin of Smarter annotations, :mod:`smarter.apps.core.annotation.admin`."""

from django.test import RequestFactory

from smarter.apps.core.account.admin.site import smarter_restricted_admin_site
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.annotation.admin import AnnotationAdmin
from smarter.apps.core.annotation.models import Annotation


class TestAnnotationAdmin(TestAccountMixin):
    """
    Test that a superuser can't move an existing annotation to another resource in the Django admin.

    An annotation identifies its resource by ``content_type`` and ``object_id``. The admin accepts both on a new row and
    makes them read-only on a saved one, because a move would leave the first resource's cached annotations unchanged.
    The test reads the fields from the model admin that is registered, and sends no request.
    """

    def test_resource_is_readonly_once_saved(self):
        """Test that ``content_type`` and ``object_id`` are editable on a new row, and read-only on a saved one."""
        model_admin = smarter_restricted_admin_site._registry[Annotation]  # pylint: disable=W0212
        self.assertIsInstance(model_admin, AnnotationAdmin)
        request = RequestFactory().get("/")
        request.user = self.admin_user
        new = model_admin.get_readonly_fields(request)
        self.assertNotIn("content_type", new)
        self.assertNotIn("object_id", new)
        saved = model_admin.get_readonly_fields(request, Annotation(pk=1))
        self.assertIn("content_type", saved)
        self.assertIn("object_id", saved)
        self.assertIn("prefix", saved)
