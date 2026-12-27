# pylint: disable=wrong-import-position
"""Test :mod:`smarter.apps.core.identity.manifest.brokers.user`, the broker of User manifests."""

import datetime
import os
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from taggit.managers import TaggableManager

from smarter.apps.core.account.models import User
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
    Test SAMUserBroker's initialization, properties and commands.

    A User is someone who can sign in to Smarter. A User manifest describes one person, but is saved in two places: its
    ``spec.config``, such as the email address, on the User, and its metadata, such as the tags, on the UserProfile,
    which is the person's membership of an account. ``deploy()`` and ``undeploy()`` activate and deactivate the user.

    Each test has its own broker, which is initialized from ``data/user.yaml`` and authenticated with a superuser's API
    key. The database is real, and only the ``broker_ready`` signal is patched. The rules about who may change a user
    are tested in ``test_user_broker_permissions``.
    """

    def setUp(self):
        """Configure the base class with the broker's class and the test manifest, and require that it is ready."""
        super().setUp()
        self._broker_class = SAMUserBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("user.yaml")

        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.setUp() not in a ready state")

    @property
    def ready(self) -> bool:
        """Return True if the base class is ready, after asserting the types of the manifest and the request."""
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
        """Return the class of the broker under test."""
        return SAMUserBroker

    @property
    def broker(self) -> SAMUserBroker:
        return super().broker  # type: ignore[return-value]

    @property
    def kwargs(self) -> SmarterDictType:
        """Return the keyword arguments of the broker's commands: the name in the manifest's metadata."""
        if not self.ready:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before ready state")
        manifest = self.broker.manifest
        if manifest is None:
            raise RuntimeError(f"{self.formatted_class_name}.kwargs accessed before the broker has a manifest")
        return {
            SAMMetadataKeys.NAME.value: manifest.metadata.name,
        }

    def test_ready_sends_broker_ready_once(self):
        """The broker sends the ``broker_ready`` signal the first time that it is ready, and not again."""
        with patch("smarter.apps.core.identity.manifest.brokers.user.identity.broker_ready") as broker_ready:
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            self.assertTrue(broker.ready)
            self.assertTrue(broker.ready)
        broker_ready.send.assert_called_once_with(sender=type(broker), broker=broker)

    def test_setup(self):
        """The manifest, request and users are ready, and a broker is created from them."""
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
        """A broker with a valid manifest is valid."""
        self.assertTrue(self.broker.is_valid)

    def test_broker_initialization(self):
        """A new broker has the User kind and ORM model."""
        broker: SAMUserBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMUserBroker)
        self.assertEqual(broker.kind, "User")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "User")

    def test_account_contact_property(self):
        """A new broker has no account contact and no profile, and reading the contact doesn't raise."""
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
        """A broker created from a request and a manifest dict is ready."""
        broker: SAMUserBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMUserBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """``to_json()`` returns a dict that serializes to JSON."""
        # ensure that the broker to_json() method returns
        # JSON serializable output.
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """A broker is created from another broker's manifest model."""
        # ensure that the broker manifest property can correctly
        # initialize the same broker class.
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMUserBroker)

    def test_manifest_model_initialization(self):
        """The manifest model is rebuilt from its own dump."""
        # verify that the manifest property
        # can correctly initialize a SAMUser Pydantic model.
        manifest = self.broker.manifest
        assert manifest is not None
        sam_user = SAMUser(**manifest.model_dump())
        self.assertIsInstance(sam_user, SAMUser)

    def test_username_property(self):
        """The username is that of the brokered user, who is looked up by the manifest's name if none is set."""

        self.broker.brokered_user = None
        # this will reinitialize from either the manifest or the ORM object
        self.assertIsNotNone(self.broker.username)

        self.broker.brokered_user = self.admin_user
        self.assertEqual(self.broker.username, getattr(self.admin_user, "username", None))

    def test_formatted_class_name(self):
        """The formatted class name includes SAMUserBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMUserBroker", name)

    def test_kind_property(self):
        """The broker's kind is User."""
        self.assertEqual(self.broker.kind, "User")

    def test_manifest_property(self):
        """Reading the manifest doesn't raise."""
        # Should not raise, may return None if not all required fields are set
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
        """``example_manifest()`` returns placeholder values, whose email address belongs to no user."""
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
        """``get()`` returns a list of users, with its titles and items, in a journaled response."""
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_apply(self):
        """``apply()`` saves the manifest's config on the User, and its metadata on the UserProfile."""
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
        """``describe()`` succeeds with a journaled response."""
        response = self.broker.describe(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Describe response: %s", response.content.decode())

    def test_delete(self):
        """A placeholder without assertions: ``delete()`` is not tested here."""

    def test_deploy(self):
        """``deploy()`` succeeds with a journaled response."""
        response = self.broker.deploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Deploy response: %s", response.content.decode())

    def test_undeploy(self):
        """``undeploy()`` succeeds with a journaled response."""
        response = self.broker.undeploy(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

        logger.info("Undeploy response: %s", response.content.decode())

    def test_chat_not_implemented(self):
        """A user can't be prompted: ``prompt()`` is not implemented."""

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_delete_user_not_found(self):
        """``delete()`` raises SAMBrokerNotFoundError when no user has the name."""
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        broker = self.SAMBrokerClass(self.request, name="nonexistent-user")
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.delete(self.request)

    def test_describe_user_not_found(self):
        """Always skipped: the fixtures supply a manifest, so a missing user cannot be reproduced."""
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        self._broker = self.SAMBrokerClass(self.request)
        # with self.assertRaises(SAMBrokerNotFoundError):
        #     self.broker.describe(self.request, {"name": "nonexistent-user"})
        self.skipTest(
            "Skipping test_describe_user_not_found bc setupClass and setUp always find a way to get the manifest loaded."
        )

    def test_logs_returns_ok(self):
        """``logs()`` succeeds with a journaled response."""
        response = self.broker.logs(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)


class TestSmarterUserBrokerBranches(TestSAMBrokerBaseClass):
    """
    Test how SAMUserBroker behaves without a name, a manifest or a profile, and when an operation raises.

    The broker looks up a user by name on the whole platform, but describes only a user of the requester's account. A
    missing name, an unknown username and a user of another account are therefore separate cases. Without a manifest in
    the request, the broker builds one from the user and their profile, so a user without a profile is an error. Any
    other failure, such as a user who can't be deleted, is raised as SAMUserBrokerError.

    The broker is initialized as in :class:`TestSmarterUserBroker`. The tests replace its properties with
    :meth:`patch_property` or a patch of their own, and patch lookups and serializers to return a mock or raise an
    exception.
    """

    def setUp(self):
        super().setUp()
        self._broker_class = SAMUserBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("user.yaml")

    @property
    def broker(self) -> SAMUserBroker:
        return super().broker  # type: ignore[return-value]

    def patch_property(self, name: str, value) -> None:
        """
        Replace a property of SAMUserBroker until the end of the test.

        :param name: The property's name.
        :param value: The value that the property returns.
        """
        patcher = patch.object(SAMUserBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMUserBrokerError(message="x", thing="User")
        self.assertEqual(error.get_formatted_err_message, "Smarter API User Manifest Broker Error")

    def test_brokered_user_lookups(self):
        """Without a name, the broker has no user, profile or contact, and an unknown name finds no user."""
        broker = self.broker
        broker._brokered_user = None
        broker._brokered_user_profile = None
        broker._name = None
        self.patch_property("name", None)
        self.assertIsNone(broker.brokered_user)
        self.assertIsNone(broker.brokered_user_profile)
        self.assertIsNone(broker.account_contact)

        patch.stopall()
        broker._manifest = None
        broker._manifest_data = None
        broker._name = "no_such_user"
        self.assertIsNone(broker.brokered_user)

    def test_orm_meta_instance_setter(self):
        """The ORM instance is reused, and a user who is missing or can't be read leaves no ORM meta instance."""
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
        """``get()`` fails if a profile's user isn't a User, or if the user can't be serialized."""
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
        """``describe()`` fails for an unknown user, a user of another account, and an unserializable manifest."""
        broker = self.broker
        self.assertIsInstance(broker.manifest, SAMUser)
        self.patch_property("brokered_user", MagicMock())
        with patch.object(SAMUserBroker, "username", new_callable=PropertyMock, return_value="no_such_user"):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
        with (
            patch.object(User.objects, "get", return_value=self.admin_user),
            patch.object(SAMUserBroker, "brokered_user_profile", new_callable=PropertyMock, return_value=None),
        ):
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
        with (
            patch.object(User.objects, "get", return_value=self.admin_user),
            patch.object(
                SAMUserBroker, "brokered_user_profile", new_callable=PropertyMock, return_value=self.user_profile
            ),
            patch.object(SAMUser, "model_dump", side_effect=RuntimeError("bad manifest")),
        ):
            with self.assertRaises(SAMUserBrokerError):
                broker.describe(self.request)

    def test_delete_failure(self):
        """A user who can't be deleted is a SAMUserBrokerError."""
        broker = self.broker
        user = MagicMock()
        user.delete.side_effect = RuntimeError("database down")
        self.patch_property("brokered_user", user)
        with patch.object(SAMUserBroker, "verify_no_dependencies"):
            with self.assertRaises(SAMUserBrokerError):
                broker.delete(self.request)

    def test_lookup_username(self):
        """A manifest's user is found by its username, and a command's by its name."""
        broker = self.broker
        broker._manifest = None
        broker._manifest_data = {"metadata": {"name": "a_name", "username": "a_username"}}
        broker._name = "a_name"
        self.assertEqual(broker.lookup_username, "a_username")
        broker._manifest_data = {"metadata": {"name": "a_name"}}
        self.assertEqual(broker.lookup_username, "a_name")
        broker._manifest_data = None
        self.assertEqual(broker.lookup_username, "a_name")
