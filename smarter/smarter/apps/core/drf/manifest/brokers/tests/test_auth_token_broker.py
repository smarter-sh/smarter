# pylint: disable=wrong-import-position,protected-access
"""Test SAMSmarterAuthTokenBroker."""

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
    Test the Smarter SAMSmarterAuthTokenBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    def setUp(self):
        """
        Test-level setup.

        Before we delve into the actual unit tests, we need to
        ensure that our test environment is properly configured and that we
        can initialize the precursors for testing the SAMSmarterAuthTokenBroker.
        """
        super().setUp()
        self._broker_class = SAMSmarterAuthTokenBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("auth-token.yaml")

    @property
    def ready(self) -> bool:
        """Return True if the broker is ready."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMSmarterAuthTokenBroker]:
        """Return the SAMSmarterAuthTokenBroker class definition for this test."""
        return SAMSmarterAuthTokenBroker

    @property
    def broker(self) -> SAMSmarterAuthTokenBroker:
        return super().broker  # type: ignore

    @property
    def kwargs(self) -> SmarterDictType:
        """Return default kwargs for broker methods."""
        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before ready state")
        if not self.broker.manifest:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before manifest is set")
        return {
            SAMMetadataKeys.NAME.value: self.broker.manifest.metadata.name,
        }


class TestSmarterAuthTokenBroker(TestSmarterAuthTokenBrokerBase):
    """
    Test the Smarter SAMSmarterAuthTokenBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    def test_setup(self):
        """Verify that setup initialized the broker correctly."""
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
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """Test that the broker instance is immutable after initialization."""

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
        """A SAMSmarterAuthTokenBroker sends broker_ready the first time it is ready, and not again."""
        with patch("smarter.apps.core.drf.manifest.brokers.auth_token.broker_ready") as broker_ready:
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            self.assertTrue(broker.ready)
            self.assertTrue(broker.ready)
        broker_ready.send.assert_called_once_with(sender=type(broker), broker=broker)

    def test_ready(self):
        """Test that the test setup is ready."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """Test that the SAMSmarterAuthTokenBroker initializes correctly."""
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
        """Test that the broker initializes with required properties."""
        broker: SAMSmarterAuthTokenBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)
        self.assertEqual(broker.kind, "SmarterAuthToken")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "SmarterAuthToken")

    def test_initialization_from_class(self):
        """Test initialization of SAMSmarterAuthTokenBroker from class."""
        broker: SAMSmarterAuthTokenBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test to_json method returns JSON serializable output."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the manifest property can initialize the broker and model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMSmarterAuthTokenBroker)

    def test_manifest_model_initialization(self):
        """Test that the manifest property can initialize a SAMSmarterAuthToken model."""
        sam_account = SAMSmarterAuthToken(**self.broker.manifest.model_dump())  # type: ignore
        self.assertIsInstance(sam_account, SAMSmarterAuthToken)

    def test_formatted_class_name(self):
        """Test formatted_class_name returns a string containing SAMSmarterAuthTokenBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)

    def test_kind_property(self):
        """Test kind property returns 'SmarterAuthToken'."""
        self.assertEqual(self.broker.kind, "SmarterAuthToken")

    def test_manifest_property(self):
        """Test manifest property returns a SAMSmarterAuthToken or None if not ready."""
        try:
            _ = self.broker.manifest
        # pylint: disable=broad-except
        except Exception as e:
            self.fail(f"manifest property raised: {e}")

    def test_manifest_to_django_orm(self):
        """Test manifest_to_django_orm returns a dict."""
        if self.broker.manifest:
            orm_dict = self.broker.manifest_to_django_orm()
            self.assertIsInstance(orm_dict, dict)

    def test_django_orm_to_manifest_dict(self):
        """Test django_orm_to_manifest_dict returns a dict or raises if manifest is not set."""
        if self.broker.manifest:
            manifest_dict = self.broker.django_orm_to_manifest_dict()
            self.assertIsInstance(manifest_dict, dict)

    def test_example_manifest(self):
        """
        Test example_manifest method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.example_manifest(self.request)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """
        Test get method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.get(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """
        Test apply method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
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
        """
        Stub: test describe method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.apply(self.request, **self.kwargs)  # type: ignore
        response = self.broker.describe(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())
        self.assertIn("2001:4860::/32", response.content.decode())

    def test_delete(self):
        """Stub: test delete method."""

    def test_undeploy(self):
        """
        Test undeploy method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.undeploy(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())

    def test_chat_not_implemented(self):
        """Test prompt method raises not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)  # type: ignore

    def test_logs_returns_ok(self):
        """Stub: test logs method returns ok response."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.logs(self.request, **self.kwargs)  # type: ignore

    def test_deploy(self):
        """
        Test deploy method.

        Verify that it returns a SmarterJournaledJsonResponse with expected structure
        (see user broker test for details)
        """
        response = self.broker.apply(self.request, **self.kwargs)  # type: ignore
        response = self.broker.deploy(self.request, **self.kwargs)  # type: ignore
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        logger.info("Describe response: %s", response.content.decode())


class TestSmarterAuthTokenBroker2(TestSmarterAuthTokenBrokerBase):

    # pylint: disable=W0212
    def test_delete_smarter_auth_token_not_found(self):
        """Test delete method raises not found for missing smarter_auth_token."""
        self.request._body = None  # type: ignore
        self._broker = self.SAMBrokerClass(self.request)

        with self.assertRaises(SAMBrokerNotReadyError):
            self.broker.delete(self.request, {"name": "nonexistent-smarter_auth_token"})  # type: ignore


class TestSmarterAuthTokenBroker3(TestSmarterAuthTokenBrokerBase):

    # pylint: disable=W0212
    def test_describe_smarter_auth_token_not_found(self):
        """Test describe method raises not found for missing smarter_auth_token."""
        request = self.request
        request._body = None  # type: ignore
        self._broker = self.SAMBrokerClass(request)
        with self.assertRaises((SAMBrokerNotFoundError, SAMBrokerNotReadyError)):
            self.broker.describe(request, {"name": "nonexistent-smarter_auth_token"})  # type: ignore


class TestSmarterAuthTokenBrokerBranches(TestSmarterAuthTokenBrokerBase):
    """Test the SAMSmarterAuthTokenBroker branches that the happy-path tests don't reach."""

    def patch_property(self, name: str, value) -> None:
        patcher = patch.object(SAMSmarterAuthTokenBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMSmarterAuthTokenBrokerError(message="x", thing="SmarterAuthToken")
        self.assertEqual(error.get_formatted_err_message, "Smarter API SmarterAuthToken Manifest Broker Error")

    def test_loggable_fields(self):
        """A token is logged without its digest or token_key, which identify the token itself."""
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
        """Without a manifest or a user there's no token, nor an ORM meta instance."""
        broker = self.broker
        broker._smarter_auth_token = None
        broker._orm_meta_instance = None
        broker._orm_instance = None
        self.patch_property("token_username", None)
        self.assertIsNone(broker.smarter_auth_token)
        broker.orm_meta_instance_setter()
        self.assertIsNone(broker._orm_meta_instance)

    def test_orm_meta_instance_setter(self):
        """The ORM instance is reused, and a token that's missing or can't be read leaves no ORM meta instance."""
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
        """Two API keys of a user with the broker's name: a clear warning and error, not a generic failure (#971)."""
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
        """The duplicate-names error is a 400 that says what to rename, not a 500 that calls it a bug.

        A broker error chained to another exception is an internal error, so the error is raised from None, by
        describe's lookup and by orm_instance, which apply and delete use.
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
        """The log names the account by its number, never its string form, which has the company name (#971)."""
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
        """A user who doesn't administer the account may not apply or delete another user's auth token."""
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
        """A manifest whose allowedNetworks holds anything but CIDR ranges or addresses is invalid."""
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
            with self.assertRaises(SAMBrokerError):
                self.broker.apply(self.request, **self.kwargs)

    def test_staff_cannot_issue_keys_for_superusers(self):
        """A staff user who isn't a superuser can't apply a token for a superuser."""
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
    """Test that an account admin who isn't staff manages api keys of their own account's users, and no others."""

    def setUp(self):
        super().setUp()
        self.member = self.make_non_admin_an_account_admin()

    def broker_for(self, username: str) -> SAMSmarterAuthTokenBroker:
        """
        A broker of a new api key of ``username``, applied by the account admin.

        :param username: The api key's user.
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
    """Test that a user who administers nothing manages their own api keys, and nobody else's."""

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
        """Not repeated: a member is refused every other user, whatever their role."""
