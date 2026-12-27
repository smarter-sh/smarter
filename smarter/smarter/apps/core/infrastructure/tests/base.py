"""
The base class of the infrastructure app's tests.

Every test runs against an :class:`~smarter.apps.core.infrastructure.providers.memory.InMemoryProvider`, installed with
:func:`~smarter.apps.core.infrastructure.providers.configure_provider`, so that no test reaches real infrastructure. The
ledger rows that a test's signals create are deleted after the test.

Each test also runs without the developer's AWS profile: see :data:`AWS_PROFILE_VARIABLES`.
"""

import os
from unittest.mock import patch

from django.dispatch import Signal

from smarter.apps.core.infrastructure.models import InfrastructureResource
from smarter.apps.core.infrastructure.providers import configure_provider
from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider
from smarter.apps.core.infrastructure.services import (
    configure_email,
    configure_kubernetes,
    configure_logs,
    configure_slack,
)
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

AWS_PROFILE_VARIABLES = ("AWS_PROFILE", "AWS_DEFAULT_PROFILE")
"""
The environment variables that name an AWS profile, which each test runs without.

A local platform's containers read the developer's .env, whose AWS profile is not configured inside them.
botocore resolves the profile even for a session or client built with explicit test credentials, and raised
``ProfileNotFound`` before the test ran. In CI, which has no profile, the same tests passed.
"""


class InfrastructureTestBase(SmarterTestBase):
    """
    The base class of the tests that use the infrastructure services, without any real infrastructure.

    The platform's infrastructure services create DNS zones, certificates and Kubernetes resources that cost money, and
    the development containers hold working credentials for them. This class replaces the cloud provider with one that
    keeps everything in memory, so that a test can use ``infrastructure.dns``, for example, as the platform does, and
    then examine the result.

    **What setUp() does**

    - It removes the variables :data:`AWS_PROFILE_VARIABLES` from the environment, which is restored after the test.
    - It sets ``provider``, a new :class:`~smarter.apps.core.infrastructure.providers.memory.InMemoryProvider`, and
      installs it as the platform's provider.
    - After the test, it deletes the rows that were added to the ledger,
      :class:`~smarter.apps.core.infrastructure.models.InfrastructureResource`.
    - After the test, it restores the default provider and the default Kubernetes, email, Slack and log services, so a
      test may replace any of them without restoring it.

    The provider is read from ``self.provider`` when it is first needed, so a subclass can assign another provider in
    its own ``setUp()``, as the tests of the AWS provider do.

    **What it provides**

    - :meth:`capture` records the signals that the services send.
    - :meth:`sent` selects the arguments of one signal from the recorded ones.
    """

    def setUp(self):
        super().setUp()
        environment = patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for variable in AWS_PROFILE_VARIABLES:
            os.environ.pop(variable, None)
        last_id = InfrastructureResource.objects.order_by("-id").values_list("id", flat=True).first() or 0
        self.addCleanup(lambda: InfrastructureResource.objects.filter(id__gt=last_id).delete())
        self.provider = InMemoryProvider()
        configure_provider(lambda: self.provider)
        self.addCleanup(configure_provider, None)
        self.addCleanup(configure_kubernetes, None)
        self.addCleanup(configure_email, None)
        self.addCleanup(configure_slack, None)
        self.addCleanup(configure_logs, None)

    def capture(self, *signals: Signal) -> list[tuple[Signal, SmarterDictType]]:
        """
        Record the signals that are sent, with their arguments, until the test ends.

        :param signals: The signals to record.
        :returns: A list of the signals in the order in which they are sent, each with its arguments, which include its
            ``sender``. The list is empty at first, and grows while the test runs.
        """
        events: list[tuple[Signal, SmarterDictType]] = []

        def handler(sender, **kwargs):
            events.append((kwargs.pop("signal"), {"sender": sender, **kwargs}))

        for signal in signals:
            signal.connect(handler, weak=False)
            self.addCleanup(signal.disconnect, handler)
        return events

    @staticmethod
    def sent(events: list[tuple[Signal, SmarterDictType]], signal: Signal) -> list[SmarterDictType]:
        """
        Return the arguments of each time that a signal was sent.

        :param events: The recorded signals, from :meth:`capture`.
        :param signal: The signal to select.
        :returns: The arguments of each occurrence of the signal, in order.
        """
        return [kwargs for sent_signal, kwargs in events if sent_signal is signal]
