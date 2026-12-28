"""
The registry of services: how a core app uses a function of an app that it can't import.

A resource in the Django admin has a Delete button. The admin belongs to the account app, but the code that deletes a
resource properly, with its broker, belongs to the web console's app. That app is built on the account app and imports
it, so the account app can't import it in return. Instead, the higher app provides its function here under a name, and
the account app calls it by that name.

**What it provides**

- One function for each service, such as :func:`delete_with_broker` and :func:`resource_detail_url`. A core app calls it
  like any other function, and mypy checks the call.
- The names of the services, such as :data:`DELETE_WITH_BROKER`, with which an app provides them. :data:`SERVICES`
  lists them all.
- :func:`provide`, :func:`get` and :func:`missing_services`, which are the registry itself.

**How it works**

1. The web console's app names its function in its configuration, as a dotted path:

   .. code-block:: python

       class ConsoleConfig(SmarterAppConfig):
           services = {
               DELETE_WITH_BROKER: "smarter.apps.backoffice.console.resource_detail.delete_with_broker",
           }

2. When Django starts, :meth:`SmarterAppConfig.ready() <smarter.apps.core.platform.app_config.SmarterAppConfig.ready>`
   passes it to :func:`provide`. Only the path is stored, so nothing is imported yet.
3. An administrator deletes a Guardrail in the Django admin, which calls the service:

   .. code-block:: python

       from smarter.apps.core.platform import services

       error = services.delete_with_broker(kind, obj, reader=reader)

4. The service finds the function with :func:`get`, which imports its module if necessary, and calls it.

**Rules**

- Exactly one app provides each service. A second provider stops the start of the platform, and a missing one is
  reported by :mod:`smarter.apps.core.platform.checks`.
- The function is looked up on every call, so a test can patch it where it is defined.
- A function that needs nothing from a higher app isn't a service. It belongs in the core itself, as
  :doc:`ADR-041 </adr/041-packageable-core>` explains.

**How to add a service**

Add its name to the constants and to :data:`SERVICES`, write its function here with the arguments of the real one, and
name the real one in the configuration of the app that has it.
"""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Optional

from django.db import models
from django.http import HttpRequest
from django.utils.module_loading import import_string

from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    # the types of the services' arguments and results, from apps that this module never imports at run time.
    from django.contrib.auth.models import User

    from smarter.apps.backoffice.console.session.contract import ConsoleSession
    from smarter.apps.core.account.models import UserProfile
    from smarter.apps.core.drf.models import SmarterAuthToken
    from smarter.apps.core.secret.models import Secret

RESOURCE_DETAIL_URL = "resource_detail_url"
"""``(kind, record_locator) -> Optional[str]``: the url of a resource's detail, which the web console reads."""

MANIFEST_DATA = "manifest_data"
"""``(kind, instance, reader) -> (Optional[dict], str)``: a resource's manifest, or None and why there is none."""

CONSOLE_SESSION = "console_session"
"""``(request) -> ConsoleSession``: the web console's session, which ``GET /api/web/session/`` returns."""

BUDGET_SERIES_URL = "budget_series_url"
"""``(resource_locator) -> str``: the url of a budgeted resource's spending series."""

DEPENDENT_NAMES = "dependent_names"
"""``(kind, instance, reader) -> list[str]``: what uses a resource, and so keeps it from being deleted."""

DELETE_WITH_BROKER = "delete_with_broker"
"""``(kind, instance, reader) -> str``: delete a resource with its broker, and return why not, or an empty string."""

RESOLVE_SECRET = "resolve_secret"
"""``(name, user_profile) -> Optional[Secret]``: the Secret of that name that the user may use, or None."""

ISSUE_STUDENT_API_KEY = "issue_student_api_key"
"""``(user_profile, weeks) -> SmarterAuthToken``: issue a student a new API key, and email it to them."""

CHAT_SESSION_COUNT = "chat_session_count"
"""``(user_profile) -> int``: the number of chat sessions that a user has in an account."""

