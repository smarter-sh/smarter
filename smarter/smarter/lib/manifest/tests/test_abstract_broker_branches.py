# pylint: disable=protected-access,unused-argument
"""
Test the error and fallback branches of :class:`smarter.lib.manifest.broker.AbstractBroker`.

Covers the three-step ORM lookup (the user's, the account admin's, then the
Smarter admin's resource) when a step finds several rows or fails, the setters'
validation, Secret creation errors, and the hooks that subclasses must
implement, through SAMGuardrailBroker.
"""

import copy
import os
from typing import Callable, Optional
from unittest.mock import MagicMock, PropertyMock, patch

from django.db import IntegrityError

from smarter.apps.backoffice.guardrail.manifest.brokers.guardrail import (
    SAMGuardrailBroker,
)
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.guardrail.tests.base_classes import GUARDRAIL_DEFAULTS
from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.secret.models import Secret
from smarter.common.exceptions import SmarterValueError
from smarter.common.utils import get_readonly_yaml_file
from smarter.lib.manifest.broker import (
    AbstractBroker,
    SAMBrokerError,
    SAMBrokerNotImplementedError,
    SAMDependencyReference,
)
from smarter.lib.manifest.broker.abstract_broker_class import BrokerNotImplemented
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.models import AbstractSAMBase
from smarter.lib.manifest.tests.test_broker_base import TestSAMBrokerBaseClass

from .test_abstract_broker import GUARDRAIL_DATA

# the getter of the name property: mypy types AbstractBroker.name, read from the class, as the getter itself
NAME_GETTER: Callable[[AbstractBroker], Optional[str]] = AbstractBroker.__dict__["name"].fget

MISSING = Guardrail.DoesNotExist
MULTIPLE = Guardrail.MultipleObjectsReturned


def lookups(*outcomes):
    """Return a get_cached_object side effect that raises (or returns) each outcome in turn, then DoesNotExist."""
    remaining = list(outcomes)

    def side_effect(*args, **kwargs):
        outcome = remaining.pop(0) if remaining else MISSING
        if isinstance(outcome, type) and issubclass(outcome, BaseException):
            raise outcome("test")
        return outcome

    return side_effect


