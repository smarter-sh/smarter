# pylint: disable=W0613,C0115
"""
Signals of the prompt app.

They announce that a page or a chat asked for its session or configuration, and that a prompt of the platform's own is
running in a conversation. The receivers in :mod:`smarter.apps.backoffice.prompt.receivers` log them.
"""

from django.dispatch import Signal

# chat completion (aka text completion) signals

# prompt signals
prompt_session_invoked = Signal()
"""
Sent when a chat's session is set up for a request.

:param instance: The :class:`~smarter.apps.backoffice.prompt.views.detailviews.SmarterPromptSession`.
:param request: The HTTP request.

.. code-block:: python

    prompt_session_invoked.send(sender=self.__class__, instance=self, request=request)
"""

prompt_config_invoked = Signal()
"""
Sent when a chat's configuration is about to be returned.

:param instance: The :class:`~smarter.apps.backoffice.prompt.views.detailviews.PromptConfigView`.
:param request: The HTTP request.
:param data: The configuration.

.. code-block:: python

    prompt_config_invoked.send(sender=self.__class__, instance=self, request=self.smarter_request, data=retval)
"""

platform_turn_changed = Signal()
"""
Sent when a prompt that the platform itself sent starts or ends in a chat session.

One example is App Builder's prompt that has the LLMClient report what its team did.

:param session_id: The id of the session's :class:`~smarter.apps.backoffice.prompt.models.Prompt`.
:param is_answering: True when the prompt starts, False when it has ended.

.. code-block:: python

    platform_turn_changed.send(sender=answering, session_id=session_id, is_answering=True)
"""
