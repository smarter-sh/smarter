"""
The visitors' profiles: what an LLMClient learns about the tastes of the people who chat with it.

An LLMClient whose manifest turns on ``spec.config.profile`` learns from each visitor's likes and dislikes, and uses
what it learns to choose what it shows them next: the tone and length of its answers, the images that it picks from a
search, and the values that it gives its tools. An LLMClient that turns on ``spec.config.memory`` also remembers the
facts that a visitor tells it. Four models hold what it learned, each answering one question:

- :class:`Visitor` is **who** the profile belongs to, and the root of everything else. A visitor exists only once the
  page that embeds the chat says that the person agreed to be profiled, and it belongs to one LLMClient, so that a
  person who visits two LLMClients is two strangers to them. It holds no name, email address or cookie, only a keyed
  hash that stands for the person: of the random id in their browser's cookie, or, for a signed-in user of the
  application that embeds the chat, of their user id, whose profile then follows them from device to device. Their chat
  sessions (:class:`~smarter.apps.backoffice.prompt.models.Prompt`) name them, which is how their votes reach their
  profile.
- :class:`ContentDossier` is **what** they voted on: an image, a chart or a text, which the worker analyzes once,
  whoever votes on it, and describes with labels from a fixed list (``subject``, ``style``, ``tone``, ...). Labels from
  a fixed list, never words copied from the content, are what keep a web page's text from reaching the LLM's prompt
  through a profile.
- :class:`VisitorPreference` is **how they feel** about it: for one visitor, how often they liked and disliked content
  with one label, or a tool call with one value of a parameter. A visitor's rows are their profile, which the worker
  counts again from their votes after each one.
- :class:`VisitorMemory` is **what they told it**: a fact, e.g. that they prefer metric units, which the LLM saved with
  its ``smarter_memory_remember`` tool, for an LLMClient whose manifest turns on ``spec.config.memory``. The LLM reads a
  visitor's facts in each of their prompts.

A profile, and every fact, is deleted with its visitor, which happens in two ways: at once, when the person asks the
LLMClient to forget them, and otherwise ``retentionDays`` after their last visit. Their chat sessions and votes stay,
and no longer name them, and the journal never names a visitor at all. See
:mod:`smarter.apps.backoffice.visitor.visitors` for how a visitor is recognized, and how consent is given and withdrawn.
"""

from .content_dossier import ContentDossier
from .visitor import Visitor
from .visitor_memory import VisitorMemory
from .visitor_preference import VisitorPreference

__all__ = ["ContentDossier", "Visitor", "VisitorMemory", "VisitorPreference"]