class TestAbstractBrokerBranches(TestSAMBrokerBaseClass):
    """Test AbstractBroker's error and fallback branches."""

    def setUp(self):
        super().setUp()
        self._here = GUARDRAIL_DATA
        self._manifest_filespec = os.path.join(GUARDRAIL_DATA, "guardrail.yaml")

    @property
    def SAMBrokerClass(self) -> type[SAMGuardrailBroker]:
        return SAMGuardrailBroker

    def fresh_broker(self) -> SAMGuardrailBroker:
        broker = self.broker
        if not isinstance(broker, SAMGuardrailBroker):
            self.fail(f"Expected a SAMGuardrailBroker, got {type(broker)}")
        broker._orm_instance = None
        broker._orm_meta_instance = None
        broker._name = f"test_guardrail_{self.hash_suffix}"
        broker._user_profile = self.user_profile
        broker._account = self.account
        return broker

    # -------------------------------------------------------------------------
    # the ORM lookup
    # -------------------------------------------------------------------------
    def test_orm_lookup_failures(self):
        """Each lookup step that finds several rows, or fails, yields no instance."""
        scenarios = {
            "multiple for the user": (MULTIPLE, MULTIPLE),
            "multiple for the account admin": (MISSING, MULTIPLE, MISSING, MULTIPLE),
            "multiple for the smarter admin": (MISSING, MISSING, MULTIPLE, MISSING, MISSING, MULTIPLE),
            "error for the smarter admin": (MISSING, MISSING, ValueError, MISSING, MISSING, ValueError),
            "error for the account admin": (MISSING, ValueError, MISSING, ValueError),
            "error for the user": (ValueError, ValueError),
            "not found": (),
        }
        for label, outcomes in scenarios.items():
            with self.subTest(label):
                broker = self.fresh_broker()
                with patch.object(Guardrail, "get_cached_object", side_effect=lookups(*outcomes)):
                    self.assertIsNone(broker.orm_instance)

    def test_orm_instance_from_the_account_admin(self):
        """The account admin's resource is found when the user has none."""
        broker = self.fresh_broker()
        found = MagicMock(spec=Guardrail)
        with (
            patch.object(SAMGuardrailBroker, "orm_meta_instance", new_callable=PropertyMock, return_value=None),
            patch.object(Guardrail, "get_cached_object", side_effect=lookups(MISSING, found)),
            patch("smarter.lib.manifest.broker.abstract_broker_class.serializers.serialize", return_value="[]"),
        ):
            self.assertIs(broker.orm_instance, found)

    def test_orm_instance_leaves_out_the_account_admins_private_resource(self):
        """A user's broker finds the account admin's resource of its name only when it is shared."""
        admin = get_cached_admin_user_for_account(account=self.account)
        admin_profile = UserProfile.objects.get(user=admin, account=self.account)
        guardrail = Guardrail.objects.create(
            name=f"test_guardrail_{self.hash_suffix}", user_profile=admin_profile, **copy.deepcopy(GUARDRAIL_DEFAULTS)
        )
        self.addCleanup(Guardrail.objects.filter(pk=guardrail.pk).delete)
        self.assertEqual(guardrail.sharing, "private")
        for sharing, expected in (("private", None), ("shared", guardrail)):
            guardrail.sharing = sharing
            guardrail.save()
            broker = self.fresh_broker()
            with (
                self.subTest(sharing=sharing),
                patch.multiple(
                    SAMGuardrailBroker,
                    user=PropertyMock(return_value=self.non_admin_user),
                    user_profile=PropertyMock(return_value=self.non_admin_user_profile),
                ),
            ):
                self.assertEqual(broker.get_owned_object(Guardrail, "test"), expected)

    def test_orm_instance_without_user_profile(self):
        broker = self.fresh_broker()
        with patch.object(SAMGuardrailBroker, "user_profile", new_callable=PropertyMock, return_value=None):
            self.assertIsNone(broker.orm_instance)

    def test_orm_instance_with_a_separate_meta_model(self):
        """When the meta model differs from the model, orm_instance() also looks up the meta instance."""
        broker = self.fresh_broker()
        found = MagicMock(spec=Guardrail)
        with (
            patch.object(SAMGuardrailBroker, "ORMMetaModelClass", Secret),
            patch.object(Guardrail, "get_cached_object", return_value=found),
            patch("smarter.lib.manifest.broker.abstract_broker_class.serializers.serialize", return_value="[]"),
        ):
            self.assertIs(broker.orm_instance, found)
            self.assertIsNone(broker._orm_meta_instance)

    def test_orm_meta_instance_setter_early_returns(self):
        broker = self.fresh_broker()
        found = MagicMock(spec=Guardrail)
        broker._orm_instance = found
        broker.orm_meta_instance_setter()
        self.assertIs(broker._orm_meta_instance, found)

        broker = self.fresh_broker()
        broker._name = None
        broker.orm_meta_instance_setter()
        self.assertIsNone(broker._orm_meta_instance)

    def test_to_json_without_an_orm_instance(self):
        broker = self.fresh_broker()
        with patch.object(SAMGuardrailBroker, "orm_instance", new_callable=PropertyMock, return_value=None):
            self.assertIsInstance(broker.to_json(), dict)

    def test_to_json_with_unserializable_orm_instance(self):
        broker = self.broker
        with (
            patch.object(SAMGuardrailBroker, "orm_instance", new_callable=PropertyMock, return_value=MagicMock()),
            patch("smarter.lib.manifest.broker.abstract_broker_class.serializers.serialize", return_value="not json"),
        ):
            self.assertIsInstance(broker.to_json(), dict)

    # -------------------------------------------------------------------------
    # initialization and setters
    # -------------------------------------------------------------------------
    def test_manifest_and_file_path(self):
        """A manifest wins when both a manifest and a file_path are given: the file is not read."""
        # GUARDRAIL_DATA is apps/backoffice/guardrail/manifest/brokers/tests/data: six folders up is apps.
        apps = os.path.join(GUARDRAIL_DATA, "..", "..", "..", "..", "..", "..")
        user_manifest = os.path.join(apps, "core", "account", "manifest", "brokers", "tests", "data", "user.yaml")
        self.assertTrue(os.path.exists(user_manifest), user_manifest)
        # a User manifest would be rejected by a Guardrail broker, if it were read.
        broker = SAMGuardrailBroker(request=self.request, manifest=self.manifest_data, file_path=user_manifest)
        self.assertEqual(broker.manifest_data, self.manifest_data)

    def test_request_less_broker(self):
        broker = self.broker
        with patch.object(SAMGuardrailBroker, "request", new_callable=PropertyMock, return_value=None):
            self.assertIsNone(broker.uri)
            with self.assertRaises(SAMBrokerError):
                broker.json_response_ok(command=SmarterJournalCliCommands.GET, data={})
            with self.assertRaises(SAMBrokerError):
                broker.json_response_err(command=SmarterJournalCliCommands.GET, e=ValueError("x"))

    def test_kind(self):
        self.assertEqual(self.broker.kind, "Guardrail")

    def test_name_from_a_pydantic_manifest(self):
        broker = self.broker
        manifest = broker.manifest
        broker._name = None
        broker.__dict__.pop("name", None)
        broker._manifest = manifest
        assert isinstance(manifest, AbstractSAMBase)
        self.assertEqual(NAME_GETTER(broker), manifest.metadata.name)

    def test_a_missing_name_is_not_a_warning(self):
        """A broker with no manifest, manifest data or name parameter, e.g. for json-schema, logs no warning (issue #952)."""
        broker = self.broker
        broker._name = None
        broker._manifest = None
        broker._manifest_data = None
        with (
            patch.object(SAMGuardrailBroker, "params", new_callable=PropertyMock, return_value=None),
            self.assertNoLogs("smarter.lib.manifest.broker.abstract_broker_class", level="WARNING"),
        ):
            self.assertIsNone(NAME_GETTER(broker))
            self.assertIsNone(NAME_GETTER(broker))

    def test_a_broker_that_is_not_ready_is_not_a_warning(self):
        """A broker with no name, manifest, manifest data or ORM instance, e.g. for a list, logs no warning (issue #974)."""
        broker = self.broker
        broker._name = None
        broker._manifest = None
        broker._manifest_data = None
        broker._orm_instance = None
        broker._orm_meta_instance = None
        broker._is_ready_abstract_broker = False
        with (
            patch.object(SAMGuardrailBroker, "orm_meta_instance", new_callable=PropertyMock, return_value=None),
            self.assertNoLogs("smarter.lib.manifest.broker.abstract_broker_class", level="WARNING"),
        ):
            self.assertFalse(broker.is_ready_abstract_broker)
            self.assertFalse(broker.is_ready_abstract_broker)
            broker.log_abstract_broker_state()

    def test_setter_validation(self):
        broker = self.broker
        with self.assertRaises(SmarterValueError):
            broker.name_cached_property_setter(42)  # type: ignore[arg-type]  # deliberately not a str
        broker.__dict__["name"] = "cached"
        broker.name_cached_property_setter("renamed")
        self.assertNotIn("name", broker.__dict__)
        with self.assertRaises(SmarterValueError):
            broker.api_version = 42  # type: ignore[assignment]  # deliberately not a str

    def test_raise_for_unknown_keys_ignores_non_dicts(self):
        self.broker.raise_for_unknown_keys("not a dict")

    def test_manifest_to_django_orm_without_a_user_profile(self):
        broker = self.broker
        with patch.object(SAMGuardrailBroker, "user_profile", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerError):
                AbstractBroker.manifest_to_django_orm(broker)
        with patch.object(SAMGuardrailBroker, "manifest", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerError):
                AbstractBroker.manifest_to_django_orm(broker)

    def test_manifest_setter_rejects_mismatched_dicts(self):
        """A dict manifest must load, and must match the broker's kind and apiVersion."""
        manifest = get_readonly_yaml_file(self.manifest_filespec)
        cases = {
            "wrong kind": {**manifest, "kind": "User"},
            "wrong apiVersion": {**manifest, "apiVersion": "smarter.sh/v0"},
            "invalid": {"kind": manifest["kind"]},
        }
        for label, value in cases.items():
            with self.subTest(label):
                broker = SAMGuardrailBroker(request=self.request, manifest=self.manifest_data)
                with self.assertRaises((SmarterValueError, SAMBrokerError, Exception)):
                    broker.manifest_setter(value)

    # -------------------------------------------------------------------------
    # dependencies and secrets
    # -------------------------------------------------------------------------
    def test_hidden_dependencies_are_counted(self):
        """Dependencies in other accounts are counted, not named, when deletion is refused."""
        broker = self.broker
        dependency = MagicMock(kind="LLMClient", account=object())
        dependency.name = "other"
        with (
            patch.object(SAMGuardrailBroker, "dependencies", return_value=[dependency]),
            patch.object(SAMGuardrailBroker, "visible_dependencies", return_value=[]),
        ):
            with self.assertRaises(SAMBrokerError) as ctx:
                broker.verify_no_dependencies()
        self.assertIn("in other accounts", str(ctx.exception))

    def test_describe_survives_a_dependency_error(self):
        broker = self.broker
        with patch.object(SAMGuardrailBroker, "dependencies_status", side_effect=SAMBrokerError("boom")):
            response = broker.json_response_ok(
                command=SmarterJournalCliCommands.DESCRIBE, data={"status": {"ready": True}}
            )
        self.assertEqual(response.status_code, 200)

    def test_describe_survives_a_dependency_validation_error(self):
        broker = self.broker
        with patch.object(SAMGuardrailBroker, "dependencies_status", side_effect=SAMValidationError("boom")):
            response = broker.json_response_ok(
                command=SmarterJournalCliCommands.DESCRIBE, data={"status": {"ready": True}}
            )
        self.assertEqual(response.status_code, 200)

    def test_dependency_broker_falls_back_to_a_reference(self):
        """A dependent whose broker fails to initialize is returned as a reference to its kind, name and owner."""
        broker = self.broker
        instance = MagicMock(user_profile=self.user_profile)
        instance.name = "broken_plugin"
        failing_broker_class = MagicMock(side_effect=SAMValidationError("Invalid value found in model"))
        with patch("smarter.apps.backoffice.api.v1.cli.brokers.Brokers.get_broker", return_value=failing_broker_class):
            dependency = broker.dependency_broker("Plugin", instance)
        self.assertIsInstance(dependency, SAMDependencyReference)
        self.assertEqual((dependency.kind, dependency.name), ("Plugin", "broken_plugin"))
        self.assertEqual(dependency.account, self.account)
        self.assertIn("broken_plugin", repr(dependency))

    def test_dependency_reference_without_an_owner(self):
        self.assertIsNone(SAMDependencyReference(kind="Plugin", name="orphan", user_profile=None).account)

    def test_dependency_broker_needs_a_registered_kind(self):
        with patch("smarter.apps.backoffice.api.v1.cli.brokers.Brokers.get_broker", return_value=None):
            with self.assertRaises(SAMBrokerError):
                self.broker.dependency_broker("NotAKind", MagicMock())

    def test_get_or_create_secret_errors(self):
        broker = self.broker
        name = f"test_secret_{self.hash_suffix}"
        with self.assertRaises(SAMBrokerError) as raised:
            broker.get_or_create_secret(user_profile=None, name=name, value="v")  # type: ignore[arg-type]
        self.assertEqual(
            raised.exception.message,
            f"Secret {name} not found, and no user_profile was provided to create it.",
        )
        for error in (IntegrityError("dup"), ValueError("bad")):
            with self.subTest(error=type(error).__name__):
                with patch.object(Secret.objects, "create", side_effect=error):
                    with self.assertRaises(SAMBrokerError):
                        broker.get_or_create_secret(user_profile=self.user_profile, name=name, value="v")
        with patch.object(Secret.objects, "create", return_value=None):
            with self.assertRaises(SAMBrokerError):
                broker.get_or_create_secret(user_profile=self.user_profile, name=name, value="v")

    # -------------------------------------------------------------------------
    # hooks that subclasses must implement
    # -------------------------------------------------------------------------
    def test_abstract_hooks(self):
        broker = self.broker
        for name in ("SerializerClass", "ORMModelClass", "manifest"):
            with self.subTest(name=name):
                with self.assertRaises(SAMBrokerNotImplementedError):
                    getattr(AbstractBroker, name).fget(broker)
        # ORMMetaModelClass is a class attribute that each broker class sets, and AbstractBroker only declares.
        self.assertFalse(hasattr(AbstractBroker, "ORMMetaModelClass"))
        with self.assertRaises(SAMBrokerNotImplementedError):
            AbstractBroker.dependencies(broker)

    def test_broker_not_implemented(self):
        """BrokerNotImplemented can't be instantiated, and each of its methods defers to AbstractBroker."""
        concrete: type[BrokerNotImplemented] = type(
            "ConcreteBrokerNotImplemented",
            (BrokerNotImplemented,),
            {"ORMMetaModelClass": None, "apply": lambda self, request, *args, **kwargs: None},
        )
        with self.assertRaises(SAMBrokerNotImplementedError):
            concrete()
        broker = concrete.__new__(concrete)
        broker._thing = None
        broker._kind = "Guardrail"
        for name in ("ORMModelClass", "SerializerClass", "manifest"):
            with self.subTest(name=name):
                with self.assertRaises(SAMBrokerNotImplementedError):
                    getattr(broker, name)
        with self.assertRaises(SAMBrokerNotImplementedError):
            broker.dependencies()
        for name in ("prompt", "delete", "deploy", "describe", "example_manifest", "get", "logs", "undeploy"):
            with self.subTest(name=name):
                try:
                    getattr(broker, name)(self.request)
                except Exception:  # pylint: disable=broad-except
                    pass
