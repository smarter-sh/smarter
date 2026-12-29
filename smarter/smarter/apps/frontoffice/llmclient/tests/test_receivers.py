"""
Test :mod:`smarter.apps.frontoffice.llmclient.receivers`, the signal receivers of the llmclient app.

Each receiver is called directly, as a signal would call it, without and with the keyword
arguments that the signals send. :class:`~smarter.apps.frontoffice.llmclient.tests.base_classes.TestLLMClientQueuedTasksMixin`
records the Celery tasks that some receivers queue, so that none reaches a worker.
"""

import inspect
import logging
from unittest.mock import MagicMock, patch

from smarter.apps.frontoffice.llmclient import receivers
from smarter.apps.frontoffice.llmclient.tasks import queue
from smarter.lib.openai.messages import user_message
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.log_capture import WrappedLoggerCapture

from .base_classes import (
    TestLLMClientQueuedTasksMixin,
)


def signal_kwargs() -> SmarterDictType:
    """The keyword arguments that the llmclient signals send."""
    llmclient = MagicMock(id=1, pk=1, deployed=False)
    llmclient.name = "test_llmclient"
    return {
        "llmclient": llmclient,
        "llmclient_id": 1,
        "custom_domain_id": 1,
        "account_id": 1,
        "account_number": "0000-0000-0000",
        "api_host_domain": "api.example.com",
        "certificate_arn": "arn:aws:acm:test",
        "data": {"messages": []},
        "request_data": {"messages": []},
        "domain_name": "example.com",
        "hosted_zone_id": "Z123",
        "hostname": "test.example.com",
        "name": "test_llmclient",
        "record_name": "test.example.com",
        "record_ttl": 600,
        "record_type": "A",
        "record_value": "127.0.0.1",
        "task_id": "task-1",
        "url": "https://test.example.com/",
        "with_domain_verification": True,
        "status": "deployed",
        "broker": MagicMock(),
        "plugin": MagicMock(),
        "plugin_meta": MagicMock(),
    }


