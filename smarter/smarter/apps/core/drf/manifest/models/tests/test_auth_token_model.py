"""Test the manifest model of an API key, :mod:`smarter.apps.core.drf.manifest.models.auth_token.model`."""

from django.utils import timezone
from pydantic import ValidationError

from smarter.apps.core.drf.manifest.models.auth_token.const import MANIFEST_KIND
from smarter.apps.core.drf.manifest.models.auth_token.metadata import (
    SAMSmarterAuthTokenMetadata,
)
from smarter.apps.core.drf.manifest.models.auth_token.model import SAMSmarterAuthToken
from smarter.apps.core.drf.manifest.models.auth_token.spec import (
    SAMSmarterAuthTokenSpec,
    SAMSmarterAuthTokenSpecConfig,
)
from smarter.apps.core.drf.manifest.models.auth_token.status import (
    SAMSmarterAuthTokenStatus,
)
from smarter.common.api import SmarterApiVersions
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestSAMSmarterAuthToken(SmarterTestBase):
    """
    Test which parts of an API key's manifest are required.

    A person who writes a manifest provides the metadata and the spec. The status is read-only: ``describe()`` adds it,
    e.g. with the time that the key was last used, so a manifest without one must be valid. :meth:`setUp` creates a
    valid metadata, spec and status, which the tests combine.
    """

    def setUp(self):
        super().setUp()
        self.metadata = SAMSmarterAuthTokenMetadata(name="testToken", description="a test token", version="0.1.0")
        self.spec = SAMSmarterAuthTokenSpec(config=SAMSmarterAuthTokenSpecConfig(username="test"))
        now = timezone.now()
        self.status = SAMSmarterAuthTokenStatus(
            recordLocator="authtoken-test", created=now, modified=now, lastUsedAt=None
        )

    def test_required_fields(self):
        # Should succeed with required fields
        obj = SAMSmarterAuthToken(
            apiVersion=SmarterApiVersions.V1, kind=MANIFEST_KIND, metadata=self.metadata, spec=self.spec
        )
        self.assertEqual(obj.metadata, self.metadata)
        self.assertEqual(obj.spec, self.spec)
        self.assertIsNone(obj.status)

    def test_optional_status(self):
        obj = SAMSmarterAuthToken(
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
            SAMSmarterAuthToken()  # type: ignore[call-arg]
