# pylint: disable=wrong-import-position
"""Test :mod:`smarter.apps.core.identity.manifest.brokers.account`, the broker of Account manifests."""

import os
from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

from django.http import HttpRequest
from pydantic_core import ValidationError
from taggit.managers import TaggableManager, _TaggableManager

from smarter.apps.core.account.models import Account, User, UserProfile
from smarter.apps.core.identity.manifest.brokers.account import (
    SAMAccountBroker,
    SAMAccountBrokerError,
)
from smarter.apps.core.identity.manifest.models.account.metadata import (
    SAMAccountMetadata,
)
from smarter.apps.core.identity.manifest.models.account.model import SAMAccount
from smarter.apps.core.identity.manifest.models.account.spec import (
    SAMAccountSpec,
    SAMAccountSpecConfig,
)
from smarter.apps.core.journal.enum import SmarterJournalCliCommands
from smarter.apps.core.manifest.tests.test_broker_base import TestSAMBrokerBaseClass
from smarter.common.const import SMARTER_ACCOUNT_NUMBER
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerPermissionError,
)
from smarter.lib.manifest.enum import SAMMetadataKeys
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class TestSmarterAccountBroker(TestSAMBrokerBaseClass):
    """
    Test SAMAccountBroker's commands, and its rules for an account's number, locale and place in the account tree.

    An Account is a container for users who belong together, such as a company, a department or a class section. A
    superuser describes one in a manifest, and ``smarter apply`` creates or updates it. Other manifests refer to an
    account by its number, so a manifest may choose the number of a new account, but never change that of an existing
    one. Its ``parent`` and ``shareScope`` are such references: account numbers in the manifest, and accounts in the
    database.

    Each test has its own broker, which is initialized from ``data/account.yaml`` and authenticated with a superuser's
    API key. The database is real, and only the ``broker_ready`` signal is patched. Manifests are frozen, so
    :meth:`use_account_number` and :meth:`use_tree` replace the broker's manifest with a changed copy.
    """

    def setUp(self):
        """Configure the base class with the broker's class and the test manifest."""
        super().setUp()
        self._broker_class = SAMAccountBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("account.yaml")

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
    def SAMBrokerClass(self) -> type[SAMAccountBroker]:
        """Return the class of the broker under test."""
        return SAMAccountBroker

    @property
    def broker(self) -> SAMAccountBroker:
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

    def test_setup(self):
        """The manifest, request and users are ready, and a broker is created from them."""
        self.assertTrue(self.ready)
        self.assertIsNotNone(self.non_admin_user_profile, "Non-admin user profile not initialized in base class setup.")
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.manifest_data, dict)
        self.assertIsInstance(self.request, HttpRequest)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMAccountBroker)
        self._broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(self.broker, SAMAccountBroker)
        logger.info("SAMAccountBroker initialized successfully for testing.")

    def test_is_valid(self):
        """A broker with a valid manifest is valid."""
        self.assertTrue(self.broker.is_valid)

    def test_immutability(self):
        """The broker's kind and its manifest's fields can't be reassigned."""

        # each assignment below is to a read-only property or a frozen field, which the test proves is refused.
        with self.assertRaises(AttributeError):
            self.broker.kind = "NewKind"  # type: ignore[misc]

        manifest = self.broker.manifest
        assert manifest is not None
        with self.assertRaises(ValidationError):
            manifest.metadata.name = "NewManifestName"  # type: ignore[misc]

        with self.assertRaises(ValidationError):
            manifest.metadata.annotations = []  # type: ignore[misc,assignment]

        with self.assertRaises(ValidationError):
            manifest.metadata.tags = []  # type: ignore[misc]

        # test any field in spec.config
        with self.assertRaises(ValidationError):
            manifest.spec.config.companyName = "New Company Name"  # type: ignore[misc]

        # test any field in status
        if manifest.status:
            with self.assertRaises(ValidationError):
                manifest.status.adminAccount = None  # type: ignore[misc,assignment]

    def test_ready_sends_broker_ready_once(self):
        """The broker sends the ``broker_ready`` signal the first time that it is ready, and not again."""
        with patch("smarter.apps.core.identity.manifest.brokers.account.identity.broker_ready") as broker_ready:
            broker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
            self.assertTrue(broker.ready)
            self.assertTrue(broker.ready)
        broker_ready.send.assert_called_once_with(sender=type(broker), broker=broker)

    def test_ready(self):
        """The manifest, request and broker of the test are ready."""
        self.assertTrue(self.ready)

    def test_sam_broker_initialization(self):
        """The test manifest's sections are accepted by the SAMAccount model and its nested models."""
        # Verify that our SAM manifest is capable of initializing the SAM Model.
        manifest_metadata = self.manifest_data["metadata"]
        assert manifest_metadata is not None
        metadata = {**manifest_metadata}
        manifest_spec = self.manifest_data["spec"]
        assert manifest_spec is not None
        logger.info("loading manifest spec: %s", manifest_spec)
        spec = {
            "config": SAMAccountSpecConfig(**manifest_spec["config"]),
        }
        SAMAccount(
            apiVersion=self.manifest_data["apiVersion"],
            kind=self.manifest_data["kind"],
            metadata=SAMAccountMetadata(**metadata),
            spec=SAMAccountSpec(**spec),
        )

    def test_broker_initialization(self):
        """A new broker has the Account kind and ORM model."""
        broker: SAMAccountBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMAccountBroker)
        self.assertEqual(broker.kind, "Account")
        self.assertIsNotNone(broker.ORMModelClass)
        self.assertEqual(broker.ORMModelClass.__name__, "Account")

    def test_initialization_from_class(self):
        """A broker created from a request and a manifest dict is ready."""
        broker: SAMAccountBroker = self.SAMBrokerClass(self.request, manifest=self.manifest_data)
        self.assertIsInstance(broker, SAMAccountBroker)
        self.assertTrue(broker.ready)

    def test_to_json(self):
        """``to_json()`` returns a dict that serializes to JSON."""
        d = json.loads(json.dumps(self.broker.to_json()))
        self.assertIsInstance(d, dict)

    def test_manifest_initialization(self):
        """A broker is created from another broker's manifest model."""
        broker = self.SAMBrokerClass(self.request, self.broker.manifest)
        self.assertIsInstance(broker, SAMAccountBroker)

    def test_manifest_model_initialization(self):
        """The manifest model is rebuilt from its own dump."""
        manifest = self.broker.manifest
        assert manifest is not None
        sam_account = SAMAccount(**manifest.model_dump())
        self.assertIsInstance(sam_account, SAMAccount)

    def test_formatted_class_name(self):
        """The formatted class name includes SAMAccountBroker."""
        name = self.broker.formatted_class_name
        self.assertIsInstance(name, str)
        self.assertIn("SAMAccountBroker", name)

    def test_kind_property(self):
        """The broker's kind is Account."""
        self.assertEqual(self.broker.kind, "Account")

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
        """``example_manifest()`` returns a manifest with all of its required sections, in a journaled response."""
        response = self.broker.example_manifest(self.request)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_example_manifest(response)
        self.assertTrue(is_valid_response)

    def test_get(self):
        """``get()`` returns a list of accounts, with its titles and items, in a journaled response."""
        response = self.broker.get(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_get(response)
        self.assertTrue(is_valid_response)

    def test_get_items_have_the_name_describe_looks_up(self):
        """Each item of ``get()`` has the account's name, by which the other commands find the account (#1160)."""
        kwargs = {"name": self.account.name}
        response = self.broker.get(self.request, **kwargs)
        self.assertTrue(self.validate_get(response))

        response_json = json.loads(response.content.decode("utf-8"))
        data = response_json["data"]["data"]
        items = data["items"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["name"], self.account.name)
        self.assertEqual(item["accountNumber"], self.account.account_number)

        title_names = []
        for title in data["titles"]:
            title_names.append(title["name"])
        self.assertEqual(title_names[0], "name")
        self.assertIn("accountNumber", title_names)

    def test_apply(self):
        """``apply()`` saves the manifest's name, tags, annotations and company details on the Account."""
        # apply() creates the manifest's Account, and UserProfile.admin_for_account() then adds
        # the platform admin to it. Delete both, or the admin user is left with a second account.
        manifest = self.broker.manifest
        assert manifest is not None
        account_name = manifest.metadata.name
        if not Account.objects.filter(name=account_name).exists():

            def delete_applied_account():
                for account in Account.objects.filter(name=account_name):
                    UserProfile.objects.filter(account=account).delete()
                    account.delete()

            self.addCleanup(delete_applied_account)

        response = self.broker.apply(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)
        is_valid_response = self.validate_apply(response)
        self.assertTrue(is_valid_response)
        account = self.broker.brokered_account
        assert account is not None

        # manifest.metadata.tags is a list of strings.
        # verify that account.tags (TaggableManager) contains the same tags.
        manifest_tags = set(manifest.metadata.tags or [])
        django_orm_tags = None
        if isinstance(account.tags, (TaggableManager, _TaggableManager)):
            django_orm_tags = set(account.tags_list) if account.tags else set()
        elif isinstance(account.tags, set):
            django_orm_tags = account.tags
        else:
            self.fail(f"account.tags is of unexpected type: {type(account.tags)}")
        self.assertEqual(manifest_tags, django_orm_tags)

        # manifest.metadata.annotations is a map of keys to string values.
        # verify that account.annotations holds the same annotations.
        def sort_annotations(annotations):
            return dict(sorted((annotations or {}).items()))

        manifest_annotations = json.dumps(sort_annotations(manifest.metadata.annotations or []))
        account_annotations = json.dumps(sort_annotations(account.annotations or []))
        self.assertEqual(
            manifest_annotations,
            account_annotations,
            f"Account annotations do not match manifest annotations. manifest: {manifest_annotations}, account: {account_annotations}",
        )

        self.assertEqual(
            manifest.metadata.name,
            account.name,
            f"Account name does not match manifest name. manifest: {manifest.metadata.name}, account: {account.name}",
        )
        self.assertEqual(
            manifest.spec.config.companyName,
            account.company_name,
            f"Account company_name does not match manifest companyName. manifest: {manifest.spec.config.companyName}, account: {account.company_name}",
        )
        self.assertEqual(
            manifest.spec.config.address1 or "",
            account.address1 or "",
            f"Account address1 does not match manifest address1. manifest: {manifest.spec.config.address1}, account: {account.address1}",
        )
        self.assertEqual(
            manifest.spec.config.address2 or "",
            account.address2 or "",
            f"Account address2 does not match manifest address2. manifest: {manifest.spec.config.address2}, account: {account.address2}",
        )
        self.assertEqual(
            manifest.spec.config.city or "",
            account.city or "",
            f"Account city does not match manifest city. manifest: {manifest.spec.config.city}, account: {account.city}",
        )
        self.assertEqual(
            manifest.spec.config.state or "",
            account.state or "",
            f"Account state does not match manifest state. manifest: {manifest.spec.config.state}, account: {account.state}",
        )
        self.assertEqual(
            manifest.spec.config.postalCode or "",
            account.postal_code or "",
            f"Account postal_code does not match manifest postalCode. manifest: {manifest.spec.config.postalCode}, account: {account.postal_code}",
        )
        self.assertEqual(
            manifest.spec.config.country or "",
            account.country or "",
            f"Account country does not match manifest country. manifest: {manifest.spec.config.country}, account: {account.country}",
        )
        self.assertEqual(
            manifest.spec.config.phoneNumber or "",
            account.phone_number or "",
            f"Account phone_number does not match manifest phoneNumber. manifest: {manifest.spec.config.phoneNumber}, account: {account.phone_number}",
        )
        self.assertEqual(
            manifest.spec.config.timezone or "",
            account.timezone or "",
            f"Account timezone does not match manifest timezone. manifest: {manifest.spec.config.timezone}, account: {account.timezone}",
        )
        self.assertEqual(
            manifest.spec.config.currency or "",
            account.currency or "",
            f"Account currency does not match manifest currency. manifest: {manifest.spec.config.currency}, account: {account.currency}",
        )
        self.assertEqual(
            manifest.spec.config.language or "",
            account.language or "",
            f"Account language does not match manifest language. manifest: {manifest.spec.config.language}, account: {account.language}",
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
        """An account can't be deployed: ``deploy()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.deploy(self.request, **self.kwargs)

    def test_undeploy(self):
        """An account can't be undeployed: ``undeploy()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.undeploy(self.request, **self.kwargs)

    def test_chat_not_implemented(self):
        """An account can't be prompted: ``prompt()`` is not implemented."""
        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.prompt(self.request, **self.kwargs)

    def test_delete_account_not_found(self):
        """``delete()`` is not implemented for an account, whether or not the account exists."""
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        self._broker = self.SAMBrokerClass(self.request)

        with self.assertRaises(SAMBrokerNotImplementedError):
            self.broker.delete(self.request, {"name": "nonexistent-account"})

    def test_describe_account_not_found(self):
        """Always skipped: the fixtures supply a manifest, so a missing account cannot be reproduced."""
        request = self.request
        # a request without a body, so that the broker has no manifest; HttpRequest types _body as bytes.
        request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        self._broker = self.SAMBrokerClass(request)
        # with self.assertRaises(SAMBrokerNotFoundError):
        #     self.broker.describe(request, {"name": "nonexistent-account"})
        self.skipTest(
            "Skipping test_describe_account_not_found bc of challenges with setupClass and setUp, that always find a way to get the manifest loaded."
        )

    def test_logs_returns_ok(self):
        """``logs()`` succeeds with a journaled response."""
        response = self.broker.logs(self.request, **self.kwargs)
        is_valid_response = self.validate_smarter_journaled_json_response_ok(response)
        self.assertTrue(is_valid_response)

    def account_config(self, **overrides) -> SAMAccountSpecConfig:
        """
        Validate the broker's Account config with some values replaced.

        :param overrides: The values to replace, by field name, e.g. ``timezone="Europe/Paris"``.
        :returns: The validated config.
        """
        manifest = self.broker.manifest
        assert manifest is not None
        data = {**manifest.spec.config.model_dump(), **overrides}
        return SAMAccountSpecConfig.model_validate(data)

    def test_invalid_locale_settings(self):
        """An invalid timezone, currency, language or country is refused, with a message that names the standard."""
        cases = (
            ("timezone", "Invalid/Timezone", "Invalid IANA timezone"),
            ("currency", "INVALID", "Invalid ISO 4217 currency code"),
            ("language", "xx-XX", "Invalid language code"),
            ("language", "en-XX", "Invalid BCP 47 language tag"),
            ("country", "XX", "Invalid ISO 3166 country code"),
        )
        for field, value, message in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(SmarterValueError, message):
                    self.account_config(**{field: value})

    def test_valid_locale_settings(self):
        """A valid timezone, currency, language and country are accepted as given."""
        config = self.account_config(timezone="Europe/Paris", currency="EUR", language="fr-FR", country="FRA")
        values = (config.timezone, config.currency, config.language, config.country)
        self.assertEqual(values, ("Europe/Paris", "EUR", "fr-FR", "FRA"))

    def test_account_tree_fields(self):
        """``parent`` and ``shareScope`` must be account numbers, and both may be omitted."""
        config = self.account_config(parent=SMARTER_ACCOUNT_NUMBER, shareScope=SMARTER_ACCOUNT_NUMBER)
        self.assertEqual((config.parent, config.shareScope), (SMARTER_ACCOUNT_NUMBER, SMARTER_ACCOUNT_NUMBER))
        config = self.account_config()
        self.assertIsNone(config.parent)
        self.assertTrue(config.useSharedResources)
        self.assertFalse(config.hasStudents)
        for field in ("parent", "shareScope"):
            with self.subTest(field=field):
                with self.assertRaisesRegex(SmarterValueError, "Invalid account number"):
                    self.account_config(**{field: "not-an-account"})

    def test_manifest_to_django_orm_resolves_the_tree(self):
        """``parent`` and ``shareScope`` are converted from numbers to accounts, and an unknown number is refused."""
        self.broker.brokered_account = self.account
        self.use_tree(parent=SMARTER_ACCOUNT_NUMBER, shareScope=None, useSharedResources=False, hasStudents=True)
        data = self.broker.manifest_to_django_orm()
        self.assertEqual(data["parent"].account_number, SMARTER_ACCOUNT_NUMBER)
        self.assertIsNone(data["share_scope"])
        self.assertFalse(data["use_shared_resources"])
        self.assertTrue(data["has_students"])

        self.use_tree(parent="0000-0000-0001", shareScope=None)
        with self.assertRaisesRegex(SAMAccountBrokerError, "no account has the number 0000-0000-0001"):
            self.broker.manifest_to_django_orm()

    def test_cache_invalidations_add_no_member(self):
        """Invalidating the caches of an account without members does not add a member to it."""
        account = Account.objects.create(name=f"test_empty_{self.hash_suffix}", company_name="Empty")
        self.addCleanup(Account.objects.filter(pk=account.pk).delete)
        self.broker.brokered_account = account
        self.broker.cache_invalidations()
        self.assertFalse(UserProfile.objects.filter(account=account).exists())

    def use_account_number(self, account_number):
        """
        Replace the broker's manifest with a copy that has another ``metadata.accountNumber``.

        :param account_number: The account number, or None to omit it.
        """
        manifest = self.broker.manifest
        assert manifest is not None
        metadata = manifest.metadata.model_copy(update={"accountNumber": account_number})
        self.broker._manifest = manifest.model_copy(update={"metadata": metadata})  # pylint: disable=protected-access

    def test_new_account_gets_the_manifest_number(self):
        """A new account receives the manifest's ``accountNumber``, and keeps its default if the manifest has none."""
        self.use_account_number("2718-2818-9901")
        account = Account()
        self.broker.apply_account_number(account, SmarterJournalCliCommands.APPLY)
        self.assertEqual(account.account_number, "2718-2818-9901")

        self.use_account_number(None)
        unnumbered = Account()
        self.broker.apply_account_number(unnumbered, SmarterJournalCliCommands.APPLY)
        self.assertEqual(unnumbered.account_number, Account().account_number)

    def test_account_number_is_refused(self):
        """A number is refused if another account has it, or if it differs from the existing account's own."""
        self.use_account_number(self.account.account_number)
        with self.assertRaisesRegex(SAMAccountBrokerError, "Another account already has the number"):
            self.broker.apply_account_number(Account(), SmarterJournalCliCommands.APPLY)
        # the existing account itself, with its own number, is fine.
        self.broker.apply_account_number(self.account, SmarterJournalCliCommands.APPLY)

        self.use_account_number("2718-2818-9902")
        with self.assertRaisesRegex(SAMAccountBrokerError, "can't change"):
            self.broker.apply_account_number(self.account, SmarterJournalCliCommands.APPLY)

    def use_tree(self, **fields):
        """
        Replace the broker's manifest with a copy that has other values in ``spec.config``.

        :param fields: The values to replace, by field name, e.g. ``parent`` and ``shareScope``.
        """
        manifest = self.broker.manifest
        assert manifest is not None
        config = manifest.spec.config.model_copy(update=fields)
        spec = manifest.spec.model_copy(update={"config": config})
        self.broker._manifest = manifest.model_copy(update={"spec": spec})  # pylint: disable=protected-access

    def described_manifest(self, account: Account) -> SmarterDictType:
        """
        Return the manifest of an existing account, as ``describe()`` sends it.

        :param account: The account.
        :returns: The manifest's sections, by key.
        """
        self.request._body = None  # type: ignore[assignment]  # pylint: disable=protected-access
        broker = self.SAMBrokerClass(self.request, name=account.name)
        response = broker.describe(self.request)
        return json.loads(response.content.decode("utf-8"))["data"]

    def test_described_account_can_be_applied_again(self):
        """An account without an address is described with nulls, and applying the result changes no field."""
        account = Account.objects.create(
            name=f"test_described_{self.hash_suffix}",
            company_name="Described",
            description="Not the company name",
            timezone="America/Vancouver",
        )
        self.addCleanup(Account.objects.filter(pk=account.pk).delete)
        account.refresh_from_db()
        fields = [field.name for field in Account._meta.concrete_fields if field.name != "updated_at"]
        before = Account.objects.filter(pk=account.pk).values(*fields).get()

        manifest = self.described_manifest(account)
        for field in ("phoneNumber", "address1", "address2", "city", "state", "postalCode"):
            with self.subTest(field=field):
                self.assertIsNone(manifest["spec"]["config"][field])
        # an account without members has no administrator, and describing it creates none.
        self.assertIsNone(manifest["status"]["adminAccount"])
        self.assertFalse(UserProfile.objects.filter(account=account).exists())

        broker = self.SAMBrokerClass(self.request, manifest=manifest)
        self.assertEqual(broker.apply(self.request).status_code, HTTPStatus.OK)
        after = Account.objects.filter(pk=account.pk).values(*fields).get()
        self.assertEqual(before, after)

    def test_described_administrator(self):
        """``status.adminAccount`` is the username of the account's administrator."""
        manifest = self.described_manifest(self.account)
        self.assertEqual(manifest["status"]["adminAccount"], self.admin_user.username)

    def test_related_account_number(self):
        """An account's primary key is converted to its account number, and None to None."""
        root = Account.objects.get(account_number=SMARTER_ACCOUNT_NUMBER)
        self.assertEqual(SAMAccountBroker.related_account_number(root.pk), SMARTER_ACCOUNT_NUMBER)
        self.assertIsNone(SAMAccountBroker.related_account_number(None))


class TestSmarterAccountBrokerBranches(TestSAMBrokerBaseClass):
    """
    Test how SAMAccountBroker fails: without an account, a manifest or a superuser, or when an operation raises.

    Accounts belong to the whole platform, so only a superuser may list, apply or describe them. A broker whose name
    matches no account can still list the accounts, but has none to describe, and a broker without a manifest has
    nothing to apply. An unexpected error is reported to the client as a broker error, and a failed lookup is only
    logged.

    The broker is initialized as in :class:`TestSmarterAccountBroker`. The tests replace its properties with
    :meth:`patch_property` or a patch of their own, and patch lookups and serializers to raise an exception.
    """

    def setUp(self):
        super().setUp()
        self._broker_class = SAMAccountBroker
        self._here = os.path.abspath(os.path.dirname(__file__))
        self._manifest_filespec = self.get_data_full_filepath("account.yaml")

    @property
    def broker(self) -> SAMAccountBroker:
        return super().broker  # type: ignore[return-value]

    def patch_property(self, name: str, value) -> None:
        """
        Replace a property of SAMAccountBroker until the end of the test.

        :param name: The property's name.
        :param value: The value that the property returns.
        """
        patcher = patch.object(SAMAccountBroker, name, new_callable=PropertyMock, return_value=value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_error_message(self):
        error = SAMAccountBrokerError(message="x", thing="Account")
        self.assertEqual(error.get_formatted_err_message, "Smarter API Account Manifest Broker Error")

    def test_without_a_name(self):
        """Without a name, the broker has no account, and setting the ORM meta instance does not raise."""
        broker = self.broker
        broker._brokered_account = None
        broker._orm_instance = None
        self.patch_property("name", None)
        self.assertIsNone(broker.brokered_account)
        broker.orm_meta_instance_setter()

    def test_orm_meta_instance_setter(self):
        """The ORM instance is reused, and an account that is missing or can't be read leaves no ORM meta instance."""
        broker = self.broker
        orm_instance = MagicMock(spec=Account)
        broker._orm_instance = orm_instance
        broker.orm_meta_instance_setter()
        self.assertIs(broker._orm_meta_instance, orm_instance)

        broker._orm_instance = None
        self.patch_property("name", "no_such_account")
        for error in (Account.DoesNotExist, RuntimeError("database down")):
            with self.subTest(error=error), patch.object(Account, "get_cached_object", side_effect=error):
                broker.orm_meta_instance_setter()
                self.assertIsNone(broker._orm_meta_instance)

    def test_conversions_need_a_manifest_and_account(self):
        broker = self.broker
        broker._manifest = {"kind": "Wrong"}  # type: ignore[assignment]
        with self.assertRaises(SAMAccountBrokerError):
            _ = broker.manifest
        broker._manifest = None
        self.patch_property("brokered_account", None)
        with self.assertRaises(SAMBrokerNotReadyError):
            broker.manifest_to_django_orm()
        with self.assertRaises(SAMBrokerNotFoundError):
            broker.django_orm_to_manifest_dict()
        self.patch_property("manifest", None)
        with self.assertRaises(SAMAccountBrokerError):
            broker.manifest_to_django_orm()

    def test_commands_need_a_superuser(self):
        """``get()``, ``apply()`` and ``describe()`` refuse a missing user, and one who isn't a superuser."""
        broker = self.broker
        not_superuser = MagicMock(spec=User)
        not_superuser.is_superuser = False
        cases = (
            (None, SAMAccountBrokerError),
            (not_superuser, SAMBrokerPermissionError),
        )
        for user, error in cases:
            for command in (broker.get, broker.apply, broker.describe):
                with self.subTest(user=user, command=command.__name__):
                    with patch.object(SAMAccountBroker, "user", new_callable=PropertyMock, return_value=user):
                        with self.assertRaises(error):
                            command(self.request)

    def test_commands_need_an_account_or_manifest(self):
        broker = self.broker
        with patch.object(SAMAccountBroker, "brokered_account", new_callable=PropertyMock, return_value=None):
            # get lists the accounts, so it needs no account.
            self.assertEqual(broker.get(self.request).status_code, HTTPStatus.OK)
            with self.assertRaises(SAMBrokerNotFoundError):
                broker.describe(self.request)
            self.assertEqual(broker.dependencies(), [])
        with patch.object(SAMAccountBroker, "manifest", new_callable=PropertyMock, return_value=None):
            with self.assertRaises(SAMBrokerNotReadyError):
                broker.apply(self.request)

    def test_get_and_describe_failures(self):
        broker = self.broker
        with (
            patch(
                "smarter.apps.core.identity.manifest.brokers.account.commands.AccountSerializer",
                side_effect=[MagicMock(), RuntimeError("bad")],
            ),
            patch.object(SAMAccountBroker, "get_model_titles", return_value=[]),
            patch.object(SAMAccountBroker, "brokered_account", new_callable=PropertyMock, return_value=self.account),
        ):
            response = broker.get(self.request)
        self.assertNotEqual(response.status_code, 200)
        with patch.object(SAMAccountBroker, "django_orm_to_manifest_dict", side_effect=RuntimeError("bad")):
            with self.assertRaises(SAMBrokerError):
                broker.describe(self.request)