class TestLLMClientReceivers(TestLLMClientQueuedTasksMixin):
    """Test that each receiver handles its signal, with and without the signal's arguments."""

    def handlers(self):
        for name, function in inspect.getmembers(receivers, inspect.isfunction):
            if name.startswith("handle_") and function.__module__ == receivers.__name__:
                yield name, function

    def test_signal_handlers(self):
        handlers = list(self.handlers())
        self.assertGreater(len(handlers), 20)
        for name, handler in handlers:
            with self.subTest(handler=name):
                handler(sender=None, **signal_kwargs())
                try:
                    handler(sender=None)
                except TypeError:
                    # a receiver whose signal always sends a required argument.
                    pass

    def test_deploy_and_undeploy_queue_tasks(self):
        kwargs = signal_kwargs()
        receivers.handle_llmclient_deploy(sender=None, **kwargs)
        self.llmclient_tasks["deploy_default_api"].delay.assert_called_once_with(llmclient_id=1)
        receivers.handle_llmclient_undeploy(sender=None, **kwargs)
        self.llmclient_tasks["undeploy_default_api"].delay.assert_called_once_with(llmclient_id=1)

    def test_llmclient_called_with_a_body_queues_the_request(self):
        """A call with a request body queues the task that records it."""
        kwargs = signal_kwargs()
        receivers.handle_llmclient_called(sender=None, **kwargs)
        self.llmclient_tasks["create_llmclient_request"].delay.assert_called_once_with(1, {"messages": []})

    def test_llmclient_called_without_a_body_is_not_an_error(self):
        """A request without a body, e.g. a GET that the view answers with a 405, is logged at DEBUG, not ERROR."""
        kwargs = signal_kwargs()
        kwargs["data"] = None
        with patch.object(receivers, "logger") as logger, patch.object(queue, "logger") as queue_logger:
            receivers.handle_llmclient_called(sender=None, **kwargs)
        logger.error.assert_not_called()
        # the queue function, which decides that there is nothing to record, says so.
        queue_logger.debug.assert_called_once()
        self.llmclient_tasks["create_llmclient_request"].delay.assert_not_called()

    def test_llmclient_called_without_an_llmclient_is_an_error(self):
        """A call without an LLMClient is a programming error, logged at ERROR."""
        with patch.object(receivers, "logger") as logger:
            receivers.handle_llmclient_called(sender=None, data={"messages": []})
        logger.error.assert_called_once()
        self.llmclient_tasks["create_llmclient_request"].delay.assert_not_called()

    def test_model_saved_receivers(self):
        """Test the post_save receivers of the llmclient models, for a created and an updated instance."""
        for name in (
            "llmclient_api_key_saved",
            "llmclient_plugin_saved",
            "llmclient_extensions_saved",
            "llmclient_requests_saved",
        ):
            for created in (True, False):
                with self.subTest(receiver=name, created=created):
                    getattr(receivers, name)(sender=None, instance=MagicMock(), created=created)
        receivers.llmclient_plugin_deleted(sender=None, instance=MagicMock())

    def test_custom_domain_verified_deploys_the_llmclient_that_uses_it(self):
        """A verified custom domain's LLMClient is served on its custom host, through its queue function."""
        llmclient = MagicMock(id=1, pk=1)
        with (
            patch.object(receivers.LLMClient.objects, "filter") as llmclients,
            patch.object(receivers, "queue_deploy_custom_api") as queue_deploy_custom_api,
        ):
            llmclients.return_value.first.return_value = llmclient
            receivers.handle_custom_domain_verified(sender=None, custom_domain_id=3)
        llmclients.assert_called_once_with(custom_domain_id=3)
        queue_deploy_custom_api.assert_called_once_with(llmclient)

    def test_custom_domain_verified_without_an_llmclient_deploys_nothing(self):
        """A verified custom domain that no LLMClient uses deploys nothing."""
        with patch.object(receivers, "queue_deploy_custom_api") as queue_deploy_custom_api:
            receivers.handle_custom_domain_verified(sender=None, custom_domain_id=999999999)
        queue_deploy_custom_api.assert_not_called()

    def test_custom_domain_verification_status_changed_invalidates_the_llmclient_list(self):
        """The LLMClient list shows each custom domain's status, so a new status invalidates its cached pages."""
        with patch.object(receivers, "invalidate_listview_cache") as invalidate:
            receivers.handle_custom_domain_verification_status_changed(
                sender=None, custom_domain_id=3, verification_status="Verified"
            )
        invalidate.assert_called_once_with(receivers.LLMCLIENT_LISTVIEW_CACHE_KIND)

    def test_chat_requests_log_no_prompt_or_session_key(self):
        """Test that a chat request's prompt is logged at DEBUG only, and its session key only masked."""
        session_key = "77846410f51045319bd666642e325c05a7d28696407aadcfb0704827c686ad34"
        request_data = {"session_key": session_key, "messages": [user_message("a private question")]}
        with patch.object(receivers, "logger") as logger:
            receivers.handle_pre_create_llmclient_request(sender=None, llmclient_id=1, request_data=request_data)
            receivers.handle_post_create_llmclient_request(sender=None, llmclient_id=1, request_data=request_data)
            receivers.llmclient_requests_saved(sender=None, instance=MagicMock(session_key=session_key), created=True)
        logger.debug.assert_called()
        logger.info.assert_called_once()
        for call in logger.debug.call_args_list + logger.info.call_args_list:
            logged = " ".join(str(arg) for arg in call.args)
            self.assertNotIn(session_key, logged)
        self.assertIn("****86ad34", " ".join(str(arg) for arg in logger.info.call_args.args))
        self.assertNotIn("a private question", " ".join(str(arg) for arg in logger.info.call_args.args))
        # the original request data is not changed by masking it for the log.
        self.assertEqual(request_data["session_key"], session_key)


