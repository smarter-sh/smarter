"""Connection models utils."""

from typing import Union

from cache_results import CachedFunction, cache_results

from smarter.apps.core.account.caching import get_cached_account_for_user
from smarter.apps.core.account.models import User
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

from .api_connection import ApiConnection
from .sql_connection import SqlConnection

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CONNECTION_LOGGING])


def get_cached_connection_detail_view_and_kind(
    user: User, kind: SAMKinds, name: str, invalidate: bool = False
) -> Union[ApiConnection, SqlConnection]:
    """
    Return a single instance of a concrete subclass of :class:`ConnectionBase` by name and kind.

    This method retrieves a connection object (such as :class:`SqlConnection` or :class:`ApiConnection`)
    for the given user, connection kind, and connection name. It searches across all concrete subclasses
    of :class:`ConnectionBase` and returns the matching instance if found.

    :param user: The user whose connection should be retrieved.
    :type user: User
    :param kind: The kind of connection (e.g., ``SAMKinds.SQL_CONNECTION`` or ``SAMKinds.API_CONNECTION``).
    :type kind: SAMKinds
    :param name: The name of the connection to retrieve.
    :type name: str
    :return: The connection instance if found, otherwise None.
    :rtype: Union[ApiConnection, SqlConnection]

    **Example:**

    .. code-block:: python

        sql_conn = ConnectionBase.get_cached_connection_detail_view_and_kind(user, SAMKinds.SQL_CONNECTION, "hr_database")
        api_conn = ConnectionBase.get_cached_connection_detail_view_and_kind(user, SAMKinds.API_CONNECTION, "inventory_api")

    See also:

    - :class:`SqlConnection`
    - :class:`ApiConnection`
    - :func:`cache_results.decorators.cache_results`
    - :func:`smarter.apps.core.account.caching.get_cached_account_for_user`
    """

    logger.debug("Retrieving connection for user_id=%s, kind=%s, name=%s, invalidate=%s", user.id if user else None, kind, name, invalidate)  # type: ignore[union-attr]

    @cache_results()
    def cached_sqlconnection_by_id_and_name(account_id: int, name: str) -> Union["SqlConnection", None]:
        try:
            retval = (
                SqlConnection.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(user_profile__account__id=account_id, name=name)
            )
            logger.debug(
                "fetched and cached SqlConnection for account_id: %s, name: %s",
                account_id,
                name,
            )
            return retval
        except SqlConnection.DoesNotExist:
            return None

    @cache_results()
    def cached_apiconnection_by_id_and_name(account_id: int, name: str) -> Union["ApiConnection", None]:
        try:
            retval = (
                ApiConnection.objects.prefetch_related("tags")
                .select_related("user_profile", "user_profile__account", "user_profile__user")
                .get(user_profile__account__id=account_id, name=name)
            )
            logger.debug(
                "fetched and cached ApiConnection for account_id: %s, name: %s",
                account_id,
                name,
            )
            return retval
        except ApiConnection.DoesNotExist:
            return None

    account = get_cached_account_for_user(invalidate=False, user=user)
    if not kind or kind not in [SAMKinds.SQL_CONNECTION, SAMKinds.API_CONNECTION]:
        raise SmarterValueError(f"Unsupported connection kind: {kind}")
    # the kind is one of the two checked above: pick the cached lookup of that kind, and the
    # exception that its model raises when there is no such row.
    cached_function: CachedFunction[[int, str], Union[ApiConnection, SqlConnection, None]]
    does_not_exist: type[Exception]
    if kind == SAMKinds.SQL_CONNECTION:
        cached_function = cached_sqlconnection_by_id_and_name
        does_not_exist = SqlConnection.DoesNotExist
    else:
        cached_function = cached_apiconnection_by_id_and_name
        does_not_exist = ApiConnection.DoesNotExist
    connection = _call_cached_connection_lookup(
        cached_function=cached_function,
        does_not_exist=does_not_exist,
        account_id=account.id,  # type: ignore[union-attr]
        user=user,
        kind=kind,
        name=name,
        invalidate=invalidate,
    )
    return connection  # type: ignore[return-value]


def _call_cached_connection_lookup(
    cached_function: CachedFunction[[int, str], Union[ApiConnection, SqlConnection, None]],
    does_not_exist: type[Exception],
    account_id: int,
    user: User,
    kind: SAMKinds,
    name: str,
    invalidate: bool,
) -> Union[ApiConnection, SqlConnection, None]:
    """
    Return the connection that a cached lookup of :func:`get_cached_connection_detail_view_and_kind` finds.

    :param cached_function: The cached lookup of the connection's kind, which takes an account id and a name.
    :param does_not_exist: The exception that the kind's model raises when there is no such row.
    :param account_id: The id of the user's account.
    :param user: The user whose connection is retrieved, for the error message.
    :param kind: The kind of connection, for the error message.
    :param name: The name of the connection.
    :param invalidate: Whether to delete the cached result before the lookup.
    :returns: The connection, or ``None`` if the lookup found none.
    :raises SmarterValueError: If the lookup raises ``does_not_exist``.
    """
    try:
        if invalidate:
            cached_function.invalidate(account_id, name)
        return cached_function(account_id, name)
    except does_not_exist:
        pass

    raise SmarterValueError(f"No connection found for user {user} with name '{name}' and kind '{kind}'")
