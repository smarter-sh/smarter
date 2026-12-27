# pylint: disable=wrong-import-position,protected-access
"""Test the broker of API keys, :mod:`smarter.apps.core.drf.manifest.brokers.auth_token`."""

import copy
import os
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from pydantic_core import ValidationError

from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.drf.manifest.brokers.auth_token import (
    LOGGED_FIELDS,
    SAMSmarterAuthTokenBroker,
    SAMSmarterAuthTokenBrokerError,
    loggable_fields,
)
from smarter.apps.core.drf.manifest.models.auth_token.metadata import (
    SAMSmarterAuthTokenMetadata,
)
from smarter.apps.core.drf.manifest.models.auth_token.model import SAMSmarterAuthToken
from smarter.apps.core.drf.manifest.models.auth_token.spec import (
    SAMSmarterAuthTokenSpec,
    SAMSmarterAuthTokenSpecConfig,
)
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import SAMMetadataKeys
from smarter.lib.manifest.parsing import parse_manifest, read_manifest_file
from smarter.lib.typing import SmarterDictType, required

logger = logging.getSmarterLogger(__name__)


class TestSmarterAuthTokenBrokerBase(TestSAMBrokerBaseClass):
    """
    Provide a SAMSmarterAuthTokenBroker, initialized from ``data/auth-token.yaml``, to this module's test classes.

    A broker carries out the CLI's commands, such as ``apply`` and ``describe``, for one kind of manifest. This one's
    kind is SmarterAuthToken, an API key.

    The class has no tests. It sets the broker's class and the test manifest for
    :class:`~smarter.apps.core.manifest.tests.test_broker_base.TestSAMBrokerBaseClass`, which provides the user, the
    request and the parsed manifest. :attr:`broker` is the broker, and :attr:`kwargs` the arguments with which a test
    calls its commands. A test that needs another broker assigns it to ``self._broker``.
    """

    def setUp(self):
        """Configure the base class with the broker's class and the test manifest."""
        super().setUp()
        self._broker_class = SAMSmarterAuthTokenBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("auth-token.yaml")

    @property
    def ready(self) -> bool:
        """Return True if the base class is ready, after asserting the types of the manifest and the request."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMSmarterAuthTokenBroker]:
        """Return the class of the broker under test."""
        return SAMSmarterAuthTokenBroker

    @property
    def broker(self) -> SAMSmarterAuthTokenBroker:
        return super().broker  # type: ignore

    @property
    def kwargs(self) -> SmarterDictType:
        """Return the keyword arguments of the broker's commands: the name in the manifest's metadata."""
        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before ready state")
        if not self.broker.manifest:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before manifest is set")
        return {
            SAMMetadataKeys.NAME.value: self.broker.manifest.metadata.name,
        }


class TestSmarterAuthTokenBroker(TestSmarterAuthTokenBrokerBase):
    """
    Test SAMSmarterAuthTokenBroker's initialization, properties and commands, with real requests and API keys.

    Applying a manifest creates an API key, or updates the one with the same name. A new key must have a digest of its
    own, because the digest is the primary key: keys with an empty one would overwrite each other. The key gets the
    manifest's tags, its annotations, and its allowed networks in their canonical form. An API key has no logs and can't
    be prompted, so ``logs()`` and ``prompt()`` aren't implemented.

    Only the ``broker_ready`` signal is patched, in the test that counts how often it is sent.
    """

    def test_setup(self):
        """The fixtures are ready, and a broker is created from them."""
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSmarterAuthTokenBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMSmarterAuthTokenBroker)
        logger.info("SAMSmarterAuthTokenBroker initialized successfully for testing.")

    def test_is_valid(self):
        """A broker with a valid manifest is valid."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """The broker's kind and its manifest's fields can't be reassigned."""

        with self.assertRaises(AttributeError):
            self.broker.kind = "NewKind"  # type: ignore

        with self.assertRaises(ValidationError):
            self.broker.manifest.metadata.name = "NewManifestName"  # type: ignore

        with self.assertRaises(ValidationError):
            self.broker.manifest.metadata.annotations = []  # type: ignore

        with self.assertRaises(ValidationError):
            self.broker.manifest.metadata.tags = []  # type: ignore

        # test any field in spec.config
        with self.assertRaises(ValidationError):
            self.broker.manifest.spec.config.companyName = "New Company Name"  # type: ignore

        # test any field in status
        if self.broker.manifest.status:  # type: ignore
            with self.assertRaises(ValidationError):
                self.broker.manifest.status.adminAccount = None  # type: ignore

    def test_ready_sends_broker_ready_once(self):
        """The broker sends ``broker_ready`` the first time that it is ready, and not again."""
        with patch("smarter.apps.core.drf.manifest.brokers.auth_token.broker_ready") as broker_ready:
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            self.assertTrue(broker.ready)
            self.assertTrue(broker.ready)
        broker_ready.send.assert_called_once_with(sender=type(broker), broker=broker)

    def test_ready(self):
        """The manifest, request and broker of the test are ready."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """The test manifest's sections are accepted by the SAMSmarterAuthToken model and its nested models."""
        # Verify that our SAM manifest is capable of initializing the SAM Model.
        metadata = {**required(self.manifest_data["metadata"], "manifest_metadata")}
        logger.info("loading manifest spec: %s", self.manifest_data["spec"])
        spec = {
            "config": SAMSmarterAuthTokenSpecConfig(**required(self.manifest_data["spec"], "manifest_spec")["config"]),
        }
        SAMSmarterAuthToken(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMSmarterAuthTokenMetadata(**metadata),
            spec=SAMSmarterAuthTokenSpec(**spec),
        )

    def test_broker_initialization(self):
        """A new broker has the SmarterAuthToken kind and ORM model."""
        broker: SAMSmarterAuthTokenBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)
        self.assertEqual(broker.kind, "SmarterAuthToken")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "SmarterAuthToken")

    def test_initialization_from_class(self):
        """A broker created from a request and a manifest dict is ready."""
        broker: SAMSmarterAuthTokenBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """``to_json()`` returns a dict that serializes to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """A broker is created from another broker's manifest model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)

    def test_manifest_model_initialization(self):
        """The manifest model is rebuilt from its own dump."""
        sam_account = SAMSmarterAuthToken(**self.broker.manifest.model_dump())  # type: ignore
        self.assertIsInstance(sam_account, SAMSmarterAuthToken)

    def test_formatted_class_name(self):
        """The formatted class name is a string."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)

    def test_kind_property(self):
        """The broker's kind is SmarterAuthToken."""
        self.assertEqual(self.broker.kind, "SmarterAuthToken")

    def test_manifest_property(self):
        """Reading the manifest doesn't raise."""
        try:
            _ = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")

    def test_manifest_to_django_orm(self):
        """The manifest is converted to a dict of ORM fields."""
        if self.broker.manifest:
            orm_dict = self.broker.manifest_to_django_orm()
            self.assertIsInstance(orm_dict, dict)

    def test_django_orm_to_manifest_dict(self):
        """The ORM instance is converted to a manifest dict."""
        if self.broker.manifest:
            manifest_dict = self.broker.django_orm_to_manifest_dict()
            self.assertIsInstance(manifest_dict, dict)

    def test_example_manifest(self):
        """``example_manifest()`` returns a complete manifest in a journaled response."""
        response = self.broker.example_manifest(self.request)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """``get()`` returns the titles and items of the user's API keys in a journaled response."""
        response = self.broker.get(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """``apply()`` saves the manifest's fields, tags, annotations and canonical networks, and creates a digest."""
        logger.debug("request body: %s", self.request.body.decode() if self.request.body else None)
        response = self.broker.apply(self.request, **self.kwargs)  # type: ignore
        logger.debug("response: %s", response.content.decode())

        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)
        # the manifest's networks are saved in their canonical form.
        smarter_auth_token = required(self.broker.smarter_auth_token, "smarter_auth_token")
        self.assertEqual(smarter_auth_token.allowed_networks, ["8.8.4.0/24", "2001:4860::/32"])

        # the key has a digest, its primary key: an empty one would be shared by every key that a manifest creates.
        self.assertEqual(len(smarter_auth_token.digest), 128)

        # the manifest's tags are saved the first time it is applied, and again when they change.
        manifest_tags = required(self.broker.manifest, "manifest").metadata.tags or []
        self.assertTrue(manifest_tags)
        self.assertEqual(smarter_auth_token.tags_list, sorted(manifest_tags))
        smarter_auth_token.tags.set(["another-tag"])
        self.broker.apply(self.request, **self.kwargs)
        self.assertEqual(smarter_auth_token.tags_list, sorted(manifest_tags))

        # self.broker.manifest.metadata.annotations is a map of keys to string values.
        # verify that smarter_auth_token.annotations holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        if not self.broker.manifest:
            self.fail("Broker manifest is not set. Cannot compare annotations.")
        if not self.broker.smarter_auth_token:
            self.fail("Broker smarter_auth_token is not set. Cannot compare annotations.")

        manifest_annotations = json.dumps(sort_annotations(self.broker.manifest.metadata.annotations or []))
        account_annotations = json.dumps(sort_annotations(self.broker.smarter_auth_token.annotations or []))
        self.assertEqual(
            manifest_annotations,
            account_annotations,
            f"SmarterAuthToken annotations do not match manifest annotations. manifest: {manifest_annotations}, smarter_auth_token: {account_annotations}",
        )

        self.assertEqual(
            self.broker.manifest.metadata.name,
            self.broker.smarter_auth_token.name,
            f"SmarterAuthToken name does not match manifest name. manifest: {self.broker.manifest.metadata.name}, smarter_auth_token: {self.broker.smarter_auth_token.name}",
        )
        self.assertEqual(
            self.broker.manifest.spec.config.isActive,
            self.broker.smarter_auth_token.is_active,
            f"SmarterAuthToken is_active does not match manifest isActive. manifest: {self.broker.manifest.spec.config.isActive}, smarter_auth_token: {self.broker.smarter_auth_token.is_active}",
        )
        self.assertEqual(
            self.broker.manifest.spec.config.username or "",
            self.broker.smarter_auth_token.user.username or "",
            f"SmarterAuthToken username does not match manifest username. manifest: {self.broker.manifest.spec.config.username}, smarter_auth_token: {self.broker.smarter_auth_token.user.username}",
        )

    def test_describe(self):
        """``describe()`` returns an applied API key, including its allowed networks."""
        response = self.broker.apply(self.request, **self.kwargs)  # type: ignore
        response = self.broker.describe(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())
        self.assertIn("2001:4860::/32", response.content.decode())

    def test_delete(self):
        """A placeholder without assertions: ``delete()`` is not tested here."""

    def test_undeploy(self):
        """``undeploy()`` succeeds with a journaled response."""
        response = self.broker.undeploy(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())

    def test_chat_not_implemented(self):
        """An API key can't be prompted: ``prompt()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)  # type: ignore

    def test_logs_returns_ok(self):
        """An API key has no logs: ``logs()`` is not implemented, despite the test's name."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)  # type: ignore

    def test_deploy(self):
        """``deploy()`` succeeds for an applied API key, with a journaled response."""
        response = self.broker.apply(self.request, **self.kwargs)  # type: ignore
        response = self.broker.deploy(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())


