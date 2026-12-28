"""
The url configuration of the web console's pages, and the Django views that keep their urls.

The single-page console renders every page. Django answers a page's url with the console, so each view here is a
subclass of :class:`~smarter.apps.core.platform.console.app.ConsoleAppView` that gives the url its name.

- :mod:`~smarter.apps.backoffice.console.views.urls`: the dashboard, CLI Activity and Reports pages;
- :mod:`~smarter.apps.backoffice.console.views.dropzone`: the Manifest Drop Zone page;
- :mod:`~smarter.apps.backoffice.console.views.terminal_emulator`: the Terminal page and its WebSocket, and the server
  log stream;
- :mod:`~smarter.apps.backoffice.console.views.api`: the api that the pages call.
"""
