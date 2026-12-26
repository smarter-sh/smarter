"""
What Django contributes to the web console: its page, and the base class of its JSON.

The web console is a React application of its own, in the ``smarter-console`` repository. It runs in the browser, and
gets everything it shows from Smarter's API. The browser needs the application itself first, and that comes from here.

- :mod:`~smarter.apps.core.platform.console.app` returns the console's page at each of the console's paths, such as
  ``/login/``.
- :mod:`~smarter.apps.core.platform.console.contract` has the base class of the models that define the JSON which the
  console sends and receives.

The API that the console calls is under ``/api/web/``. Each app has its own part of it, in its ``api/web`` package.
"""
