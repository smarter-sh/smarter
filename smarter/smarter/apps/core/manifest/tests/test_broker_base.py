# pylint: disable=wrong-import-position
"""The base class of the SAM broker tests, which provides a manifest, an authenticated request and a broker."""

import os
from http import HTTPStatus
from typing import Optional, Type

import yaml
from django.http import HttpRequest

from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.broker import AbstractBroker
from smarter.common.utils import mask_string
from smarter.lib import json, logging
from smarter.lib.manifest.broker.result import SAMBrokerCommandResult
from smarter.lib.manifest.enum import (
    SAMKeys,
    SAMMetadataKeys,
    SCLIResponseGet,
)
from smarter.lib.manifest.parsing import read_manifest_file
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class TestSAMBrokerBaseClass(TestAccountMixin):
    """
    Provide what a test of a SAM broker needs: a manifest, a request that carries it, and the broker.

    Each kind's broker test inherits from this class. It adds the following to the account and users of
    :class:`~smarter.apps.core.account.tests.mixins.TestAccountMixin`:

    - ``token_record`` and ``token_key``: an API key of the account's admin, created once per class, which
      authenticates :attr:`request`;
    - :attr:`manifest_data`: the test's manifest, as a dict;
    - :attr:`request`: a request with the API key in its ``Authorization`` header and the manifest in its body;
    - :attr:`broker`: a broker that is initialized from the request and the manifest;
    - the ``validate_*`` methods, which check the structure of a broker's responses.

    The properties are created on first use. :meth:`setUp` and :meth:`tearDown` reset them, so each test has its own.

    **Setting up a subclass**

    A subclass overrides :meth:`setUp`, calls ``super().setUp()``, then sets the broker's class, the directory of the
    test module, and the manifest, which is a file in that directory's ``data`` folder:

    .. code-block:: python

        def setUp(self):
            super().setUp()
            self._broker_class = SAMSecretBroker
            self._here = os.path.abspath(os.path.dirname(__file__))
            self._manifest_filespec = self.get_data_full_filepath("secret.yaml")

    A subclass may also override :attr:`broker` and :attr:`SAMBrokerClass`, to narrow their types, and :attr:`kwargs`,
    to pass the name of its own resource to the broker's commands.
    """

    _here: str
    _request: HttpRequest
    _manifest_data: SmarterDictType
    _broker: AbstractBroker
    _broker_class: Type[AbstractBroker]
    _manifest_filespec: str
    token_record: SmarterAuthToken
    token_key: str

    @classmethod
    def setUpClass(cls):
        """Create the account and users, then the API key that authenticates the tests' requests."""
        super().setUpClass()
        cls.token_record, cls.token_key = SmarterAuthToken.objects.create(
            user_profile=cls.user_profile,
            name="testAPIKey",
            user=cls.admin_user,
            description="Test API Key",
            is_active=True,
        )  # type: ignore
        logger.debug(
            "Created test API token for user %s - %s",
            cls.admin_user.username,
            mask_string(cls.token_key),
        )

        title = " start "
        msg = "*" * ((cls.line_width - len(title)) // 2) + title + "*" * ((cls.line_width - len(title)) // 2)
        logger.debug(msg)

    @classmethod
    def tearDownClass(cls):
        """Delete the API key, ignoring any error, then the account and users."""
        title = " end "
        msg = "*" * ((cls.line_width - len(title)) // 2) + title + "*" * ((cls.line_width - len(title)) // 2)
        logger.debug(msg)
        try:
            cls.token_record.delete()
        # pylint: disable=broad-except
        except Exception:
            pass
        super().tearDownClass()

    def setUp(self):
        """Reset the broker, request and manifest, which the subclass then configures."""
        super().setUp()
        self._here = None  # type: ignore
        self._broker = None  # type: ignore
        self._request = None  # type: ignore
        self._manifest_data = None  # type: ignore
        self._manifest_filespec = None  # type: ignore
        title = f" {self._testMethodName}() "
        msg = "-" * ((self.line_width - len(title)) // 2) + title + "-" * ((self.line_width - len(title)) // 2)
        logger.debug(msg)

    def tearDown(self):
        title = f" {self._testMethodName}() "
        msg = "-" * ((self.line_width - len(title)) // 2) + title + "-" * ((self.line_width - len(title)) // 2)
        logger.debug(msg)
        self._here = None  # type: ignore
        self._broker = None  # type: ignore
        self._request = None  # type: ignore
        self._manifest_data = None  # type: ignore
        self._manifest_filespec = None  # type: ignore
        super().tearDown()

    @property
    def kwargs(self) -> SmarterDictType:
        """
        Return the keyword arguments to call the broker's commands with.

        :returns: The ``name`` argument, which is the admin user's username unless a subclass overrides it.
        :raises RuntimeError: If the test is not ready.
        """
        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before ready state")
        return {
            SAMMetadataKeys.NAME.value: self.admin_user.username,
        }

    @property
    def here(self) -> str:
        """
        Return the directory of the subclass's test module.

        :raises NotImplementedError: If the subclass did not set ``_here``.
        """
        if not self._here:
            raise NotImplementedError("Subclasses must set _here")
        return self._here

    @property
    def manifest_filespec(self) -> str:
        """
        Return the path of the test's manifest file.

        :raises NotImplementedError: If the subclass did not set ``_manifest_filespec``.
        """
        if not self._manifest_filespec:
            raise NotImplementedError("Subclasses must set _manifest_filespec")
        return self._manifest_filespec

    @property
    def SAMBrokerClass(self) -> Type[AbstractBroker]:
        """
        Return the class of the broker under test.

        :raises NotImplementedError: If the subclass did not set ``_broker_class`` to a class.
        """
        if not self._broker_class:
            raise NotImplementedError("Subclasses must set _broker_class")
        return self._broker_class

    @property
    def manifest_data(self) -> SmarterDictType:
        """Return the test's manifest as a dict, which is read from :attr:`manifest_filespec` on first use."""
        if self._manifest_data:
            return self._manifest_data

        self._manifest_data = read_manifest_file(self.manifest_filespec)
        json.loads(json.dumps(self._manifest_data))  # should not raise an exception
        logger.debug(
            "Loaded SAM manifest for testing from %s",
            self.manifest_filespec,
        )
        return self._manifest_data

    @property
    def request(self) -> HttpRequest:
        """
        Return a request with the API key in its ``Authorization`` header and the manifest, as YAML, in its body.

        The request has no ``user``: the broker authenticates it with the API key.
        """
        if self._request:
            return self._request

        self._request = HttpRequest()
        self._request.headers = {"Authorization": f"Token {self.token_key}"}  # type: ignore
        logger.debug("Set Authorization header: %s", self._request.headers)
        # self._request.user = self.admin_user

        # # Ensure user.is_authenticated is True (for mock users)
        # if not getattr(self._request.user, "is_authenticated", True):
        #     logger.warning(
        #         "%s.request() Request user is not authenticated; setting is_authenticated to True",
        #         self.formatted_class_name,
        #     )
        #     self._request.user.is_authenticated = lambda: True
        # self.assertTrue(self._request.user.is_authenticated)

        # add a SAM manifest to the body
        yaml_data = yaml.safe_dump(self.manifest_data)
        body: Optional[bytes] = None
        if isinstance(yaml_data, str):
            body = yaml_data.encode("utf-8")
        # pylint: disable=protected-access
        self._request._body = body  # type: ignore

        self.assertIsInstance(self._request, HttpRequest)
        logger.debug(
            "Created HttpRequest for testing with SAM manifest in body from %s",
            self.manifest_filespec,
        )
        return self._request

    @property
    def broker(self) -> AbstractBroker:
        """Return the broker under test, initialized on first use from :attr:`request` and :attr:`manifest_data`."""
        if not self._broker:
            self._broker = self.SAMBrokerClass(
                request=self.request,
                manifest=self.manifest_data,
            )
        return self._broker

    @property
    def ready(self) -> bool:
        """
        Return True if the account, manifest, request and broker are all available.

        :returns: False if :class:`~smarter.apps.core.account.tests.mixins.TestAccountMixin` is not ready.
        :raises RuntimeError: If one of the others is missing, or the request's user is not authenticated.
        """
        if not super().ready:
            return False
        if self._here is None:
            raise RuntimeError("Here not initialized in ready() check.")
        if self._manifest_filespec is None:
            raise RuntimeError("Manifest filespec not initialized in ready() check.")
        if self.manifest_data is None:
            raise RuntimeError("Manifest data not initialized in ready() check.")
        if self.request is None:
            raise RuntimeError("Request not initialized in ready() check.")
        if hasattr(self.request, "user") and self.request.user is None:
            raise RuntimeError("Request user not initialized in ready() check.")
        if (
            hasattr(self.request, "user")
            and hasattr(self.request.user, "is_authenticated")
            and not self.request.user.is_authenticated
        ):
            raise RuntimeError("Request user is not authenticated in ready() check.")
        if self.broker is None:
            raise RuntimeError("Broker not initialized in ready() check.")
        return True

    def get_data_full_filepath(self, filename: str) -> str:
        """
        Return the path of a file in the ``data`` folder of the subclass's test module.

        :param filename: The file's name, e.g. ``secret.yaml``.
        :returns: The file's full path.
        """
        return os.path.join(self.here, "data", filename)

    def validate_smarter_journaled_json_response_ok(
        self,
        response: SmarterJournaledJsonResponse,
    ) -> bool:
        """
        Assert that a broker's response is a journaled JSON response with status 200, whose content is a JSON object.

        The content is the envelope of every broker response:

        .. code-block:: json

            {
                "data": {},
                "message": "User example_user applied successfully",
                "api": "smarter.sh/v1",
                "thing": "User",
                "metadata": {"command": "apply"}
            }

        Only the type, status and JSON are asserted here. :meth:`validate_example_manifest`, :meth:`validate_get` and
        :meth:`validate_apply` check the ``data`` of their commands.

        :param response: The response to validate.
        :returns: True. A failed check raises ``AssertionError``.
        """

        # Validate that the response is a SmarterJournaledJsonResponse
        self.assertIsInstance(
            response,
            SmarterJournaledJsonResponse,
            msg=f"Response is not a SmarterJournaledJsonResponse. Got: {type(response)}",
        )

        # Validate that the response has HTTP 200 OK status
        self.assertEqual(response.status_code, HTTPStatus.OK)

        try:
            json_obj = json.loads(response.content.decode("utf-8"))
        except json.JSONDecodeError as e:
            self.fail(f"Response content is not valid JSON. Error: {e}. Response content: {response.content!r}")

        self.assertIsInstance(json_obj, dict, msg="Response to_json() is not a dict")

        # Validate that the response content can be
        # properly decoded to a dict
        response_json: SmarterDictType = json.loads(response.content.decode("utf-8"))
        self.assertIsInstance(response_json, dict)

        return True

    def validate_example_manifest(
        self,
        response: SmarterJournaledJsonResponse,
    ) -> bool:
        """
        Assert that the response's ``data`` is a manifest, with an apiVersion, kind, metadata and spec.

        :param response: The response of the broker's ``example_manifest()``.
        :returns: True. A failed check raises ``AssertionError``.
        """

        # Validate that the response is a properly
        # structured SAM manifest dict
        response_json: SmarterDictType = json.loads(response.content.decode("utf-8"))
        self.assertIsInstance(response_json, dict)
        data = response_json.get(SCLIResponseGet.DATA.value)
        self.assertIsInstance(data, dict, msg=f"Response data is not a dict. response_json: {response_json}")

        # Validate that the response is a properly
        # structured SAM manifest dict
        self.assertIsNotNone(
            data.get(SAMKeys.APIVERSION.value),  # type: ignore
            msg=f"apiVersion missing in manifest dict. response_json: {response_json}",
        )
        self.assertIsNotNone(
            data.get(SAMKeys.KIND.value), msg=f"kind missing in manifest dict. response_json: {response_json}"  # type: ignore
        )
        self.assertIsNotNone(
            data.get(SAMKeys.METADATA.value), msg=f"metadata missing in manifest dict. response_json: {response_json}"  # type: ignore
        )
        self.assertIsNotNone(
            data.get(SAMKeys.SPEC.value), msg=f"spec missing in manifest dict. response_json: {response_json}"  # type: ignore
        )

        return True

    def validate_get(self, response: SmarterJournaledJsonResponse) -> bool:
        """
        Assert that the response's ``data`` holds a list of resources, with its ``titles`` and ``items``.

        :param response: The response of the broker's ``get()``.
        :returns: True. A failed check raises ``AssertionError``.
        """
        response_json: SmarterDictType = json.loads(response.content.decode("utf-8"))
        self.assertIsInstance(response_json, dict)
        response_data = response_json.get(SCLIResponseGet.DATA.value)
        if not isinstance(response_data, dict):
            self.fail(f"Response data is not a dict. response_json: {response_json}")
        data = response_data.get(SCLIResponseGet.DATA.value)
        if not isinstance(data, dict):
            self.fail(f"Response data.data is not a dict. response_json: {response_json}")

        self.assertIn("titles", data.keys(), msg=f"'titles' missing in manifest dict. response_json: {response_json}")
        self.assertIn("items", data.keys(), msg=f"'items' missing in manifest dict. response_json: {response_json}")

        return True

    def validate_apply(
        self,
        response: SmarterJournaledJsonResponse,
    ) -> bool:
        """
        Assert that the response's ``data`` is the applied resource's identity: its api version, kind and name.

        ``apply()`` returns only the resource's identity, never the broker's internals, e.g. its request, authentication
        or cache key. See :class:`~smarter.lib.manifest.broker.result.SAMBrokerCommandResult`.

        :param response: The response of the broker's ``apply()``.
        :returns: True. A failed check raises ``AssertionError``.
        """
        response_json: SmarterDictType = json.loads(response.content.decode("utf-8"))
        self.assertIsInstance(response_json, dict)
        data = response_json.get(SCLIResponseGet.DATA.value)
        self.assertIsInstance(
            data, dict, msg=f"Response data is not a dict. response_json: {response_json}, data: {data}"
        )
        self.assertEqual(
            set(data),  # type: ignore[arg-type]
            set(SAMBrokerCommandResult.model_fields),
            msg=f"apply returned more than the resource's identity. response_json: {response_json}",
        )
        self.assertIsNotNone(data.get(SAMKeys.APIVERSION.value), msg=f"apiVersion missing: {response_json}")  # type: ignore
        self.assertIsNotNone(data.get(SAMKeys.KIND.value), msg=f"kind missing: {response_json}")  # type: ignore
        return True
