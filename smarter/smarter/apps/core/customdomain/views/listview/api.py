# pylint: disable=W0613
"""
This module contains views to implement the React.

Custom Domain list view in the Smarter Dashboard.

A custom domain is owned, and shared, like every other Smarter resource: the
"owned" tab lists the user's own custom domains, and the "shared" tab those
that are shared with the user.

An llmclient that uses a custom domain depends on it (and LLMClient.custom_domain
cascades deletes), so a custom domain that an llmclient uses cannot be deleted.
Deleting a custom domain deletes the Smarter resource, not its AWS Route53 hosted zone.
"""

from django.db import models

from smarter.apps.core.account.api.web.listview import SmarterListApiView
from smarter.apps.core.account.api.web.listview.actions import (
    SmarterListActionRefusedError,
    SmarterListApiActionView,
    SmarterListApiCloneView,
    SmarterListApiDeleteView,
    SmarterListApiRenameView,
)
from smarter.apps.core.customdomain.const import CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.customdomain.serializers import CustomDomainListSerializer
from smarter.apps.core.platform.pagination import DEFAULT_SORT_FIELDS
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])

SORT_FIELDS = {
    **DEFAULT_SORT_FIELDS,
    "domainName": "domain_name",
    "llmclient": "llmclient__name",
    "awsHostedZoneId": "aws_hosted_zone_id",
    "verificationStatus": "verification_status",
}
"""The columns of the Custom Domain list that it may be sorted by, and the fields that sort them."""


class CustomDomainListApiView(SmarterListApiView):
    """
    Return the custom domains available to the authenticated user, for the.

    @smarter/custom-domain-list React app.

    :param request: Django HTTP request object.
    :type request: ASGIRequest
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments, including ``ownership_filter``: owned, shared or all.
    :type kwargs: dict

    :returns: The user, the Smarter admin, and a page of custom domains, as JSON.
    :rtype: JsonResponse
    """

    model = CustomDomain
    serializer_class = CustomDomainListSerializer
    listview_cache_kind = CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND
    sort_fields = SORT_FIELDS
    select_related = ("llmclient__user_profile__user",)


class CustomDomainListApiActionMixin(SmarterListApiActionView):
    """The custom domain list's resource, for its clone, rename and delete apis."""

    model = CustomDomain
    serializer_class = CustomDomainListSerializer
    id_kwarg = "custom_domain_id"
    kind_label = "Custom domain"


class CustomDomainListApiCloneView(CustomDomainListApiActionMixin, SmarterListApiCloneView):
    """Clone a custom domain that the user may read."""


class CustomDomainListApiDeleteView(CustomDomainListApiActionMixin, SmarterListApiDeleteView):
    """Delete a custom domain that the user owns, and that no LLMClient uses."""

    def delete_row(self, row: models.Model) -> str:
        """
        Delete a custom domain, unless an LLMClient uses it: deleting it would delete the LLMClient too.

        :param row: The custom domain.
        :returns: The message that confirms it.
        :raises SmarterListActionRefusedError: If an LLMClient uses it.
        """
        llmclient = getattr(row, "llmclient", None)
        if llmclient is not None:
            name = getattr(row, "name")
            raise SmarterListActionRefusedError(
                f"Custom domain {name} cannot be deleted, because LLMClient {llmclient.name} uses it."
            )
        return super().delete_row(row)


class CustomDomainListApiRenameView(CustomDomainListApiActionMixin, SmarterListApiRenameView):
    """Rename a custom domain that the user owns.

    This renames the Smarter resource, not its domain name.
    """
