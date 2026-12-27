"""
The choices that a signed-in user makes in the web console and that later requests must respect.

- :mod:`~smarter.apps.core.account.session.profile_selection`: the user profile, and so the account, in which a user
  with several profiles is working.
- :mod:`~smarter.apps.core.account.session.language`: the language in which the console is displayed.

The middleware of :mod:`smarter.apps.core.account.middleware.console` applies both to each request.
"""
