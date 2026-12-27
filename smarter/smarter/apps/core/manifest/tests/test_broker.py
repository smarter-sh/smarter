"""Test AbstractBroker's properties, commands and errors, through the minimal SAMTestBroker."""

import os
from typing import Optional
from unittest.mock import PropertyMock, patch

import requests
from django.contrib.sessions.middleware import SessionMiddleware
from django.http import HttpResponse
from django.test import RequestFactory

from smarter.apps.core.account.mixins.request import SmarterRequestMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
    SmarterJournalThings,
)
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.manifest.models import AbstractSAMBase
from smarter.common.const import PYTHON_ROOT
from smarter.lib import json, logging
from smarter.lib.manifest.broker import (
    SAMBrokerError,
    SAMBrokerNotFoundError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
    SAMBrokerReadOnlyError,
)
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .abstractbroker_test_class import SAMTestBroker

logger = logging.getSmarterLogger(__name__)


# pylint: disable=too-many-public-methods
class TestAbstractBrokerClass(TestAccountMixin):
    """
    Test the behavior of AbstractBroker that its subclasses inherit when they override nothing.

    The broker is a :class:`~smarter.apps.core.manifest.tests.abstractbroker_test_class.SAMTestBroker`, initialized from
    a valid StaticPlugin manifest and a request of the account's non-admin user. The tests cover the text of each broker
    error, the JSON response that reports it, the commands, which raise SAMBrokerNotImplementedError, and the broker's
    equality, hash and string form.
    """

    good_manifest_path: Optional[str] = None
    good_manifest_dict: Optional[SmarterDictType] = None
    broker: Optional[SAMTestBroker] = None

    @classmethod
    def setUpClass(cls) -> None:
        """Create the account and users, and load the manifest that the tests share."""
        super().setUpClass()
        path = os.path.join(PYTHON_ROOT, "smarter", "apps", "backoffice", "api", "v1", "cli", "tests", "data")
        cls.good_manifest_path = os.path.join(path, "good-plugin-manifest.yaml")
        good_manifest = cls.get_readonly_yaml_file(cls.good_manifest_path)
        if not isinstance(good_manifest, dict):
            raise TypeError(f"{cls.good_manifest_path} is not a manifest: {type(good_manifest)}")
        # the kind of the file's manifest is Plugin, the deprecated name of StaticPlugin.
        cls.good_manifest_dict = {**good_manifest, SAMKeys.KIND.value: SmarterJournalThings.STATIC_PLUGIN_V2.value}

    def setUp(self):
        """Create a request of the non-admin user, with a session, and a broker from the manifest."""
        super().setUp()

        # pylint: disable=W0613
        def get_response(request):
            return HttpResponse()

        factory = RequestFactory()
        request = factory.get("/")

        SessionMiddleware(get_response).process_request(request)
        request.session.save()

        request.user = self.non_admin_user

        if not hasattr(request, "user"):
            raise ValueError("Request does not have a user attribute")

        self.broker = SAMTestBroker(
            request,
            manifest=self.good_manifest_dict,
            kind=SmarterJournalThings.STATIC_PLUGIN_V2.value,
        )

    def test_SAMBrokerError(self) -> None:
        # 58-61,
        try:
            raise SAMBrokerError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerError as e:
            msg = e.get_formatted_err_message
            self.assertEqual(
                msg, "Smarter API StaticPlugin manifest broker: apply() unidentified error.  Test error message"
            )

    def test_SAMBrokerReadOnlyError(self) -> None:
        # 69-72,
        try:
            raise SAMBrokerReadOnlyError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerReadOnlyError as e:
            msg = e.get_formatted_err_message
            self.assertEqual(
                msg, "Smarter API StaticPlugin manifest broker: apply() read-only error.  Test error message"
            )

    def test_SAMBrokerErrorNotImplemented(self) -> None:
        try:
            raise SAMBrokerNotImplementedError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerNotImplementedError as e:
            msg = e.get_formatted_err_message
            self.assertEqual(
                msg, "Smarter API StaticPlugin manifest broker: apply() not implemented error.  Test error message"
            )

    def test_SAMBrokerErrorNotReady(self) -> None:
        # 91-94,
        try:
            raise SAMBrokerNotReadyError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerNotReadyError as e:
            msg = e.get_formatted_err_message
            self.assertEqual(
                msg, "Smarter API StaticPlugin manifest broker: apply() not ready error.  Test error message"
            )

    def test_SAMBrokerErrorNotFound(self) -> None:
        # 102-105,
        try:
            raise SAMBrokerNotFoundError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerNotFoundError as e:
            msg = e.get_formatted_err_message
            self.assertEqual(
                msg, "Smarter API StaticPlugin manifest broker: apply() not found error.  Test error message"
            )

    def test_uri(self) -> None:
        # 200-212,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        self.assertEqual(self.broker.uri, "http://testserver/")

    def test_is_valid(self) -> None:
        # 216,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        self.assertTrue(self.broker.is_valid)

    def test_kind(self):
        # 219,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        self.assertEqual(self.broker.kind, SmarterJournalThings.STATIC_PLUGIN_V2.value)

    def test_str_(self) -> None:
        # 248,
        if not self.broker:
            self.fail("Broker is not initialized")

        str_rep = str(self.broker)
        self.assertIsInstance(str_rep, str)
        self.assertIn("SAMTestBroker", str_rep)
        self.assertIn("name", str_rep)
        self.assertIn("user_profile", str_rep)

    def test_repr(self):
        if not self.broker:
            self.fail("Broker is not initialized")
        rep = repr(self.broker)
        self.assertIsInstance(rep, str)

    def test_bool(self):
        if not self.broker:
            self.fail("Broker is not initialized")
        self.assertTrue(bool(self.broker))

    def test_hash(self):
        if not self.broker:
            self.fail("Broker is not initialized")
        h = hash(self.broker)
        self.assertIsInstance(h, int)

    def test_eq(self):
        if not self.broker:
            self.fail("Broker is not initialized")
        if not self.broker.name:
            raise ValueError("Broker name is not set")
        if not self.broker.request:
            raise ValueError("Broker request is not set")

        broker2 = SAMTestBroker(
            self.broker.request,
            manifest=self.good_manifest_dict,
            kind=SmarterJournalThings.STATIC_PLUGIN_V2.value,
        )
        broker2.name_cached_property_setter(self.broker.name)
        broker2.kind_setter(self.broker.kind)

        self.assertTrue(self.broker == broker2)
        broker2.name_cached_property_setter("other_name")
        self.assertFalse(self.broker == broker2)

    def test_brokers_are_not_ordered(self):
        """Brokers compare for equality, but have no order."""
        if not self.broker:
            self.fail("Broker is not initialized")
        broker2 = SAMTestBroker(
            self.broker.request,
            manifest=self.good_manifest_dict,
            kind=SmarterJournalThings.STATIC_PLUGIN_V2.value,
        )
        with self.assertRaises(TypeError):
            # deliberately unordered: brokers don't support <
            self.broker < broker2  # type: ignore[operator]  # pylint: disable=pointless-statement

    def test_str_names_the_concrete_class(self):
        """Str() names the broker's own class, without ANSI color codes."""
        if not self.broker:
            self.fail("Broker is not initialized")
        self.assertTrue(str(self.broker).startswith(f"{SAMTestBroker.__name__}[id="))
        self.assertNotIn("\x1b", str(self.broker))
        self.assertEqual(repr(self.broker), str(self.broker))

    def test_model_class(self) -> None:
        # 255
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.ORMModelClass
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message, "Smarter API StaticPlugin manifest broker: None() not implemented error."
            )

    def test_manifest(self) -> None:
        # 265-275,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        self.assertIsNotNone(self.broker.manifest)
        self.assertIsInstance(self.broker.manifest, (AbstractSAMBase, dict))

    def test_apply(self) -> None:
        # 284,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.apply(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertIn("apply() not implemented", e.get_formatted_err_message)

    def test_chat(self) -> None:
        # 293,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.prompt(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: prompt() not implemented error.  prompt() not implemented",
            )

    def test_describe(self) -> None:
        # 300,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        if not self.broker.request or not self.broker.request.user:
            raise ValueError("Broker request or request user is not set")

        logger.debug("Testing describe method of SAMTestBroker")
        logger.debug("Broker: %s", self.broker)
        logger.debug("User: %s %s", self.broker.request.user, self.non_admin_user)
        logger.debug("Account: %s %s", self.broker.account, self.account)
        logger.debug("UserProfile: %s %s", self.broker.user_profile, self.non_admin_user_profile)

        try:
            self.broker.describe(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertIn(
                "Smarter API StaticPlugin manifest broker: describe() not implemented error.",
                e.get_formatted_err_message,
            )

    def test_delete(self) -> None:
        # 307,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.delete(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: delete() not implemented error.  delete() not implemented",
            )

    def test_deploy(self) -> None:
        # 314,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.deploy(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: deploy() not implemented error.  deploy() not implemented",
            )

    def test_example_manifest(self) -> None:
        # 321,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.example_manifest(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: example_manifest() not implemented error.  example_manifest() not implemented",
            )

    def test_get(self) -> None:
        # 330,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.get(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: get() not implemented error.  get() not implemented",
            )

    def test_logs(self) -> None:
        # 337,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.logs(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: logs() not implemented error.  logs() not implemented",
            )

    def test_undeploy(self) -> None:
        # 344,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            self.broker.undeploy(request=self.broker.request, kwargs=None)  # type: ignore[arg-type]
        except SAMBrokerNotImplementedError as e:
            self.assertEqual(
                e.get_formatted_err_message,
                "Smarter API StaticPlugin manifest broker: undeploy() not implemented error.  undeploy() not implemented",
            )

    def test_json_response_err_readlonly(self) -> None:
        # 387-398,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        response = self.broker.json_response_err_readonly(command=SmarterJournalCliCommands.APPLY)
        self.assertIsInstance(response, SmarterJournaledJsonResponse)
        response_dict = json.loads(response.content)
        self.assertIn("error", response_dict.keys())
        self.assertEqual(response_dict["error"]["errorClass"], "SAMBrokerReadOnlyError")

    def test_json_response_err_notimplemented(self) -> None:
        # 404-415,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        response = self.broker.json_response_err_notimplemented(command=SmarterJournalCliCommands.APPLY)
        self.assertIsInstance(response, SmarterJournaledJsonResponse)
        response_dict = json.loads(response.content)
        self.assertIn("error", response_dict.keys())
        self.assertEqual(response_dict["error"]["errorClass"], "SAMBrokerNotImplementedError")

    def test_json_response_err_notready(self) -> None:
        # 421-432,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        response = self.broker.json_response_err_notready(command=SmarterJournalCliCommands.APPLY)
        self.assertIsInstance(response, SmarterJournaledJsonResponse)
        response_dict = json.loads(response.content)
        self.assertIn("error", response_dict.keys())
        self.assertEqual(response_dict["error"]["errorClass"], "SAMBrokerNotReadyError")

    def test_json_response_err_notfound(self) -> None:
        # 440-451,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        response = self.broker.json_response_err_notfound(command=SmarterJournalCliCommands.APPLY)
        self.assertIsInstance(response, SmarterJournaledJsonResponse)
        response_dict = json.loads(response.content)
        self.assertIn("error", response_dict.keys())
        self.assertEqual(response_dict["error"]["errorClass"], "SAMBrokerNotFoundError")

    def test_json_response_err(self) -> None:
        # 460,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        try:
            raise SAMBrokerReadOnlyError(
                message="Test error message",
                thing=SmarterJournalThings.STATIC_PLUGIN_V2,
                command=SmarterJournalCliCommands.APPLY,
            )
        except SAMBrokerReadOnlyError as e:
            response = self.broker.json_response_err(command=SmarterJournalCliCommands.APPLY, e=e)
            self.assertIsInstance(response, SmarterJournaledJsonResponse)
            response_dict = json.loads(response.content)
            self.assertIn("error", response_dict.keys())
            self.assertEqual(response_dict["error"]["errorClass"], "SAMBrokerReadOnlyError")

    def test_set_and_verify_name_param(self) -> None:
        # 473,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        self.broker.set_and_verify_name_param()

    def test_camel_to_snake(self) -> None:
        # 501,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        d = {
            "testCamelCase": "test_camel_case",
            "testCamelCase2": "test_camel_case2",
            "testCamelCase3": "test_camel_case3",
        }
        d_result = {
            "test_camel_case": "test_camel_case",
            "test_camel_case2": "test_camel_case2",
            "test_camel_case3": "test_camel_case3",
        }
        to_snake_case = self.broker.to_snake_case(data=d)
        self.assertEqual(to_snake_case, d_result)

    def test_snake_to_camel(self) -> None:
        # 516,
        if not self.broker:
            raise ValueError("Broker is not initialized")
        d = {
            "test_camel_case": "test_camel_case",
            "test_camel_case2": "test_camel_case2",
            "test_camel_case3": "test_camel_case3",
        }
        d_result = {
            "testCamelCase": "test_camel_case",
            "testCamelCase2": "test_camel_case2",
            "testCamelCase3": "test_camel_case3",
        }
        to_camel_case = self.broker.to_camel_case(data=d)
        self.assertEqual(to_camel_case, d_result)

    def make_broker(self, path: str = "/") -> SAMTestBroker:
        request = RequestFactory().get(path)
        SessionMiddleware(lambda request: HttpResponse()).process_request(request)
        request.session.save()
        request.user = self.non_admin_user
        return SAMTestBroker(
            request, manifest=self.good_manifest_dict, kind=SmarterJournalThings.STATIC_PLUGIN_V2.value
        )

    def test_equality_with_another_type(self):
        """Comparing a broker with anything but a broker returns ``NotImplemented``."""
        broker = self.make_broker()
        self.assertIs(broker.__eq__("not a broker"), NotImplemented)
        self.assertNotEqual(broker, "not a broker")

    def test_uri_with_query_params_and_created(self):
        broker = self.make_broker("/path/?a=1")
        self.assertEqual(broker.uri, "http://testserver/path/?a=1")
        self.assertIsInstance(broker.created, bool)

    def test_name_from_the_url_params(self):
        """Without a manifest, or manifest data with a name, the name comes from the name url param."""
        broker = self.make_broker("/?name=from_param")
        broker._name = None
        broker._manifest = None
        broker._manifest_data = {"metadata": {}}
        self.assertEqual(broker.name, "from_param")

    def test_params_of_a_prepared_request(self):
        """The url params of a requests.PreparedRequest are read from its url."""
        broker = self.make_broker()
        with_query = requests.Request("GET", "http://example.com/?a=1&b=2").prepare()
        without_query = requests.Request("GET", "http://example.com/").prepare()
        with patch.object(SAMTestBroker, "request", new_callable=PropertyMock, return_value=with_query):
            params = broker.params
            assert params is not None
            self.assertEqual(params.dict(), {"a": "1", "b": "2"})
        with patch.object(SAMTestBroker, "request", new_callable=PropertyMock, return_value=without_query):
            params = broker.params
            assert params is not None
            self.assertEqual(params.dict(), {})

    def test_not_ready_without_a_ready_request(self):
        broker = self.make_broker()
        broker._ready = False
        with patch.object(SmarterRequestMixin, "ready", new_callable=PropertyMock, return_value=False):
            self.assertFalse(broker.ready)
