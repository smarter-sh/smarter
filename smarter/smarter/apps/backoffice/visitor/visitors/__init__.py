"""
The visitors whose tastes an LLMClient profiles: who they are, their consent, and forgetting them.

An LLMClient whose manifest turns on ``spec.config.profile`` learns each visitor's tastes from their likes and dislikes.
It profiles only the visitors whose page says that they agreed to it. The page says so by giving the chat
``profileConsent``, and the chat then sends the
:data:`~smarter.apps.backoffice.visitor.visitors.identity.VISITOR_HEADER` header with each request:

- **An anonymous visitor** is the random id in the header, which the chat keeps in a cookie of the page's own site. The
  database holds only its keyed hash, :func:`~smarter.apps.backoffice.visitor.visitors.identity.visitor_key`, which
  includes the LLMClient, so that a person who visits two LLMClients is two visitors.
- **A signed-in user** of the application that embeds the chat is their chat sessions' ``end_user`` hash, so that their
  profile follows them from device to device. Signing in isn't consent: the header must be there too.

A request without the header profiles nobody, and the session no longer teaches the profile of the visitor whom it
named. :func:`~smarter.apps.backoffice.visitor.visitors.forgetting.forget_visitor` deletes a visitor and their profile,
at their request, and :func:`~smarter.apps.backoffice.visitor.visitors.retention.purge_expired_visitors` those whose
last visit is older than the LLMClient's ``retentionDays``. The journal never names a visitor.

The package's modules:

- :mod:`~smarter.apps.backoffice.visitor.visitors.identity`: the visitor's id, consent, and the keyed hash that stands
  for them.
- :mod:`~smarter.apps.backoffice.visitor.visitors.sessions`: linking a chat session to its visitor.
- :mod:`~smarter.apps.backoffice.visitor.visitors.forgetting`: forget me.
- :mod:`~smarter.apps.backoffice.visitor.visitors.retention`: deleting the visitors whose retention period has ended.
"""

from .forgetting import forget_visitor
from .identity import VISITOR_HEADER, ChatRequestType, visitor_key
from .retention import purge_expired_visitors
from .sessions import link_visitor

__all__ = [
    "VISITOR_HEADER",
    "ChatRequestType",
    "forget_visitor",
    "link_visitor",
    "purge_expired_visitors",
    "visitor_key",
]
