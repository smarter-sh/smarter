# pylint: disable=W0613
"""
The receivers that log what happens to the platform's connections, and that keep cached list pages current.

- When an ApiConnection or a SqlConnection is saved or deleted, its receiver logs its name.
- When a connection is attempted, succeeds or fails, and when a query does, the receiver of that signal logs it. See
  :mod:`smarter.apps.backoffice.connection.signals`.
- When a connection changes, or a plugin that uses one, the cached pages of the Connection list are discarded. The
  Secret list's pages are discarded too, since that list shows which Secrets are in use.

The connection string in each entry is always masked, and neither a query's rows nor an API's response is logged.

:class:`~smarter.apps.backoffice.connection.apps.ConnectionConfig` imports this module when Django starts.
"""

from typing import Optional

from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver
from django.forms.models import model_to_dict
from smarter_types import SAMKinds

from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.common.mixins.helper_mixin import SmarterReadyState
from smarter.common.utils import mask_quoted_values, mask_url_paths
from smarter.lib import logging
from smarter.lib.django.listview_cache import connect_listview_cache
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.typing import SmarterDictType

from .models import (
    ApiConnection,
    SqlConnection,
)
from .signals import (
    api_connection_attempted,
    api_connection_failed,
    api_connection_query_attempted,
    api_connection_query_failed,
    api_connection_query_success,
    api_connection_success,
    sql_connection_attempted,
    sql_connection_failed,
    sql_connection_query_attempted,
    sql_connection_query_failed,
    sql_connection_query_success,
    sql_connection_success,
    sql_connection_validated,
)

logger = logging.getSmarterLogger(
    __name__, any_switches=[SmarterWaffleSwitches.RECEIVER_LOGGING, SmarterWaffleSwitches.CONNECTION_LOGGING]
)


# ------------------------------------------------------------------------------
# Django model receivers.
# ------------------------------------------------------------------------------
@receiver(post_save, sender=ApiConnection)
def handle_api_connection_saved(sender, instance, created, **kwargs):
    """
    Log that an ApiConnection was created or updated, and its whole row at DEBUG level.

    :param sender: The class that sent the signal.
    :param instance: The ApiConnection that was saved.
    :param created: True if the row was created, False if it was updated.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "ApiConnection %s %s",
        instance.name,
        "created" if created else "updated",
    )
    # the whole row is only for a developer tracing a flow, and SmarterFormattedText.json() is costly.
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("%s", SmarterFormattedText.json(model_to_dict(instance)))


@receiver(post_save, sender=SqlConnection)
def handle_sql_connection_saved(sender, instance: SqlConnection, created, **kwargs):
    """
    Log that a SqlConnection was created or updated, and its whole row at DEBUG level.

    :param sender: The class that sent the signal.
    :param instance: The SqlConnection that was saved.
    :param created: True if the row was created, False if it was updated.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    user_profile = str(instance.user_profile) if instance.user_profile else "(user_profile is missing)"
    logger.info(
        "SqlConnection %s %s for %s",
        instance.name,
        "created" if created else "updated",
        user_profile,
    )
    if logger.isEnabledFor(logging.DEBUG):
        logger.debug("%s", SmarterFormattedText.json(model_to_dict(instance)))


def masked_dict(dic: SmarterDictType) -> SmarterDictType:
    """
    Return a copy of Django database settings with the password masked.

    .. code-block:: python

        masked_dict({"USER": "smarter", "PASSWORD": "secret"})  # {"USER": "smarter", "PASSWORD": "********"}

    :param dic: The settings. They are not changed.
    :returns: A shallow copy, in which the value of ``PASSWORD``, if there is one, is replaced by asterisks.
    """
    masked = dic.copy()
    if "PASSWORD" in masked:
        masked["PASSWORD"] = "********"
    return masked


@receiver(sql_connection_attempted, dispatch_uid="sql_connection_attempted")
def handle_sql_connection_attempted(sender, connection: SqlConnection, **kwargs):
    """
    Log a SQL connection attempt, with the masked connection string.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s",
        connection.get_connection_string(),
    )


@receiver(sql_connection_success, dispatch_uid="sql_connection_success")
def handle_sql_connection_success(sender, connection: SqlConnection, **kwargs):
    """
    Log that a SQL connection succeeded and is ready.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s is %s",
        connection.get_connection_string(),
        SmarterReadyState.READY,
    )


@receiver(sql_connection_validated, dispatch_uid="sql_connection_validated")
def handle_sql_connection_validated(sender, connection: SqlConnection, **kwargs):
    """
    Log that a SQL connection was validated.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s",
        connection.get_connection_string(),
    )


@receiver(sql_connection_failed, dispatch_uid="sql_connection_failed")
def handle_sql_connection_failed(sender, connection: SqlConnection, error: str, **kwargs):
    """
    Log, at ERROR level, that a SQL connection failed.

    The receiver only logs the failure. The method that sent the signal reports it to its caller by returning None. The
    connection string is always masked, so that the password is never logged.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection that failed.
    :param error: Why it failed.
    :param kwargs: Other signal arguments, including ``stage``, the step that failed, e.g. ``"SSH connection"``.
    """
    stage = kwargs.get("stage", "connection")
    logger.error(
        "%s is %s - %s failed: %s",
        connection.get_connection_string(),
        SmarterReadyState.NOT_READY,
        stage,
        error,
    )


@receiver(sql_connection_query_attempted, dispatch_uid="sql_connection_query_attempted")
def handle_sql_connection_query_attempted(sender, connection: SqlConnection, sql: str, limit: int, **kwargs):
    """
    Log a SQL query attempt, with its row limit.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param sql: The SQL query, which is not logged: it can hold what a person typed.
    :param limit: The row limit of the query.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s - limit: %s",
        connection.get_connection_string(),
        limit,
    )


