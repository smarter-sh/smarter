"""
The signals that the llmhost app sends.

:class:`smarter.apps.backoffice.llmhost.services.LLMHostService` sends one at each step of an LLMHost's lifecycle, e.g.
for a receiver that notifies its owner:

.. code-block:: python

    from django.dispatch import receiver
    from smarter.apps.backoffice.llmhost.signals import llmhost_status_changed

    @receiver(llmhost_status_changed)
    def notify(sender, llmhost, old_status, new_status, **kwargs):
        print(f"{llmhost.name} is {new_status}")

The app's own receivers, in :mod:`smarter.apps.backoffice.llmhost.receivers`, log them.
"""

from django.dispatch import Signal

llmhost_launched = Signal()
"""
Sent when an LLMHost is launched, i.e. its Kubernetes resources are applied, and its node group is scaled.

:param llmhost: The LLMHost.
:param resources: The applied resources, each as ``kind/name``, a list of strings.
"""

llmhost_launch_failed = Signal()
"""
Sent when an LLMHost cannot be launched: a budget, the cluster or the cloud refuses.

:param llmhost: The LLMHost.
:param error: Why, as text.
"""

llmhost_status_changed = Signal()
"""
Sent when a status check changes an LLMHost's status.

:param llmhost: The LLMHost.
:param old_status: The status before.
:param new_status: The status now.
:param observation: The :class:`~smarter.apps.backoffice.llmhost.services.LLMHostObservation`.
"""

llmhost_destroyed = Signal()
"""
Sent when an LLMHost's Kubernetes resources are deleted.

:param llmhost: The LLMHost.
:param purge: Whether its model volume was deleted too.
"""