class TestSmarterAuthTokenBroker2(TestSmarterAuthTokenBrokerBase):
    """
    Test ``delete()`` for a request that has no manifest.

    Without a manifest the broker doesn't know which API key is meant, so it isn't ready and must refuse. The test
    removes the request's body and creates a new broker for it.
    """

    # pylint: disable=W0212
    def test_delete_smarter_auth_token_not_found(self):
        """``delete()`` raises SAMBrokerNotReadyError if the request has no manifest."""
        self.request._body = None  # type: ignore
        self._broker = self.SAMBrokerClass(self.request)

        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.delete(self.request, {"name": "nonexistent-smarter_auth_token"})  # type: ignore


class TestSmarterAuthTokenBroker3(TestSmarterAuthTokenBrokerBase):
    """
    Test ``describe()`` for a request that has no manifest.

    As in :class:`TestSmarterAuthTokenBroker2`, the broker doesn't know which API key is meant. The test removes the
    request's body, creates a new broker for it, and accepts either a not ready or a not found error.
    """

    # pylint: disable=W0212
    def test_describe_smarter_auth_token_not_found(self):
        """``describe()`` raises a not found or a not ready error if the request has no manifest."""
        request = self.request
        request._body = None  # type: ignore
        self._broker = self.SAMBrokerClass(request)
        with self.assertRaises((SAMBrokerNotFoundError, SAMBrokerNotReadyError)):
            self.broker.describe(request, {"name": "nonexistent-smarter_auth_token"})  # type: ignore


