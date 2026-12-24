# pylint: disable=wrong-import-position
"""Test SAMUserBroker."""

import datetime
import os
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from taggit.managers import TaggableManager

from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.identity.manifest.brokers.user import (
    SAMUserBroker,
    SAMUserBrokerError,
)
from smarter.apps.core.identity.manifest.models.user.model import SAMUser
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
)
from smarter.lib.manifest.enum import SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class TestSmarterUserBroker(TestSAMBrokerBaseClass):
    """
    Test the Smarter SAMUserBroker.

    TestSAMBrokerBaseClass provides common setup for SAM broker tests,
    including SmarterDictType and HttpRequest properties.
    """

    def setUp(self):
        """Test-level setup."""
        super().setUp()
        self._broker_class = SAMUserBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("user.yaml")

        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.setUp() not in a ready state")

    @property
    def ready(self) -> bool:
        """Return True if the broker is ready."""
        if not super().ready:
            return False

        self.assertIsInstance(self.manifest_data, dict)  # the test manifest, parsed from YAML into a dict
        self.assertIsInstance(self.manifest_data, dict)  # YAML manifest filem, converted to json dict
        self.assertIsInstance(self.manifest_data, dict)  # validated YAML string
        self.assertIsInstance(
            self.request, HttpRequest
        )  # authenticated Django HttpRequest object with valid yaml manifest in the body

        return True

    @property
    def SAMBrokerClass(self) -> type[SAMUserBroker]:
        """Return the SAMUserBroker class definition for this test."""
        return SAMUserBroker

    @property
    def broker(self) -> SAMUserBroker:
        return super().broker  # type: ignore[return-value]

    @property
    def kwargs(self) -> SmarterDictType:
        """Return default kwargs for broker methods."""
        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before ready state")
        manifest = self.broker.manifest
        if manifest is None:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before the broker has a manifest")
        return {
            SAMMetadataKeys.NAME.value: manifest.metadata.name,
        }

    def test_ready_sends_broker_ready_once(self):
        """A SAMUserBroker sends broker_ready the first time it is ready, and not again."""
        with patch("smarter.apps.core.identity.manifest.brokers.user.identity.broker_ready") as broker_ready:
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            self.assertTrue(broker.ready)
            self.assertTrue(broker.ready)
        broker_ready.send.assert_called_once_with(sender=type(broker), broker=broker)

    def test_setup(self):
        """Verify that setup initialized the broker correctly."""
        self.assertTrue(self.ready)

        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)  # the test manifest, parsed from YAML into a dict
        self.assertIsInstance(self.manifest_data, dict)  # YAML manifest filem, converted to json dict
        self.assertIsInstance(self.manifest_data, dict)  # validated YAML string
        self.assertIsInstance(
            self.request, HttpRequest
        )  # authenticated Django HttpRequest object with valid yaml manifest in the body

        # THIS IS WHAT WE ARE TESTING IN THIS CLASS.
        # ----------------------------------------------------------
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMUserBroker)

        # THIS IS WHAT WE ARE TESTING IN THIS CLASS.
        # ----------------------------------------------------------
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMUserBroker)

        logger.info("SAMUserBroker initialized successfully for testing.")

    def test_is_valid(self):
        """Test that the is_valid property returns True."""
        self.assertTrue(self.broker.is_valid)

    def test_broker_initialization(self):
        """Test that the broker initializes with required properties."""
        broker: SAMUserBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMUserBroker)
        self.assertEqual(broker.kind, "User")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "User")

    def test_account_contact_property(self):
        """Test account_contact property returns correct AccountContact or None."""
        broker: SAMUserBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)

        # Should be None if user is not authenticated or not set
        # pylint: disable=protected-access
        broker._account_contact = None
        self.broker.brokered_user = None

        self.assertIsNone(broker.account_contact)
        self.assertIsNone(broker.brokered_user_profile)

        self.broker.brokered_user = self.admin_user
        if hasattr(self.admin_user, "is_authenticated") and self.admin_user.is_authenticated:
            # If test DB is set up, this may return an AccountContact or None
            # We just check that it does not raise
            try:
                _ = broker.account_contact
            # pylint: disable=broad-except
            except Exception as e:
                self.fail(f"account_contact property raised: {e}")

    def test_initialization_from_class(self):
        """Test initialization of SAMUserBroker from class."""
        broker: SAMUserBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMUserBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """Test to_json method returns JSON serializable output."""
        # ensure that the broker to_json() method returns
        # JSON serializable output.
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """Test that the manifest property can initialize the broker and model."""
        # ensure that the broker manifest property can correctly
        # initialize the same broker class.
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMUserBroker)

    def test_manifest_model_initialization(self):
        """Test that the manifest property can initialize a SAMUser model."""
        # verify that the manifest property
        # can correctly initialize a SAMUser Pydantic model.
        manifest = self.broker.manifest
        assert manifest is not None
        sam_user = SAMUser(**manifest.model_dump())
        self.assertIsInstance(sam_user, SAMUser)

    def test_username_property(self):
        """Test username property returns the correct username or None."""

        self.broker.brokered_user = None
        # this will reinitialize from either the manifest or the ORM object
        self.assertIsNotNone(self.broker.username)

        self.broker.brokered_user = self.admin_user
        self.assertEqual(self.broker.username, getattr(self.admin_user, "username", None))

    def test_formatted_class_name(self):
        """Test formatted_class_name returns a string containing SAMUserBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMUserBroker", name)

    def test_kind_property(self):
        """Test kind property returns 'User'."""
        self.assertEqual(self.broker.kind, "User")

    def test_manifest_property(self):
        """Test manifest property returns a SAMUser or None if not ready."""
        # Should not raise, may return None if not all required fields are set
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
        {
            "data": {
                "apiVersion": "smarter.sh/v1",
                "kind": "User",
                "metadata": {
                "name": "test_admin_user_c7f0d65632f0faf2",
                "description": "no description",
                "version": "1.0.0",
                "tags": [],
                "annotations": [],
                "username": "test_admin_user_c7f0d65632f0faf2"
                },
                "spec": {
                "config": {
                    "firstName": "TestAdminFirstName_c7f0d65632f0faf2",
                    "lastName": "TestAdminLastName_c7f0d65632f0faf2",
                    "email": "test-admin-c7f0d65632f0faf2@mail.com",
                    "isStaff": true,
                    "isActive": true
                }
                }
            },
            "message": "User example manifest successfully generated",
            "api": "smarter.sh/v1",
            "thing": "User",
            "metadata": {
                "command": "example_manifest"
            }
        }
        """
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

        # the example is placeholder data, not a description of a real user, such as the smarter admin.
        data = json.loads(response.content.decode("utf-8"))["data"]
        self.assertEqual(data["spec"]["config"]["email"], "example.user@example.com")
        self.assertFalse(User.objects.filter(email=data["spec"]["config"]["email"]).exists())

    def test_get(self):
        """
        Test get method. Verify that it returns a SmarterJournaledJsonResponse with expected structure:
            {
            "data": {
                "apiVersion": "smarter.sh/v1",
                "kind": "User",
                "metadata": {
                "count": 1
                },
                "kwargs": {},
                "data": {
                    "titles": [],
                    "items": []
                }
            },
            "message": "Users got successfully",
            "api": "smarter.sh/v1",
            "thing": "User",
            "metadata": {
                "command": "get"
            }
            }
        """
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """
        Test apply method. Verify that it returns a SmarterJournaledJsonResponse with expected structure:
            {
            "data": {
                "ready": true,
                "url": "http://testserver/unknown/",
                "session_key": "74658c7e8820b4ec985c505c30ababa1b573ffe375d680f2277b369a400a38b1",
                "data": {
                    "apiVersion": "smarter.sh/v1",
                    "kind": "User",
                    "metadata": {
                        "description": "an example user manifest for the Smarter API User",
                        "name": "example_user",
                        "username": "example_user",
                        "version": "1.0.0",
                        "tags": [],
                        "annotations": []
                    },
                    "spec": {
                        "config": {
                        "email": "joe@mail.com",
                        "firstName": "John",
                        "isActive": true,
                        "isStaff": false,
                        "lastName": "Doe"
                        }
                    }
                },
                "message": "User test_admin_user_f7dc06d61589c9c7 applied successfully",
                "api": "smarter.sh/v1",
                "thing": "User",
                "metadata": {
                "command": "apply"
                }
            }
            }
        """
        manifest = self.broker.manifest
        assert manifest is not None
        kwargs = {
            "name": manifest.metadata.name,
        }
        response = self.broker.apply(self.request, kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)
        user = self.broker.brokered_user
        assert user is not None
        user_profile = self.broker.brokered_user_profile
        assert user_profile is not None

        # User fields
        self.assertEqual(
            manifest.spec.config.firstName,
            user.first_name,
            f"firstName does not match manifest: {manifest.spec.config.firstName}, user: {user.first_name}",
        )
        self.assertEqual(
            manifest.spec.config.lastName,
            user.last_name,
            f"lastName does not match manifest: {manifest.spec.config.lastName}, user: {user.last_name}",
        )
        self.assertEqual(
            manifest.spec.config.email,
            user.email,
            f"email does not match manifest: {manifest.spec.config.email}, user: {user.email}",
        )
        self.assertEqual(
            manifest.spec.config.isStaff,
            user.is_staff,
            f"isStaff does not match manifest: {manifest.spec.config.isStaff}, user: {user.is_staff}",
        )
        self.assertEqual(
            manifest.spec.config.isActive,
            user.is_active,
            f"isActive does not match manifest: {manifest.spec.config.isActive}, user: {user.is_active}",
        )

        # UserProfile fields
        self.assertEqual(
            manifest.metadata.name,
            user_profile.name,
            f"name does not match manifest: {manifest.metadata.name}, user_profile: {user_profile.name}",
        )
        self.assertEqual(
            manifest.metadata.description,
            user_profile.description,
            f"description does not match manifest: {manifest.metadata.description}, user_profile: {user_profile.description}",
        )
        self.assertEqual(
            manifest.metadata.version,
            user_profile.version,
            f"version does not match manifest: {manifest.metadata.version}, user_profile: {user_profile.version}",
        )

        # manifest.metadata.tags is a list of strings.
        # verify that user_profile.tags (TaggableManager) contains the same tags.
        manifest_tags = set(manifest.metadata.tags or [])
        django_orm_tags = None
        if isinstance(user_profile.tags, TaggableManager):
            django_orm_tags = set(user_profile.tags_list) if user_profile.tags else set()
        elif isinstance(user_profile.tags, set):
            django_orm_tags = user_profile.tags
        else:
            self.fail(f"user_profile.tags is of unexpected type: {type(user_profile.tags)}")

        self.assertEqual(manifest_tags, django_orm_tags)

        # manifest.metadata.annotations is a map of keys to string values.
        # verify that user_profile.annotations holds the same annotations.
        def normalize_annotation_value(val):
            if isinstance(val, datetime.datetime):
                # Always output in UTC ISO format with 'Z' if tzinfo is set
                if val.tzinfo is not None:
                    return val.astimezone(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
                return val.isoformat()
            elif isinstance(val, datetime.date):
                return val.isoformat()
            return val

        def normalize_annotations(annotations):
            return {k: normalize_annotation_value(v) for k, v in sorted((annotations or {}).items())}

        manifest_annotations = normalize_annotations(manifest.metadata.annotations)
        orm_annotations = normalize_annotations(user_profile.annotations)
        self.assertEqual(
            manifest_annotations,
            orm_annotations,
            f"Account annotations do not match manifest annotations. manifest: {manifest_annotations}, account: {orm_annotations}",
        )

    def test_describe(self):
        """
        Stub: test describe method. Verify that it returns a SmarterJournaledJsonResponse with expected structure:
            {
            "data": {
                "apiVersion": "smarter.sh/v1",
                "kind": "User",
                "metadata": {
                "name": "test_admin_user_ec61fb424a68796a",
                "description": "no description",
                "version": "1.0.0",
                "tags": [],
                "annotations": [],
                "username": "test_admin_user_ec61fb424a68796a"
                },
                "spec": {
                "config": {
                    "firstName": "TestAdminFirstName_ec61fb424a68796a",
                    "lastName": "TestAdminLastName_ec61fb424a68796a",
                    "email": "test-admin-ec61fb424a68796a@mail.com",
                    "isStaff": true,
                    "isActive": true
                }
                }
            },
            "message": "User test_admin_user_ec61fb424a68796a described successfully",
            "api": "smarter.sh/v1",
            "thing": "User",
            "metadata": {
                "command": "describe"
            }
            }
        """
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Describe response: %s", response.content.decode())

    def test_delete(self):
        """Stub: test delete method."""

    def test_deploy(self):
        """
        Test deploy method. Verify that it returns a SmarterJournaledJsonResponse with expected structure:
            {
                "message": "User test_admin_user_ec61fb424a68796a deployed successfully",
                "api": "smarter.sh/v1",
                "thing": "User",
                "metadata": {
                    "command": "deploy"
                }
            }
        """
        response = self.broker.deploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Deploy response: %s", response.content.decode())

    def test_undeploy(self):
        """
        Test undeploy method. Verify that it returns a SmarterJournaledJsonResponse with expected structure:
            {
                "message": "User test_admin_user_ec61fb424a68796a undeployed successfully",
                "api": "smarter.sh/v1",
                "thing": "User",
                "metadata": {
                    "command": "undeploy"
                }
            }
        """
        response = self.broker.undeploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Undeploy response: %s", response.content.decode())

    def test_chat_not_implemented(self):
        """Test prompt method raises not implemented."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_delete_user_not_found(self):
        """Test delete method raises not found for missing user."""
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        self._broker = self.SAMBrokerClass(self.request)
        with self.assertRaises(SAMBrokerNotFoundError):
            self.broker.delete(self.request, {"name": "nonexistent-user"})

    def test_describe_user_not_found(self):
        """Test describe method raises not found for missing user."""
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        self._broker = self.SAMBrokerClass(self.request)
        # with self.assertRaises(SAMBrokerNotFoundError):
        #     self.broker.describe(self.request, {"name": "nonexistent-user"})
        self.skipTest(
            "Skipping test_describe_user_not_found bc setupClass and setUp always find a way to get the manifest loaded."
        )

    def test_logs_returns_ok(self):
        """Stub: test logs method returns ok response."""
        response = self.broker.logs(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)


class TestSmarterUserBrokerBranches(TestSAMBrokerBaseClass):
    """Test the SAMUserBroker branches that the happy-path tests don't reach."""

    def setUp(self):
        super().setUp()
        self._broker_class = SAMUserBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("user.yaml")

    @property
    def broker(self) -> SAMUserBroker:
        return super().broker  # type: ignore[return-value]

    def patch_property(self, name: str, value) -> None:
        patcher = patch.object(SAMUserBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMUserBrokerError(message="x", thing="User")
        self.assertEqual(error.get_formatted_err_message, "Smarter API User Manifest Broker Error")

    def test_brokered_user_lookups(self):
        """Without a name there's no brokered user, an unknown name finds none, and a user without one has no profile."""
        broker = self.broker
        broker._brokered_user = None
        broker._brokered_user_profile = None
        broker._name = None
        self.patch_property("name", None)
        self.assertIsNone(broker.brokered_user)
        self.assertIsNone(broker.brokered_user_profile)
        self.assertIsNone(broker.account_contact)

        patch.stopall()
        broker._name = "no_such_user"
        self.assertIsNone(broker.brokered_user)

    def test_orm_meta_instance_setter(self):
        """The ORM instance is reused, and a user that's missing or can't be read leaves no ORM meta instance."""
        broker = self.broker
        orm_instance = MagicMock(spec=User)
        broker._orm_instance = orm_instance
        broker.orm_meta_instance_setter()
        self.assertIs(broker._orm_meta_instance, orm_instance)

        broker._orm_instance = None
        self.patch_property("name", None)
        broker.orm_meta_instance_setter()
        patch.stopall()

        self.patch_property("name", "no_such_user")
        for error in (User.DoesNotExist, RuntimeError("database down")):
            with self.subTest(error=error), patch.object(User.objects, "get", side_effect=error):
                broker.orm_meta_instance_setter()
                self.assertIsNone(broker._orm_meta_instance)

    def test_conversions_need_a_manifest(self):
        broker = self.broker
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]
        with self.assertRaises(SAMUserBrokerError):
            _ = broker.manifest
        broker._manifest = None
        self.patch_property("manifest", None)
        with self.assertRaises(SAMUserBrokerError):
            broker.manifest_to_django_orm()

    def test_account_contact_is_cached_and_needs_an_authenticated_user(self):
        broker = self.broker
        contact = MagicMock()
        broker._account_contact = contact
        self.assertIs(broker.account_contact, contact)
        broker._account_contact = None
        self.patch_property("brokered_user", MagicMock(is_authenticated=False))
        self.assertIsNone(broker.account_contact)

    def test_manifest_needs_an_account_or_user(self):
        broker = self.broker
        broker._manifest = None
        self.patch_property("account", None)
        self.patch_property("brokered_user", None)
        self.assertIsNone(broker.manifest)

    def test_manifest_from_a_user_needs_a_profile(self):
        broker = self.broker
        broker._manifest = None
        self.patch_property("manifest_data", None)
        self.patch_property("brokered_user", MagicMock())
        self.patch_property("brokered_user_profile", None)
        with self.assertRaises(SAMUserBrokerError):
            _ = broker.manifest

    def test_get_failures(self):
        """A user profile without a user, or a user that can't be serialized, fails the get."""
        broker = self.broker
        module = "smarter.apps.core.identity.manifest.brokers.user.commands"
        with patch(f"{module}.UserProfile.objects.filter", return_value=[MagicMock(cached_user="not a user")]):
            with self.assertRaises(SAMUserBrokerError):
                broker.get(self.request)
        with (
            patch(f"{module}.UserProfile.objects.filter", return_value=[MagicMock(cached_user=self.admin_user)]),
            patch(f"{module}.UserSerializer", side_effect=[MagicMock(), RuntimeError("bad")]),
            patch.object(SAMUserBroker, "get_model_titles", return_value=[]),
        ):
            with self.assertRaises(SAMUserBrokerError):
                broker.get(self.request)

    def test_describe_failures(self):
        """An unknown user, a user of another account, or a manifest that can't be dumped fails the describe."""
        broker = self.broker
        self.assertIsInstance(broker.manifest, SAMUser)
        self.patch_property("brokered_user", MagicMock())
        with patch.object(SAMUserBroker, "username", new_callable=PropertyMock, return_value="no_such_user"):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
        with (
            patch.object(User.objects, "get", return_value=self.admin_user),
            patch(
                "smarter.apps.core.identity.manifest.brokers.user.commands.UserProfile.get_cached_object",
                side_effect=UserProfile.DoesNotExist,
            ),
        ):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
        with (
            patch.object(User.objects, "get", return_value=self.admin_user),
            patch("smarter.apps.core.identity.manifest.brokers.user.commands.UserProfile.get_cached_object"),
            patch.object(SAMUser, "model_dump", side_effect=RuntimeError("bad manifest")),
        ):
            with self.assertRaises(SAMUserBrokerError):
                broker.describe(self.request)

    def test_delete_guards_and_failure(self):
        broker = self.broker
        self.patch_property("brokered_user", MagicMock())
        with patch.object(SAMUserBroker, "params", new_callable=PropertyMock, return_value="not a dict"):
            with self.assertRaises(SAMBrokerNotImplementedError):
                broker.delete(self.request)
        user = MagicMock()
        user.delete.side_effect = RuntimeError("database down")
        with (
            patch.object(SAMUserBroker, "params", new_callable=PropertyMock, return_value={"username": "someone"}),
            patch.object(User.objects, "get", return_value=user),
            patch.object(SAMUserBroker, "verify_no_dependencies"),
        ):
            with self.assertRaises(SAMUserBrokerError):
                broker.delete(self.request)