DELETE_JOURNALED_CHARGES = "delete_journaled_charges"
"""``(cutoff) -> int``: delete the charges of journaled requests that were created before a time."""

SERVICES: tuple[str, ...] = (
    RESOURCE_DETAIL_URL,
    MANIFEST_DATA,
    CONSOLE_SESSION,
    BUDGET_SERIES_URL,
    DEPENDENT_NAMES,
    DELETE_WITH_BROKER,
    RESOLVE_SECRET,
    ISSUE_STUDENT_API_KEY,
    CHAT_SESSION_COUNT,
    DELETE_JOURNALED_CHARGES,
)
"""Every service's name.

An app may provide only these.
"""

_service_paths: dict[str, str] = {}
"""The dotted path of each service's function, by its name, as the apps provided them."""


def provide(services: Mapping[str, str]) -> None:
    """
    Register the functions that an app provides.

    :param services: The dotted path of each function, by its service's name, e.g.
        ``{RESOURCE_DETAIL_URL: "smarter.apps.backoffice.console.console_pages.resource_detail_url"}``.
    :raises SmarterConfigurationError: If a name isn't one of :data:`SERVICES`, or another function provides it.
    """
    for name, path in services.items():
        if name not in SERVICES:
            raise SmarterConfigurationError(f"{path} provides {name}, which is not a platform service.")
        provided_path = _service_paths.get(name)
        if provided_path is not None and provided_path != path:
            raise SmarterConfigurationError(f"{name} is provided twice: by {provided_path} and by {path}.")
        _service_paths[name] = path


def get(name: str) -> Callable:
    """
    Return the function that provides a service, importing its module the first time.

    The function is looked up on each call, never kept, so that a test may patch it where it is defined.

    :param name: The service's name, one of :data:`SERVICES`.
    :returns: The function.
    :raises SmarterConfigurationError: If no app provides the service.
    """
    path = _service_paths.get(name)
    if path is None:
        raise SmarterConfigurationError(f"No app provides the platform service {name}.")
    retval = import_string(path)
    return retval


def missing_services() -> list[str]:
    """
    Return the services that no app provides.

    :returns: Their names, in the order of :data:`SERVICES`. Empty when every service is provided.
    """
    retval = []
    for name in SERVICES:
        if name not in _service_paths:
            retval.append(name)
    return retval


def resource_detail_url(kind: Optional[str], record_locator: Optional[str]) -> Optional[str]:
    """
    Return the url of a resource's detail, which the web console reads.

    See :data:`RESOURCE_DETAIL_URL`.

    :param kind: The resource's SAM kind.
    :param record_locator: The resource's record locator.
    :returns: The url, or None when the kind or the locator is missing.
    """
    function = get(RESOURCE_DETAIL_URL)
    url: Optional[str] = function(kind, record_locator)
    return url


def budget_series_url(resource_locator: str) -> str:
    """
    Return the URL of the data for a chart of what a budgeted resource has spent.

    See :data:`BUDGET_SERIES_URL`.

    :param resource_locator: The resource's locator, as the budget's resource constraint holds it.
    :returns: The URL.
    """
    function = get(BUDGET_SERIES_URL)
    url: str = function(resource_locator)
    return url


def manifest_data(
    kind: str, instance: models.Model, reader: Optional["User"] = None
) -> tuple[Optional[SmarterDictType], str]:
    """
    Return a resource's manifest, as ``smarter describe`` returns it to its owner.

    See :data:`MANIFEST_DATA`.

    :param kind: The resource's SAM kind.
    :param instance: The resource's Django ORM instance.
    :param reader: The user who reads it, for a resource that has no owner.
    :returns: The manifest and an empty string, or None and why there is none.
    """
    function = get(MANIFEST_DATA)
    result: tuple[Optional[SmarterDictType], str] = function(kind, instance, reader=reader)
    return result