class TestSmarterAuthTokenBrokerBranches(TestSmarterAuthTokenBrokerBase):
    """
    Test the broker's error handling, its permissions, and what it logs about an API key.

    An error must be reported as what it is: two keys with the same name are the user's to rename, so that is a 400,
    while a failure of the database is the platform's. A user who doesn't administer the account can't manage another
    user's key, and a staff user can't create one for a superuser, because the key would give them the superuser's
    permissions. A key's digest and an account's company name are never logged.

    :meth:`patch_property` replaces one of the broker's properties until the end of the test. Most tests use it, or
    patch the ORM's lookup, to produce a case that a valid manifest can't.
    """

    def patch_property(self, name: str, value) -> None:
        """
        Replace one of the broker's properties until the end of the test.

        :param name: The property's name.
        :param value: The value that it returns.
        """
        patcher = patch.object(SAMSmarterAuthTokenBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMSmarterAuthTokenBrokerError(message="x", thing="SmarterAuthToken")
        self.assertEqual(error.get_formatted_err_message, "Smarter API SmarterAuthToken Manifest Broker Error")

    def test_loggable_fields(self):
        """A key is logged without its ``digest`` or ``token_key``, which are derived from the token."""
        token = MagicMock(spec=SmarterAuthToken)
        token.digest = "digest-value"
        token.token_key = "key-value"
        token.name = "a-token"
        fields = loggable_fields(token)
        self.assertEqual(set(fields or {}), set(LOGGED_FIELDS))
        self.assertEqual((fields or {})["name"], "a-token")
        self.assertNotIn("digest-value", str(fields))
        self.assertNotIn("key-value", str(fields))
        self.assertIsNone(loggable_fields(None))

    def test_without_a_username(self):
        """Without a username, the broker finds no API key and has no ORM meta instance."""
        broker = self.broker
        broker._smarter_auth_token = None
        broker._orm_meta_instance = None
        broker._orm_instance = None
        self.patch_property("token_username", None)
        self.assertIsNone(broker.smarter_auth_token)
        broker.orm_meta_instance_setter()
        self.assertIsNone(broker._orm_meta_instance)

    def test_orm_meta_instance_setter(self):
        """The ORM instance is reused, and a key that is missing or can't be read leaves no ORM meta instance."""
        broker = self.broker
        orm_instance = MagicMock(spec=SmarterAuthToken)
        broker._orm_instance = orm_instance
        broker.orm_meta_instance_setter()
        self.assertIs(broker._orm_meta_instance, orm_instance)

        broker._orm_instance = None
        self.patch_property("token_username", self.admin_user.username)
        for error in (SmarterAuthToken.DoesNotExist, RuntimeError("database down")):
            with self.subTest(error=error), patch.object(SmarterAuthToken.objects, "get", side_effect=error):
                broker.orm_meta_instance_setter()
                self.assertIsNone(broker._orm_meta_instance)

    def test_duplicate_names(self):
        """If a user has two API keys with the broker's name, the warning and the error say to rename one (#971)."""
        broker = self.broker
        broker._orm_instance = None
        broker._orm_meta_instance = None
        broker._smarter_auth_token = None
        self.patch_property("token_username", self.admin_user.username)
        duplicates = SmarterAuthToken.MultipleObjectsReturned("get() returned more than one SmarterAuthToken")
        with patch.object(SmarterAuthToken.objects, "get", side_effect=duplicates):
            with patch("smarter.apps.core.drf.manifest.brokers.auth_token.logger") as mock_logger:
                broker.orm_meta_instance_setter()
            self.assertIsNone(broker._orm_meta_instance)
            mock_logger.error.assert_not_called()
            self.assertIn("Rename all but one", str(mock_logger.warning.call_args))
            with self.assertRaisesRegex(SAMSmarterAuthTokenBrokerError, "Rename all but one"):
                _ = broker.smarter_auth_token

    def test_duplicate_names_are_a_client_error(self):
        """
        The duplicate-names error is a 400 with the reason, not a 500 that reports a bug.

        A broker error that is chained to another exception counts as an internal error. The error is therefore raised
        ``from None``, both by the lookup that ``describe()`` uses and by ``orm_instance``, which ``apply()`` and
        ``delete()`` use.
        """
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.api.v1.cli.views.base import (
            http_status_for_exception,
        )

        broker = self.broker
        broker._orm_instance = None
        broker._smarter_auth_token = None
        self.patch_property("token_username", self.admin_user.username)
        duplicates = SmarterAuthToken.MultipleObjectsReturned("get() returned more than one SmarterAuthToken")
        with patch.object(SmarterAuthToken.objects, "get", side_effect=duplicates):
            with self.assertRaises(SAMSmarterAuthTokenBrokerError) as describe_error:
                _ = broker.smarter_auth_token
            with self.assertRaisesRegex(SAMSmarterAuthTokenBrokerError, "Rename all but one") as orm_error:
                _ = broker.orm_instance
        for error in (describe_error.exception, orm_error.exception):
            self.assertIsNone(error.__cause__)
            self.assertEqual(http_status_for_exception(error), 400)

    def test_orm_meta_instance_setter_logs_the_account_number(self):
        """The log identifies the account by its number, without its company name (#971)."""
        broker = self.broker
        broker._orm_instance = None
        self.patch_property("token_username", self.admin_user.username)
        with patch.object(SmarterAuthToken.objects, "get", side_effect=RuntimeError("database down")):
            with patch("smarter.apps.core.drf.manifest.brokers.auth_token.logger") as mock_logger:
                broker.orm_meta_instance_setter()
        logged = str(mock_logger.error.call_args)
        self.assertIn(self.account.account_number, logged)
        self.assertNotIn(str(self.account.company_name), logged)

    def test_conversions_need_a_manifest_and_token(self):
        broker = self.broker
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]
        with self.assertRaises(SAMSmarterAuthTokenBrokerError):
            _ = broker.manifest
        broker._manifest = None
        self.patch_property("smarter_auth_token", None)
        with self.assertRaises(SAMSmarterAuthTokenBrokerError):
            broker.django_orm_to_manifest_dict()
        self.patch_property("manifest", None)
        with self.assertRaises(SAMSmarterAuthTokenBrokerError):
            broker.manifest_to_django_orm()

    def test_token_key_after_create(self):
        broker = self.broker
        broker._created = True
        broker._token_key = "a-key"
        self.assertEqual(broker.token_key, "a-key")

    def test_manifest_to_django_orm_needs_a_dict_config(self):
        broker = self.broker
        real = broker.to_snake_case
        calls = []

        def to_snake_case(value):
            """Convert the metadata, then fail to convert the config."""
            calls.append(value)
            return real(value) if len(calls) == 1 else "not a dict"

        with patch.object(SAMSmarterAuthTokenBroker, "to_snake_case", side_effect=to_snake_case):
            with self.assertRaises(SAMSmarterAuthTokenBrokerError):
                broker.manifest_to_django_orm()

    def test_django_orm_to_manifest_dict_needs_a_manifest(self):
        self.patch_property("smarter_auth_token", MagicMock(spec=SmarterAuthToken))
        self.patch_property("manifest", None)
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.django_orm_to_manifest_dict()

    def test_invalid_manifest_from_the_manifest_data(self):
        """Manifest data that fails Pydantic validation leaves no manifest."""
        broker = self.broker
        broker._manifest = None
        invalid: SmarterDictType = read_manifest_file(self.manifest_filespec)
        invalid["spec"] = {"config": 42}
        broker.manifest_data_setter(invalid)
        try:
            manifest = broker.manifest
        except SAMSmarterAuthTokenBrokerError:
            manifest = None
        self.assertIsNone(manifest)

    def test_get_with_an_unserializable_token(self):
        self.broker.apply(self.request, **self.kwargs)
        cases: tuple[SmarterDictType, Exception] = ({}, RuntimeError("boom"))
        for data in cases:
            with self.subTest(data=data):
                serializer = MagicMock()
                type(serializer.return_value).data = PropertyMock(
                    side_effect=data if isinstance(data, Exception) else None, return_value=data
                )
                with (
                    patch(
                        "smarter.apps.core.drf.manifest.brokers.auth_token.SmarterAuthTokenMiniSerializer", serializer
                    ),
                    patch.object(SmarterAuthToken, "get_cached_objects", return_value=[self.broker.smarter_auth_token]),
                ):
                    with self.assertRaises(SAMSmarterAuthTokenBrokerError):
                        self.broker.get(self.request, **self.kwargs)

    def test_apply_and_delete_permissions(self):
        """A user who doesn't administer the account can't apply or delete another user's API key."""
        self.broker.apply(self.request, **self.kwargs)
        non_staff = MagicMock(spec=self.admin_user.__class__, is_staff=False, is_superuser=False)
        for user in ("not a user", non_staff):
            with self.subTest(user=user):
                with patch.object(SAMSmarterAuthTokenBroker, "user", new_callable=PropertyMock, return_value=user):
                    with self.assertRaises(SAMBrokerError):
                        self.broker.apply(self.request, **self.kwargs)
                    with self.assertRaises(SAMBrokerError):
                        self.broker.delete(self.request, **self.kwargs)

    def test_allowed_networks_are_validated(self):
        """A manifest is invalid if ``allowedNetworks`` has anything but CIDR ranges or addresses."""
        with self.assertRaises(ValidationError):
            SAMSmarterAuthTokenSpecConfig(isActive=True, username="admin", allowedNetworks=["the office"])
        config = SAMSmarterAuthTokenSpecConfig(isActive=True, username="admin")
        self.assertEqual(config.allowedNetworks, [])

    def test_apply_needs_a_manifest(self):
        kwargs = self.kwargs
        self.patch_property("manifest", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.apply(self.request, **kwargs)

    def test_apply_for_an_unknown_user(self):
        user_model = self.admin_user.__class__
        with patch(
            "smarter.apps.core.drf.manifest.brokers.auth_token.User.objects.get", side_effect=user_model.DoesNotExist
        ):
            with self.assertRaises(SAMBrokerError) as raised:
                self.broker.apply(self.request, **self.kwargs)
        # the message is for the person who applied the manifest, so it has no stack trace.
        self.assertNotIn("Traceback", str(raised.exception))

    def test_staff_cannot_issue_keys_for_superusers(self):
        """A staff user who isn't a superuser can't apply an API key for a superuser."""
        staff = MagicMock(spec=self.admin_user.__class__, is_staff=True, is_superuser=False, username="staff")
        superuser = MagicMock(is_superuser=True)
        with (
            patch.object(SAMSmarterAuthTokenBroker, "user", new_callable=PropertyMock, return_value=staff),
            patch("smarter.apps.core.drf.manifest.brokers.auth_token.User.objects.get", return_value=superuser),
        ):
            with self.assertRaises(SAMBrokerError):
                self.broker.apply(self.request, **self.kwargs)

    def test_apply_save_error(self):
        with patch.object(SmarterAuthToken, "save", side_effect=RuntimeError("database down")):
            with self.assertRaises(Exception):
                self.broker.apply(self.request, **self.kwargs)

    def test_describe_and_delete_errors(self):
        self.broker.apply(self.request, **self.kwargs)
        with patch.object(SAMSmarterAuthTokenBroker, "django_orm_to_manifest_dict", side_effect=RuntimeError("x")):
            with self.assertRaises(SAMSmarterAuthTokenBrokerError):
                self.broker.describe(self.request, **self.kwargs)
        with patch.object(SmarterAuthToken, "delete", side_effect=RuntimeError("x")):
            with self.assertRaises(SAMSmarterAuthTokenBrokerError):
                self.broker.delete(self.request, **self.kwargs)

    def test_deploy_activates_and_undeploy_needs_a_token(self):
        self.broker.apply(self.request, **self.kwargs)
        token = self.broker.smarter_auth_token
        assert token is not None
        token.is_active = False
        token.save()
        self.broker.deploy(self.request, **self.kwargs)
        token.refresh_from_db()
        self.assertTrue(token.is_active)
        self.patch_property("smarter_auth_token", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.deploy(self.request, **self.kwargs)
        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.undeploy(self.request, **self.kwargs)


class TestSmarterAuthTokenBrokerAccountAdmin(TestSmarterAuthTokenBrokerBase):
    """
    Test for whom an account admin, who isn't staff, can create an API key.

    An API key acts as its user, so whoever creates one for another person could act as that person. An account admin
    may therefore create a key for themselves, but not for a user of another account, nor for a staff user, whose role
    is higher than their own.

    :meth:`setUp` makes the account's non-admin user an account admin, and :meth:`broker_for` returns a broker that acts
    as that user. :class:`TestSmarterAuthTokenBrokerMember` repeats the tests for an ordinary member.
    """

    def setUp(self):
        super().setUp()
        self.member = self.make_non_admin_an_account_admin()

    def broker_for(self, username: str) -> SAMSmarterAuthTokenBroker:
        """
        Return a broker that acts as the account admin, whose manifest requests a new API key for a user.

        The key is deleted after the test.

        :param username: The user who gets the API key.
        :returns: The broker.
        """
        data = copy.deepcopy(required(self.manifest_data, "the test manifest"))
        name = f"test_account_admin_token_{self.hash_suffix}"
        data["metadata"]["name"] = name
        data["spec"]["config"]["username"] = username
        self.addCleanup(SmarterAuthToken.objects.filter(name=name).delete)
        broker = SAMSmarterAuthTokenBroker(request=self.request, manifest=parse_manifest(json.dumps(data)))
        for prop, value in (("user", self.non_admin_user), ("user_profile", self.member), ("account", self.account)):
            patcher = patch.object(SAMSmarterAuthTokenBroker, prop, new_callable=PropertyMock, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return broker

    def test_applies_their_own_api_key(self):
        """An account admin creates their own api key, which acts in their account."""
        broker = self.broker_for(self.non_admin_user.username)
        self.assertTrue(broker.administers_account)
        broker.apply(self.request, name=broker.manifest.metadata.name)  # type: ignore[union-attr]
        api_key = SmarterAuthToken.objects.get(name=broker.manifest.metadata.name)  # type: ignore[union-attr]
        self.assertEqual(api_key.user, self.non_admin_user)
        self.assertEqual(api_key.user_profile, self.member)

    def test_refuses_a_user_of_another_account(self):
        """An account admin can't create an api key of a user who doesn't belong to their account."""
        outsider = User.objects.create(username=f"test_token_outsider_{self.hash_suffix}")
        self.addCleanup(outsider.delete)
        broker = self.broker_for(outsider.username)
        with self.assertRaisesRegex(SAMBrokerError, "does not belong to this account"):
            broker.apply(self.request, name=broker.manifest.metadata.name)  # type: ignore[union-attr]

    def test_refuses_a_staff_user(self):
        """An account admin who isn't staff can't create an api key of a staff user, whose role is higher."""
        staff = User.objects.create(username=f"test_token_staff_{self.hash_suffix}", is_staff=True)
        self.addCleanup(staff.delete)
        UserProfile.objects.create(user=staff, account=self.account, name=f"test_token_staff_{self.hash_suffix}")
        broker = self.broker_for(staff.username)
        with self.assertRaisesRegex(SAMBrokerError, "higher administrative roles"):
            broker.apply(self.request, name=broker.manifest.metadata.name)  # type: ignore[union-attr]


class TestSmarterAuthTokenBrokerMember(TestSmarterAuthTokenBrokerAccountAdmin):
    """
    Test that a user who administers nothing manages their own API keys, and no other user's.

    Anyone may have a program that calls Smarter, so an ordinary member may create and delete keys for themselves. The
    class inherits the fixtures of :class:`TestSmarterAuthTokenBrokerAccountAdmin`, removes the account admin role in
    :meth:`setUp`, and overrides each test, because its outcome or its reason differs.
    """

    def setUp(self):
        super().setUp()
        self.unset_account_admin(self.member)

    def test_applies_their_own_api_key(self):
        """A member creates their own api key, which acts in their account."""
        broker = self.broker_for(self.non_admin_user.username)
        self.assertFalse(broker.administers_account)
        name = broker.manifest.metadata.name  # type: ignore[union-attr]
        broker.apply(self.request, name=name)
        api_key = SmarterAuthToken.objects.get(name=name)
        self.assertEqual((api_key.user, api_key.user_profile), (self.non_admin_user, self.member))
        broker.delete(self.request, name=name)
        self.assertFalse(SmarterAuthToken.objects.filter(name=name).exists())

    def test_refuses_a_user_of_another_account(self):
        """A member can't create an api key of another user, in their account or outside it."""
        broker = self.broker_for(self.admin_user.username)
        with self.assertRaisesRegex(SAMBrokerError, "Only account admins"):
            broker.apply(self.request, name=broker.manifest.metadata.name)  # type: ignore[union-attr]

    def test_refuses_a_staff_user(self):
        """Not repeated: a member is refused every other user, regardless of role."""
