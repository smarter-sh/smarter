# pylint: disable=W0707,W0718
"""Account views for smarter api."""

from rest_framework.serializers import ModelSerializer

from smarter.apps.core.account.serializers import AccountSerializer
from smarter.apps.core.platform.api.token_authentication_helpers import (
    SmarterAdminAPIView,
    SmarterAdminListAPIView,
)
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])


class AccountViewBase(SmarterAdminAPIView):
    """Base class for account views."""

    serializer_class: type[ModelSerializer] = AccountSerializer


class AccountListViewBase(SmarterAdminListAPIView):
    """Base class for account list views."""

    serializer_class: type[ModelSerializer] = AccountSerializer