def console_session(request: HttpRequest) -> "ConsoleSession":
    """
    Return the web console's session, which ``GET /api/web/session/`` returns.

    See :data:`CONSOLE_SESSION`.

    :param request: The request, for whose user the session is built.
    :returns: The session.
    """
    function = get(CONSOLE_SESSION)
    session: "ConsoleSession" = function(request)
    return session


def dependent_names(kind: str, instance: models.Model, reader: Optional["User"]) -> list[str]:
    """
    Return what uses a resource, as the reader may see it, which keeps it from being deleted.

    See :data:`DEPENDENT_NAMES`.

    :param kind: The resource's SAM kind.
    :param instance: The resource's Django ORM instance.
    :param reader: The user who would delete it.
    :returns: A line for each resource that uses it, e.g. ``LLMClient stackademy``. Empty if nothing does.
    """
    function = get(DEPENDENT_NAMES)
    names: list[str] = function(kind, instance, reader)
    return names


def delete_with_broker(kind: str, instance: models.Model, reader: Optional["User"]) -> str:
    """
    Delete a resource with its broker, as ``smarter delete`` does.

    See :data:`DELETE_WITH_BROKER`.

    :param kind: The resource's SAM kind.
    :param instance: The resource's Django ORM instance.
    :param reader: The user who deletes it.
    :returns: An empty string when the resource was deleted, otherwise why it wasn't.
    """
    function = get(DELETE_WITH_BROKER)
    reason: str = function(kind, instance, reader)
    return reason


def resolve_secret(name: str, user_profile: "UserProfile") -> Optional["Secret"]:
    """
    Return the Secret of that name that a resource's owner may use.

    See :data:`RESOLVE_SECRET`.

    :param name: The Secret's name.
    :param user_profile: The user profile of the resource's owner.
    :returns: The Secret, or None if the owner may use none of that name.
    """
    function = get(RESOLVE_SECRET)
    secret: Optional["Secret"] = function(name, user_profile)
    return secret


def issue_student_api_key(user_profile: "UserProfile", weeks: int) -> "SmarterAuthToken":
    """
    Issue a student a new API key, which replaces their old one, and email it to them.

    See :data:`ISSUE_STUDENT_API_KEY`.

    :param user_profile: The student's profile in the course's account.
    :param weeks: How many weeks the key works.
    :returns: The key's row, without its token.
    """
    function = get(ISSUE_STUDENT_API_KEY)
    api_key: "SmarterAuthToken" = function(user_profile, weeks)
    return api_key


def chat_session_count(user_profile: "UserProfile") -> int:
    """
    Return the number of chat sessions that a user has in an account.

    See :data:`CHAT_SESSION_COUNT`.

    :param user_profile: The user's profile in the account.
    :returns: The number of sessions.
    """
    function = get(CHAT_SESSION_COUNT)
    count: int = function(user_profile)
    return count


def delete_journaled_charges(cutoff: datetime) -> int:
    """
    Delete the charges of journaled requests that were created before a time.

    See :data:`DELETE_JOURNALED_CHARGES`.

    :param cutoff: The time. Charges that were created at or after it are kept.
    :returns: The number of charges that were deleted.
    """
    function = get(DELETE_JOURNALED_CHARGES)
    count: int = function(cutoff)
    return count


__all__ = [
    "BUDGET_SERIES_URL",
    "CHAT_SESSION_COUNT",
    "CONSOLE_SESSION",
    "DELETE_JOURNALED_CHARGES",
    "DELETE_WITH_BROKER",
    "DEPENDENT_NAMES",
    "ISSUE_STUDENT_API_KEY",
    "MANIFEST_DATA",
    "RESOLVE_SECRET",
    "RESOURCE_DETAIL_URL",
    "SERVICES",
    "budget_series_url",
    "chat_session_count",
    "console_session",
    "delete_journaled_charges",
    "delete_with_broker",
    "dependent_names",
    "get",
    "issue_student_api_key",
    "manifest_data",
    "missing_services",
    "provide",
    "resolve_secret",
    "resource_detail_url",
]
