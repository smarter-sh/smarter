"""
Provides the url names of the Manifest Drop Zone page, in :class:`DropzoneReverseNames`.

Other code reverses the page's url with them, e.g. the sidebar's links in
:mod:`smarter.apps.backoffice.console.context_processors`.
"""

from smarter.common.utils import to_snake_case

from .const import namespace
from .view import DropzoneView


class DropzoneReverseNames:
    """
    The url names of the Manifest Drop Zone page.

    The page is inside the dashboard's namespace, so its url is reversed with both:

    .. code-block:: python

        reverse(DashboardReverseNames.namespace, DropzoneReverseNames.namespace, DropzoneReverseNames.dropzone)
    """

    namespace = namespace

    dropzone = to_snake_case(DropzoneView.__name__)
