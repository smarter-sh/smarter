"""
The visitor app: the profiles of the people who chat with an LLMClient, and what it learns from their votes.

An LLMClient whose manifest turns on ``spec.config.profile`` learns each consenting visitor's tastes from their likes
and dislikes, and uses them to choose what it shows them next.

- :mod:`~smarter.apps.backoffice.visitor.models`: who a visitor is (:class:`~smarter.apps.backoffice.visitor.models.Visitor`), what they
  voted on (:class:`~smarter.apps.backoffice.visitor.models.ContentDossier`), and how they feel about it
  (:class:`~smarter.apps.backoffice.visitor.models.VisitorPreference`).
- :mod:`~smarter.apps.backoffice.visitor.visitors`: how a visitor is recognized, how consent is given and withdrawn, and how a
  visitor is forgotten.
- :mod:`~smarter.apps.backoffice.visitor.dossiers`: the analysis of the content that a visitor voted on.
- :mod:`~smarter.apps.backoffice.visitor.profiles`: counting a visitor's votes into their profile.
- :mod:`~smarter.apps.backoffice.visitor.tasks`: the worker's tasks, which count a profile after each vote and delete the
  profiles whose retention period has ended.

A chat session, :class:`~smarter.apps.backoffice.prompt.models.Prompt`, names its visitor, and the prompt app's configuration and
feedback apis link and forget visitors through :mod:`~smarter.apps.backoffice.visitor.visitors`.
"""
