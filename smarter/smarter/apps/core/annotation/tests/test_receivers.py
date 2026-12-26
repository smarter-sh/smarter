"""Test the signal receivers of Smarter annotations, :mod:`smarter.apps.core.annotation.receivers`."""

from decimal import Decimal

from smarter.apps.core.account.models import Budget
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.annotation.models import Annotation, annotation_content_type


class TestInvalidateCachedAnnotations(TestAccountMixin):
    """
    Test that saving or deleting an annotation row directly invalidates the resource's cached annotations.

    The Django admin changes rows without calling ``Annotation.objects.sync()``, so a signal receiver must invalidate
    the cache. :meth:`setUp` creates a Budget with one annotation and reads it once, so that it is cached. Each test
    then changes a row and checks what the Budget returns.
    """

    def setUp(self):
        super().setUp()
        # annotations is a constructor argument of annotatable models, not a field, so django-stubs refuses it
        self.budget = Budget.objects.create(  # type: ignore[misc]
            name=f"test_annotation_receivers_{self.hash_suffix}",
            periodic_limit=Decimal("1"),
            annotations={"acme.com/a": "1"},
        )
        self.addCleanup(lambda: Budget.objects.filter(pk=self.budget.pk).delete())
        # read once, so that the annotations are cached.
        self.assertEqual(self.budget.annotations, {"acme.com/a": "1"})

    def test_saved_row(self):
        """Test that the next read returns a value that was changed on the row."""
        row = Annotation.objects.for_object(self.budget).get(key="acme.com/a")
        row.value = "2"
        row.save()
        self.assertEqual(self.budget.annotations, {"acme.com/a": "2"})

    def test_created_row(self):
        """Test that the next read includes a row that was created directly."""
        Annotation.objects.create(
            content_type=annotation_content_type(self.budget),
            object_id=str(self.budget.pk),
            key="acme.com/b",
            value="x",
        )
        self.assertEqual(self.budget.annotations, {"acme.com/a": "1", "acme.com/b": "x"})

    def test_deleted_row(self):
        """Test that the next read leaves out a row that was deleted directly."""
        Annotation.objects.for_object(self.budget).get(key="acme.com/a").delete()
        self.assertEqual(self.budget.annotations, {})
