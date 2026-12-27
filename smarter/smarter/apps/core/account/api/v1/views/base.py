# pylint: disable=W0707,W0718
"""
The base classes of the account REST api's views that only superusers may call.

The views of accounts, contacts, users and user profiles derive from the two classes in this module, which add a
default serializer to :class:`~smarter.apps.core.account.api.token_authentication_helpers.SmarterAdminAPIView` and
:class:`~smarter.apps.core.account.api.token_authentication_helpers.SmarterAdminListAPIView`. Those two classes
authenticate the request, by an api key or a session, and refuse anyone who isn't a superuser with ``403``.

The views that any user may call for their own data, in :mod:`smarter.apps.core.account.api.v1.views.usage` and
:mod:`smarter.apps.core.account.api.v1.views.data_export`, don't use these classes.
"""

from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.apps.core.account.serializers import AccountSerializer
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class AccountViewBase(SmarterAdminAPIView):
    """
    The base class of the account REST api's views of a single object, which only superusers may call.

    :class:`~smarter.apps.core.account.api.v1.views.account.AccountView`,
    :class:`~smarter.apps.core.account.api.v1.views.user.UserView` and their siblings derive from it, and implement
    the HTTP methods. The default ``serializer_class`` is the Account's, which a view of another model may override.
    The views build their responses from the models of :mod:`smarter.apps.core.account.contract.models`, not from the
    serializer.
    """

    serializer_class: type[ModelSerializer] = AccountSerializer


class AccountListViewBase(SmarterAdminListAPIView):
    """
    The base class of the account REST api's list views, which only superusers may call.

    :class:`~smarter.apps.core.account.api.v1.views.account.AccountListView` and its siblings derive from it, and
    implement ``get_queryset()``. The default ``serializer_class`` is the Account's, which a view of another model may
    override. The views build their rows from the models of :mod:`smarter.apps.core.account.contract.models`, not from
    the serializer.
    """

    serializer_class: type[ModelSerializer] = AccountSerializer
