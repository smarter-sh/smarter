"""Test annotation selectors, :mod:`smarter.apps.core.annotation.selectors`."""

from decimal import Decimal

from smarter.apps.core.account.models import Budget
from smarter.apps.core.annotation.contract import AnnotationRequirement
from smarter.apps.core.annotation.selectors import (
    filter_by_annotations,
    parse_annotation_requirement,
    parse_annotation_selector,
)
from smarter.apps.core.annotation.validation import SmarterAnnotationError
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestAnnotationSelectors(SmarterTestBase):
    """
    Test how annotation selectors are parsed, and which resources each operator selects.

    The syntax is that of Kubernetes label selectors: ``key``, ``!key``, ``key=value`` and ``key!=value``. A resource
    must meet every requirement of a selector, and ``key!=value`` also selects resources without the key.

    The class creates three Budgets: :attr:`a` and :attr:`b` have different values of :attr:`key`, only :attr:`b` has
    :attr:`flag`, and :attr:`c` has no annotations. :meth:`select` returns those that a selector matches.
    """

    key: str
    flag: str
    a: Budget
    b: Budget
    c: Budget

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.key = f"acme-{cls.hash_suffix}.com/crm-id"
        cls.flag = f"acme-{cls.hash_suffix}.com/archived"
        # annotations is a constructor argument of annotatable models, not a field, so django-stubs refuses it
        cls.a = Budget.objects.create(  # type: ignore[misc]
            name=f"test_selectors_a_{cls.hash_suffix}", periodic_limit=Decimal("1"), annotations={cls.key: "A, 1"}
        )
        # annotations is a constructor argument of annotatable models, not a field, so django-stubs refuses it
        cls.b = Budget.objects.create(  # type: ignore[misc]
            name=f"test_selectors_b_{cls.hash_suffix}",
            periodic_limit=Decimal("1"),
            annotations={cls.key: "B", cls.flag: ""},
        )
        cls.c = Budget.objects.create(name=f"test_selectors_c_{cls.hash_suffix}", periodic_limit=Decimal("1"))

    @classmethod
    def tearDownClass(cls):
        Budget.objects.filter(pk__in=[cls.a.pk, cls.b.pk, cls.c.pk]).delete()
        super().tearDownClass()

    def select(self, *selector) -> set[int]:
        """Return the primary keys of the class's Budgets that meet every one of these requirements."""
        queryset = Budget.objects.filter(pk__in=[self.a.pk, self.b.pk, self.c.pk])
        return set(filter_by_annotations(queryset, list(selector)).values_list("pk", flat=True))

    def test_parse(self):
        """Test the parsing of each operator, and that a value may contain ``=``, ``!`` and commas."""
        cases = (
            ("acme.com/id", "exists", None),
            (" !acme.com/id ", "not_exists", None),
            ("acme.com/id=A=1, 2", "equals", "A=1, 2"),
            ("acme.com/id==x", "equals", "x"),
            ("acme.com/id!=!x", "not_equals", "!x"),
            ("acme.com/id=", "equals", ""),
        )
        for text, operator, value in cases:
            with self.subTest(text=text):
                requirement = parse_annotation_requirement(text)
                self.assertEqual(
                    (requirement.key, requirement.operator, requirement.value), ("acme.com/id", operator, value)
                )

    def test_str_round_trips(self):
        """Test that the string form of a requirement is the selector that it was parsed from."""
        for text in ("acme.com/id", "!acme.com/id", "acme.com/id=x", "acme.com/id!=x"):
            with self.subTest(text=text):
                self.assertEqual(str(parse_annotation_requirement(text)), text)

    def test_parse_errors(self):
        """Test that an empty requirement or an invalid key is rejected."""
        for text in ("", "  ", "Bad Key=x", "!", "=x"):
            with self.subTest(text=text), self.assertRaises(SmarterAnnotationError):
                parse_annotation_requirement(text)

    def test_parse_selector(self):
        """Test that None is no requirement, a string is one, and that blanks in a list are skipped."""
        requirement = AnnotationRequirement(key="acme.com/id", operator="exists")
        self.assertEqual(parse_annotation_selector(None), [])
        self.assertEqual(parse_annotation_selector("acme.com/id"), [requirement])
        self.assertEqual(parse_annotation_selector(["", requirement]), [requirement])

    def test_filter(self):
        """Test which Budgets each operator selects, and that several requirements must all be met."""
        self.assertEqual(self.select(), {self.a.pk, self.b.pk, self.c.pk})
        self.assertEqual(self.select(self.key), {self.a.pk, self.b.pk})
        self.assertEqual(self.select("!" + self.key), {self.c.pk})
        self.assertEqual(self.select(f"{self.key}=A, 1"), {self.a.pk})
        self.assertEqual(self.select(f"{self.key}!=A, 1"), {self.b.pk, self.c.pk})
        self.assertEqual(self.select(self.key, "!" + self.flag), {self.a.pk})
        self.assertEqual(self.select(f"{self.key}=nope"), set())
