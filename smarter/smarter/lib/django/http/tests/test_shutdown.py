"""Test how a stream learns that its server is told to stop."""

import signal
import threading
from unittest.mock import MagicMock, patch

from smarter.lib.django.http import shutdown
from smarter.lib.unittest.base_classes import SmarterTestBase


class TestShutdown(SmarterTestBase):
    """Test :mod:`smarter.lib.django.http.shutdown`."""

    def setUp(self):
        super().setUp()
        patcher = patch.dict(shutdown.shutdown_state, {"watching": False, "shutting_down": False})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_chains_the_server_handlers(self):
        """The handlers note the shutdown, then call the server's own handlers."""
        server_handler = MagicMock()
        with (
            patch.object(shutdown.signal, "getsignal", return_value=server_handler),
            patch.object(shutdown.signal, "signal") as install,
        ):
            shutdown.watch_for_shutdown()
            installed = {call.args[0]: call.args[1] for call in install.call_args_list}
            self.assertEqual(set(installed), set(shutdown.SHUTDOWN_SIGNALS))
            self.assertTrue(shutdown.shutdown_state["watching"])
            self.assertFalse(shutdown.is_shutting_down())

            installed[signal.SIGTERM](signal.SIGTERM, None)
            self.assertTrue(shutdown.is_shutting_down())
            server_handler.assert_called_once_with(signal.SIGTERM, None)

            # once per process.
            shutdown.watch_for_shutdown()
            self.assertEqual(install.call_count, len(shutdown.SHUTDOWN_SIGNALS))

    def test_leaves_default_actions_alone(self):
        """A signal without a server handler keeps its default action."""
        with (
            patch.object(shutdown.signal, "getsignal", return_value=signal.SIG_DFL),
            patch.object(shutdown.signal, "signal") as install,
        ):
            shutdown.watch_for_shutdown()
            install.assert_not_called()

    def test_only_on_the_main_thread(self):
        """Nothing is installed off the main thread, e.g. under Django's development server."""
        with patch.object(shutdown.signal, "signal") as install:
            thread = threading.Thread(target=shutdown.watch_for_shutdown)
            thread.start()
            thread.join()
            install.assert_not_called()
            self.assertFalse(shutdown.shutdown_state["watching"])
