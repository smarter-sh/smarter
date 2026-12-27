"""
The Custom Domain list of the web console: its page, and the API that supplies its data.

The list is where a user sees the domains on which Smarter may serve applications: the user's own, and those that
colleagues share. Each row shows whether the domain is verified, which LLMClient uses it, and its DNS records.

- :mod:`~smarter.apps.core.customdomain.views.listview.view` serves the page. It returns the console's ``index.html``,
  without any data.
- :mod:`~smarter.apps.core.customdomain.views.listview.api` returns the rows as JSON when the page requests them, and
  clones, renames and deletes a custom domain.

The list doesn't add domains. A user creates one with a CustomDomain manifest, and registers it with ``smarter
deploy``.
"""