@receiver(sql_connection_query_success, dispatch_uid="sql_connection_query_success")
def handle_sql_connection_query_success(sender, connection: SqlConnection, sql: str, limit: int, **kwargs):
    """
    Log a successful SQL query, with its row limit.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param sql: The SQL query, which is not logged: it can hold what a person typed.
    :param limit: The row limit of the query.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s - limit: %s",
        connection.get_connection_string(),
        limit,
    )


@receiver(sql_connection_query_failed, dispatch_uid="sql_connection_query_failed")
def handle_sql_connection_query_failed(sender, connection: SqlConnection, sql: str, limit: int, error: str, **kwargs):
    """
    Log, at ERROR level, that a SQL query failed.

    The receiver only logs the failure. ``execute_query()``, which sent the signal, reports it to its caller by
    returning False.

    :param sender: The class that sent the signal.
    :param connection: The SqlConnection.
    :param sql: The SQL query, which is not logged: it can hold what a person typed.
    :param limit: The query's row limit, or None.
    :param error: The database's error message, logged without the values that it quotes.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.error(
        "%s - limit: %s - error: %s",
        connection.get_connection_string(),
        limit,
        mask_quoted_values(error),
    )


@receiver(api_connection_attempted, dispatch_uid="api_connection_attempted")
def handle_api_connection_attempted(sender, connection: ApiConnection, **kwargs):
    """
    Log an API connection attempt.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s",
        connection.get_connection_string(),
    )


@receiver(api_connection_success, dispatch_uid="api_connection_success")
def handle_api_connection_success(sender, connection: ApiConnection, **kwargs):
    """
    Log that an API connection succeeded and is ready.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s is %s",
        connection.get_connection_string(),
        SmarterReadyState.READY,
    )


@receiver(api_connection_failed, dispatch_uid="api_connection_failed")
def handle_api_connection_failed(sender, connection: ApiConnection, error: Optional[str] = None, **kwargs):
    """
    Log, at INFO level, that an API connection failed and is not ready.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param error: Why it failed, if known. It is not logged.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s is %s",
        connection.get_connection_string(),
        SmarterReadyState.NOT_READY,
    )


@receiver(api_connection_query_attempted, dispatch_uid="api_connection_query_attempted")
def handle_api_connection_query_attempted(sender, connection: ApiConnection, **kwargs):
    """
    Log an API query attempt.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s",
        connection.get_connection_string(),
    )


@receiver(api_connection_query_success, dispatch_uid="api_connection_query_success")
def handle_api_connection_query_success(sender, connection: ApiConnection, status_code: Optional[int] = None, **kwargs):
    """
    Log a successful API query, with its response's status.

    The response isn't logged: an api's response can hold personal data, and Smarter's log is
    shown to users in DEBUG mode.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param status_code: The response's HTTP status.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s - response: HTTP %s",
        connection.get_connection_string(),
        status_code,
    )


@receiver(api_connection_query_failed, dispatch_uid="api_connection_query_failed")
def handle_api_connection_query_failed(
    sender,
    connection: ApiConnection,
    status_code: Optional[int] = None,
    error: Optional[str] = None,
    **kwargs,
):
    """
    Log, at INFO level, a failed API query, with its response's status, if any, and why it failed.

    :param sender: The class that sent the signal.
    :param connection: The ApiConnection.
    :param status_code: The response's HTTP status, or None when there was no response.
    :param error: Why the query failed.
    :param kwargs: Other keyword arguments sent with the signal.
    """

    logger.info(
        "%s - response: HTTP %s - error: %s",
        connection.get_connection_string(),
        status_code,
        mask_url_paths(error) if error else None,
    )


# ------------------------------------------------------------------------------
# pre_delete signals for
#    ApiConnection,
#    SqlConnection,
# ------------------------------------------------------------------------------


@receiver(pre_delete, sender=ApiConnection)
def handle_api_connection_pre_delete(sender, instance, **kwargs):
    """
    Log that an ApiConnection is about to be deleted.

    :param sender: The class that sent the signal.
    :param instance: The ApiConnection being deleted.
    :param kwargs: Other keyword arguments sent with the signal.
    """
    logger.info(
        "ApiConnection %s deleting.",
        instance,
    )


@receiver(pre_delete, sender=SqlConnection)
def handle_sql_connection_pre_delete(sender, instance, **kwargs):
    """
    Log that a SqlConnection is about to be deleted.

    :param sender: The class that sent the signal.
    :param instance: The SqlConnection being deleted.
    :param kwargs: Other keyword arguments sent with the signal.
    """
    logger.info(
        "SqlConnection %s deleting.",
        instance,
    )


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Connection", "connection.ConnectionBase", "llmtool.PluginDataApi", "llmtool.PluginDataSql")
# the Secret list shows whether a Secret is in use, which depends on this app's resources.
connect_listview_cache(SAMKinds.SECRET.value, "connection.ConnectionBase")
