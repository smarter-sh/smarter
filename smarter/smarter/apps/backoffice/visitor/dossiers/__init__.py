"""
What Smarter learns about the content that a visitor likes or dislikes, and how it learns it.

Each piece of content has one :class:`~smarter.apps.backoffice.visitor.models.ContentDossier`, which holds its labels.

An LLM's answer can hold three kinds of content, and the worker describes each of them once, whoever votes on it:

- **A text**, the answer's own words. An LLM labels its tone, voice, length, format, topic and reading level.
- **An image**, which the answer shows with Markdown's image syntax, from a url that the user gave or a tool returned.
  The words in the url's path and file name, e.g. ``alpine-lake-sunset.jpg``, hint at what it shows, and a vision model,
  which is given the image and those words, labels its subject, style, mood and quality. The site that it comes from is
  a label too.
- **A chart**, a Mermaid diagram in a fenced code block, which the chat draws. Its first keyword says what kind of
  diagram it is, so it needs no LLM.

Every label that an LLM gives comes from a fixed list (:mod:`~smarter.apps.backoffice.visitor.dossiers.vocabulary`), and
its ``labels_from()`` drops anything else that the LLM replies. That is what keeps a web page's text, or an instruction
hidden in an image, from reaching the LLMClient's prompt through a visitor's profile.

The LLM is the platform's default model (``smarter_settings.llm_default_model``) of its default provider, as the
LLMClient's owner may read it. Each analysis is journaled under the chat session whose vote asked for it, and charged to
the LLMClient, the Provider, its owner and their account, as a Guardrail's LLM judge is
(:mod:`smarter.apps.core.account.billing.model_calls`).

The package's modules, in the order that a vote's content passes through them:

- :mod:`~smarter.apps.backoffice.visitor.dossiers.content`: an answer's text, images and charts, and the hash of each.
- :mod:`~smarter.apps.backoffice.visitor.dossiers.image_urls`: what an image's url says about it.
- :mod:`~smarter.apps.backoffice.visitor.dossiers.vocabulary`: the fixed lists of labels.
- :mod:`~smarter.apps.backoffice.visitor.dossiers.analyst`: the LLM that labels a text or an image.
- :mod:`~smarter.apps.backoffice.visitor.dossiers.analysis`: a dossier's analysis, journaled and charged.
"""

from .analysis import analyze, charge_analysis, dossier_for
from .analyst import AnalysisUsage, DossierAnalysisError
from .content import MessageContents, content_key, contents_of

__all__ = [
    "AnalysisUsage",
    "DossierAnalysisError",
    "MessageContents",
    "analyze",
    "charge_analysis",
    "content_key",
    "contents_of",
    "dossier_for",
]