class TestLLMClientTaskLogging(TestLLMClientQueuedTasksMixin):
    """Test the lines that the task receivers log for the llmclient tasks: one per signal, at the task's level."""

    def setUp(self):
        super().setUp()
        self.capture = WrappedLoggerCapture(self, receivers.logger)

    def test_deploy_failed_logs_why_at_error(self):
        receivers.handle_llmclient_deploy_failed(sender=None, llmclient_id=7, reason="it was not found", task_id="t")
        error = self.capture.text(logging.ERROR)
        self.assertIn("cannot deploy llmclient 7: it was not found", error)
        receivers.handle_llmclient_deploy_failed(sender=None, llmclient_id=7, name="sales", reason="DNS down")
        self.assertIn("cannot deploy llmclient sales: DNS down", self.capture.text(logging.ERROR))

    def test_the_signals_of_a_save_log_the_llmclient(self):
        """LLMClient.save() sends these signals with the LLMClient only, whose name or host is then logged."""
        llmclient = MagicMock(default_host="sales.api.example.com")
        llmclient.name = "sales"
        receivers.handle_llmclient_deploy_failed(sender=None, llmclient=llmclient)
        self.assertIn("cannot deploy llmclient sales: its DNS verification failed", self.capture.text(logging.ERROR))
        receivers.handle_llmclient_dns_failed(sender=None, llmclient=llmclient)
        self.assertIn("unable to verify domain sales.api.example.com", self.capture.text(logging.WARNING))
        receivers.handle_llmclient_dns_verified(sender=None, llmclient=llmclient)
        self.assertIn("resolved domain sales.api.example.com", self.capture.text(logging.INFO))

    def test_post_deploy_and_undeploy_log_the_outcome(self):
        receivers.handle_post_deploy_default_api(sender=None, llmclient_id=7, outcome="nothing to do", task_id="t")
        self.assertIn("llmclient 7: nothing to do", self.capture.text(logging.INFO))
        receivers.handle_post_undeploy_default_api(sender=None, llmclient_id=7, task_id="t")
        self.assertIn("llmclient 7: undeployed", self.capture.text(logging.INFO))
        receivers.handle_post_undeploy_default_api(
            sender=None, llmclient_id=7, success=False, outcome="it was not found"
        )
        self.assertIn("cannot undeploy llmclient 7: it was not found", self.capture.text(logging.ERROR))

    def test_domain_verification(self):
        receivers.handle_post_verify_domain(sender=None, domain_name="example.com", record_type="A", verified=True)
        self.assertIn("verified domain example.com", self.capture.text(logging.INFO))
        receivers.handle_post_verify_domain(sender=None, domain_name="example.com", verified=False, attempts=3)
        self.assertIn("unable to verify domain example.com after 3 attempts", self.capture.text(logging.ERROR))
        self.capture.clear()
        receivers.handle_post_verify_domain(sender=None, domain_name="example.com", verified=False)
        self.assertIn("unable to verify domain example.com", self.capture.text(logging.ERROR))

    def test_dns_checks(self):
        receivers.handle_llmclient_dns_failed(sender=None, domain_name="example.com", reason="the DNS query timed out")
        self.assertIn(
            "unable to verify domain example.com: the DNS query timed out", self.capture.text(logging.WARNING)
        )
        receivers.handle_llmclient_dns_verified(
            sender=None, domain_name="example.com", record_type="A", addresses=["127.0.0.1"]
        )
        self.assertIn("resolved domain example.com to A records ['127.0.0.1']", self.capture.text(logging.INFO))

    def test_deploy_and_undeploy_without_an_llmclient_warn(self):
        receivers.handle_llmclient_deploy(sender=None)
        receivers.handle_llmclient_undeploy(sender=None)
        receivers.handle_llmclient_deployed(sender=None)
        self.assertEqual(self.capture.count(logging.WARNING), 3)

    def test_deployed_logs_the_default_host_and_deploys_the_custom_host(self):
        llmclient = MagicMock(
            id=1, pk=1, deployed=True, default_host="sales.example.com", custom_host="chat.example.org"
        )
        llmclient.name = "sales"
        receivers.handle_llmclient_deployed(sender=None, llmclient=llmclient, task_id="t")
        info = self.capture.text(logging.INFO)
        self.assertIn("LLMClient sales has been deployed to sales.example.com task_id: t", info)
        self.assertIn("deploying llmclient sales on chat.example.org", info)
        self.llmclient_tasks["deploy_custom_api"].delay.assert_called_once_with(llmclient_id=1)

    def test_pre_deploy_custom_api_names_the_custom_host(self):
        receivers.handle_pre_deploy_custom_api(
            sender=None, llmclient_id=1, name="sales", custom_host="chat.example.org"
        )
        self.assertIn("deploying llmclient sales on chat.example.org", self.capture.text(logging.INFO))
