"""Test Manifest pages."""

from http import HTTPStatus

from smarter.apps.core.journal.enum import SmarterJournalApiResponseKeys
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib import logging

from .base_class import ApiV1CliTestBase

logger = logging.getSmarterLogger(__name__)


class TestDocsManifests(ApiV1CliTestBase):
    """Test Manifest pages."""

    base_path = "/api/v1/cli/json-schema/"

    def test_json_schemas(self) -> None:
        """Test example-manifest command."""
        i = 0
        for kind in SAMKinds.singular_slugs():
            i += 1
            url = f"{self.base_path}{kind}/"
            logger.info("%s.) Testing path: %s", i, url)
            response_body, status = self.get_response(path=url)
            self.assertEqual(status, HTTPStatus.OK.value)

            # Verify high-level structure
            self.assertIsInstance(response_body, dict)

            self.assertIn(SmarterJournalApiResponseKeys.DATA, response_body)
            self.assertIsInstance(response_body[SmarterJournalApiResponseKeys.DATA], dict)

            self.assertIn(SmarterJournalApiResponseKeys.MESSAGE, response_body)
            self.assertIsInstance(response_body[SmarterJournalApiResponseKeys.MESSAGE], str)

            self.assertIn(SmarterJournalApiResponseKeys.API, response_body)
            self.assertIsInstance(response_body[SmarterJournalApiResponseKeys.API], str)

            self.assertIsInstance(
                response_body[SmarterJournalApiResponseKeys.METADATA][SmarterJournalApiResponseKeys.THING], str
            )

            self.assertIn(SmarterJournalApiResponseKeys.METADATA, response_body)
            self.assertIsInstance(response_body[SmarterJournalApiResponseKeys.METADATA], dict)
