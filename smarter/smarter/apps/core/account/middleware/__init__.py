"""
The Account app's middleware: what must be decided about the user of a request before any view runs.

Some things apply to every page and API alike. A Spanish-speaking user expects Spanish on each of them. A user who
belongs to two accounts, for example as a teacher in one and a student in another, chooses one, and must then see only
that one everywhere. And no website may send requests in the name of a user who is signed in to Smarter. Middleware
handles these once, because Django passes every request through it.

- :mod:`~smarter.apps.core.account.middleware.console` applies the profile and the language that the user chose in the
  web console.
- :mod:`~smarter.apps.core.account.middleware.csrf` protects against cross-site request forgery. It replaces Django's
  own protection, in order to accept requests from the domains of deployed LLMClients.

**The order**

``settings.MIDDLEWARE`` lists the three classes, and their order matters. The language and the profile depend on the
user and the session, so both come after Django's session and authentication middleware. The CSRF protection comes after
them.
"""
