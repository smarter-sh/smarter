"""
The page of one Secret in the web console, at ``/secret/secrets/<hashed_id>/``.

A user opens it from the Secret list, for example to see when a credential expires, or to replace it with a new one.

The page belongs to the single-page console (ADR-035), which shows the Secret's manifest in the manifest editor. The
console gets the manifest from the API in :mod:`smarter.apps.backoffice.console.resource_detail`, which finds the
Secret by its record locator, if the user may read it. The value in the manifest is masked.

The page has a Django view so that it keeps its URL name, which
:func:`smarter.apps.backoffice.console.console_pages.console_paths` reverses.
"""

from smarter.apps.core.platform.console.app import ConsoleAppView


class SecretDetailView(ConsoleAppView):
    """
    Serves the web console at the path of a Secret's manifest, ``/secret/secrets/<hashed_id>/``.

    It returns the console's ``index.html``, whatever the ``hashed_id``, and accepts only GET and HEAD requests. The
    page itself contains nothing about the Secret, so the view checks no permission. The API that supplies the
    manifest checks whether the user may read the Secret.
    """
