"""Test the manifest model of an API key, :mod:`smarter.apps.core.drf.manifest.models.auth_token.model`."""

from django.utils import timezone
from pydantic import ValidationError

from smarter.apps.core.drf.manifest.models.auth_token.const import MANIFEST_KIND
from smarter.apps.core.drf.manifest.models.auth_token.metadata import (
    SAMAuthTokenMetadata,
)
from smarter.apps.core.drf.manifest.models.auth_token.model import SAMAuthToken
from smarter.apps.core.drf.manifest.models.auth_token.spec import (
    SAMAuthTokenSpec,
    SAMAuthTokenSpecConfig,
)
from smarter.apps.core.drf.manifest.models.auth_token.status import (
    SAMAuthTokenStatus,
)
from smarter.common.api import SmarterApiVersions
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSAMAuthToken(SmarterTestBase):
    """
    Test which parts of an API key's manifest are required.

    A person who writes a manifest provides the metadata and the spec. The status is read-only: ``describe()`` adds it,
    e.g. with the time that the key was last used, so a manifest without one must be valid. :meth:`setUp` creates a
    valid metadata, spec and status, which the tests combine.
    """

    def setUp(self):
        super().setUp()
        self.metadata = SAMAuthTokenMetadata(name="testToken", description="a test token", version="0.1.0")
        self.spec = SAMAuthTokenSpec(config=SAMAuthTokenSpecConfig(username="test"))
        now = timezone.now()
        self.status = SAMAuthTokenStatus(recordLocator="authtoken-test", created=now, modified=now, lastUsedAt=None)

    def test_required_fields(self):
        # Should succeed with required fields
        obj = SAMAuthToken(apiVersion=SmarterApiVersions.V1, kind=MANIFEST_KIND, metadata=self.metadata, spec=self.spec)
        self.assertEqual(obj.metadata, self.metadata)
        self.assertEqual(obj.spec, self.spec)
        self.assertIsNone(obj.status)

    def test_optional_status(self):
        obj = SAMAuthToken(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=self.metadata,
            spec=self.spec,
            status=self.status,
        )
        self.assertEqual(obj.status, self.status)

    def test_missing_required_fields(self):
        with self.assertRaises(ValidationError):
            # deliberately without its required fields, to test that the model refuses them
            SAMAuthToken()  # type: ignore[call-arg]
