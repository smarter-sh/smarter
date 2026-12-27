"""
A variant of Django's ``reverse()`` that accepts the namespaces and the name of a view as separate arguments.

Smarter's URL names consist of a namespace per app and the name of the view class. Each app defines them in a
``<App>ReverseNames`` class, so that no URL or name is repeated as text. :func:`reverse` combines them:

.. code-block:: python

    from smarter.lib.django.shortcuts import reverse

    reverse(SecretReverseNames.namespace, SecretReverseNames.listview)
"""

from typing import Optional

from django.urls import reverse as django_reverse

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)


def reverse(*args, urlconf: Optional[str] = None, **kwargs) -> str:
    """
    Return the path of a view, given its namespaces and name.

    The positional arguments are joined with ``:``, so the following calls are equivalent:

    .. code-block:: python

        reverse("my_app:my_view")
        reverse("my_app", "my_view")

    If any keyword argument other than ``urlconf`` is given, or any positional argument isn't a string, all arguments
    are passed unchanged to Django's ``reverse()``. A view with URL parameters therefore requires a single joined name.

    By default, the URLconf that django-hosts activated for the current request is used. Code that creates links to the
    web console in any request, such as a context processor, must pass ``settings.ROOT_URLCONF``, since the URLconf of a
    deployed LLMClient's host (:mod:`smarter.urls.llmclients`) doesn't contain the console's views.

    The result isn't cached in Redis. A shared cache would outlive a deployment, and return the paths of the previous
    release. Django's resolver already caches its lookups in each process.

    :param args: The namespaces, followed by the name of the view.
    :param urlconf: The dotted path of the URLconf. Defaults to the active one.
    :param kwargs: Additional keyword arguments for Django's ``reverse()``.
    :returns: The path of the view.
    :raises django.urls.NoReverseMatch: If no URL pattern matches.
    """
    # Django's reverse() takes urlconf as its second parameter, so a positional argument after
    # the view name would also bind to it. It goes in with the keyword arguments instead.
    passthrough_kwargs = {**kwargs, "urlconf": urlconf}
    if kwargs:
        # not our pattern, so just pass through to Django's reverse function
        return django_reverse(*args, **passthrough_kwargs)

    for arg in args:
        if not isinstance(arg, str):
            # not our pattern, so just pass through to Django's reverse function
            return django_reverse(*args, **passthrough_kwargs)

    # each argument is a view name or namespaces, e.g. "namespace1:namespace2:view_name".
    reverse_path = ":".join(args)
    retval = django_reverse(reverse_path, urlconf=urlconf)
    logger.debug(
        "view name %s resolved to path %s",
        reverse_path,
        retval,
    )
    return retval


__all__ = ["reverse"]
