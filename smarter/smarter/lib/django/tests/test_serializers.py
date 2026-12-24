"""Test :mod:`smarter.lib.django.serializers`."""

from django.contrib.auth.models import Permission, User
from django.contrib.contenttypes.models import ContentType
from django.db import connection
from django.test.utils import CaptureQueriesContext

from smarter.lib.django.serializers import related_rows
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestRelatedRows(SmarterTestBase):
    """
    Test related_rows(), which reads a relation from the prefetch cache when a list api prefetched it.

    The relation is Django's own: the permissions of the User model's content type, ``permission_set``, each of
    which has a ``content_type`` to join. Django creates these rows, so the tests create none.
    """

    user_content_type: ContentType

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_content_type = ContentType.objects.get_for_model(User)

    def test_prefetched(self):
        """The prefetched rows are returned without a query."""
        content_type = ContentType.objects.prefetch_related("permission_set").get(pk=self.user_content_type.pk)
        with CaptureQueriesContext(connection) as queries:
            rows = related_rows(content_type, "permission_set", Permission, "content_type")
        self.assertEqual(len(queries.captured_queries), 0)
        codenames = [row.codename for row in rows]
        self.assertIn("add_user", codenames)

    def test_queried(self):
        """Without a prefetch, the relation is queried once, joined to its select_related relations."""
        content_type = ContentType.objects.get(pk=self.user_content_type.pk)
        with CaptureQueriesContext(connection) as queries:
            rows = related_rows(content_type, "permission_set", Permission, "content_type")
            models = [row.content_type.model for row in rows]
        self.assertEqual(len(queries.captured_queries), 1)
        self.assertIn("user", models)

    def test_queried_without_select_related(self):
        """A relation may be queried without joining anything."""
        content_type = ContentType.objects.get(pk=self.user_content_type.pk)
        rows = related_rows(content_type, "permission_set", Permission)
        codenames = [row.codename for row in rows]
        self.assertIn("change_user", codenames)
