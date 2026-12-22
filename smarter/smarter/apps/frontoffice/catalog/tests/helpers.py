"""Helpers of the Catalog app's tests: its test manifest, as a spec and as an unsaved Catalog."""

import os

from smarter.apps.frontoffice.catalog.cart.lookups import row_fields_of
from smarter.apps.frontoffice.catalog.manifest.models.catalog.model import SAMCatalog
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import SAMCatalogSpec
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.common.utils import get_readonly_yaml_file

MANIFEST = os.path.join(os.path.dirname(__file__), "..", "manifest", "brokers", "tests", "data", "catalog.yaml")
"""The broker tests' manifest, a pizza shop's menu: a margherita with a size and toppings, and a cola."""


def manifest_spec() -> SAMCatalogSpec:
    """
    Return the test manifest's spec.

    :returns: The spec, as the manifest's model validates it.
    """
    data = get_readonly_yaml_file(MANIFEST)
    spec = SAMCatalog(**data).spec
    return spec


def catalog_of(name: str) -> Catalog:
    """
    Return an unsaved Catalog with the test manifest's spec, stored as the broker stores it.

    :param name: The Catalog's name.
    :returns: The Catalog, without an owner.
    """
    spec = manifest_spec()
    fields = row_fields_of(spec)
    catalog = Catalog(name=name, **fields)
    return catalog
