"""
The visitor app: what an LLMClient learns about the people who chat with it, and how it adapts to them.

An LLMClient can adapt to a person who returns, if its manifest asks for it and the person consented. Two settings turn
this on, and either works without the other:

- ``spec.config.profile`` keeps a **profile**: the visitor's tastes, counted from their likes and dislikes, which shape
  the answers, the images and the tool choices of their later prompts.
- ``spec.config.memory`` keeps **memories**: facts that the visitor told the LLM, e.g. that they prefer metric units,
  which the LLM reads in their later prompts.

The app's packages:

- :mod:`~smarter.apps.backoffice.visitor.models`: who a visitor is
  (:class:`~smarter.apps.backoffice.visitor.models.Visitor`), what they voted on
  (:class:`~smarter.apps.backoffice.visitor.models.ContentDossier`), how they feel about it
  (:class:`~smarter.apps.backoffice.visitor.models.VisitorPreference`), and what they told the LLM
  (:class:`~smarter.apps.backoffice.visitor.models.VisitorMemory`).
- :mod:`~smarter.apps.backoffice.visitor.visitors`: how a visitor is recognized, how consent is given and withdrawn, and
  how a visitor is forgotten.
- :mod:`~smarter.apps.backoffice.visitor.dossiers`: the analysis of the content that a visitor voted on.
- :mod:`~smarter.apps.backoffice.visitor.profiles`: counting a visitor's votes into their profile.
- :mod:`~smarter.apps.backoffice.visitor.personalization`: what the profile changes in the visitor's prompts.
- :mod:`~smarter.apps.backoffice.visitor.memories`: the LLM's memory tools, and the list of facts in the system message.
- :mod:`~smarter.apps.backoffice.visitor.tasks`: the worker's tasks, which count a profile after each vote, save and
  delete facts, and delete the visitors whose retention period has ended.

A chat session, :class:`~smarter.apps.backoffice.prompt.models.Prompt`, names its visitor, and the prompt app's
configuration and feedback apis link and forget visitors through :mod:`~smarter.apps.backoffice.visitor.visitors`.
"""
