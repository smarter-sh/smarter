# pylint: disable=W0613
"""
The API of the web console's Custom Domain list: it returns the rows, and performs the actions on each row.

A custom domain is owned and shared like every other Smarter resource. The list's "owned" tab shows the user's own
custom domains, and its "shared" tab the ones that others share with the user.

**What it provides**

- :class:`CustomDomainListApiView` returns a page of the list.
- :class:`CustomDomainListApiCloneView`, :class:`CustomDomainListApiRenameView` and
  :class:`CustomDomainListApiDeleteView` perform the actions of a row's menu.

The base classes in :mod:`smarter.apps.core.account.api.web.listview` implement the search, the pagination, the cache
and the permissions.

**Rules**

- A custom domain that an LLMClient uses cannot be deleted, because ``LLMClient.custom_domain`` cascades: deleting the
  domain would delete the LLMClient too.
- Deleting a custom domain deletes the Smarter resource and its ClusterIssuer, but not its DNS zone, e.g. an AWS
  Route53 hosted zone.
- Renaming a custom domain changes the name of the Smarter resource, not the domain name.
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
"""
The columns by which the Custom Domain list can be sorted, and the model field that each one sorts by.

The keys are the values that the ``ordering`` query parameter accepts, e.g. ``domainName``. They extend the columns
that every resource list has, :data:`~smarter.apps.core.platform.pagination.DEFAULT_SORT_FIELDS`.
"""


class CustomDomainListApiView(SmarterListApiView):
    """
    Returns a page of the custom domains that the signed-in user may read, to the console's Custom Domain list.

    The endpoint is ``/api/web/customdomain/listview/``, optionally followed by ``owned/``, ``shared/`` or ``all/``,
    which selects the tab. The response is JSON, with the ``user``, the Smarter ``admin``, the custom domains in
    ``objects``, each serialized by :class:`~smarter.apps.core.customdomain.serializers.CustomDomainListSerializer`,
    and the ``pagination``.

    The pages are cached per user. :mod:`smarter.apps.core.customdomain.receivers` invalidates them when a custom
    domain, one of its DNS records or an LLMClient changes.

    :class:`~smarter.apps.core.account.api.web.listview.SmarterListApiView` implements the query parameters, such as
    ``page``, ``search`` and ``ordering``. Besides the default columns, the list can be sorted by the columns in
    :data:`SORT_FIELDS`.
    """

    model = CustomDomain
    serializer_class = CustomDomainListSerializer
    listview_cache_kind = CUSTOM_DOMAIN_LISTVIEW_CACHE_KIND
    sort_fields = SORT_FIELDS
    select_related = ("llmclient__user_profile__user",)


class CustomDomainListApiActionMixin(SmarterListApiActionView):
    """
    What the clone, rename and delete endpoints of the Custom Domain list have in common.

    It names the model, the serializer of the response, the URL parameter that contains the custom domain's id, and
    the label that error messages use. Each of the three views combines it with the base class of its action, from
    :mod:`smarter.apps.core.account.api.web.listview.actions`.
    """

    model = CustomDomain
    serializer_class = CustomDomainListSerializer
    id_kwarg = "custom_domain_id"
    kind_label = "Custom domain"


class CustomDomainListApiCloneView(CustomDomainListApiActionMixin, SmarterListApiCloneView):
    """
    Copies a custom domain that the user may read to a new one that the user owns.

    The endpoint is ``/api/web/customdomain/clone/<custom_domain_id>/<new_name>/``. The response is the clone, as a
    row of the list, or ``404`` if the user may not read the custom domain.

    The base class is :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiCloneView`.
    """


class CustomDomainListApiDeleteView(CustomDomainListApiActionMixin, SmarterListApiDeleteView):
    """
    Deletes a custom domain that the user has ownership permission for, unless an LLMClient uses it.

    The endpoint is ``/api/web/customdomain/delete/<custom_domain_id>/``. The response is a confirmation, ``404`` if
    the user may not delete the custom domain, or ``400`` if an LLMClient uses it (:meth:`delete_row`).

    A Proxy that uses the domain does not prevent the deletion here, although it does in the broker's ``delete``
    command. The Proxy's ``custom_domain`` is then set to None.
    """

    def delete_row(self, row: models.Model) -> str:
        """
        Delete a custom domain, unless an LLMClient uses it.

        ``LLMClient.custom_domain`` cascades, so deleting the domain would delete the LLMClient too.

        :param row: The custom domain.
        :returns: The message that confirms the deletion.
        :raises SmarterListActionRefusedError: If an LLMClient uses the custom domain.
        """
        llmclient = getattr(row, "llmclient", None)
        if llmclient is not None:
            name = getattr(row, "name")
            raise SmarterListActionRefusedError(
                f"Custom domain {name} cannot be deleted, because LLMClient {llmclient.name} uses it."
            )
        return super().delete_row(row)


class CustomDomainListApiRenameView(CustomDomainListApiActionMixin, SmarterListApiRenameView):
    """
    Renames a custom domain that the user has ownership permission for.

    The endpoint is ``/api/web/customdomain/rename/<custom_domain_id>/<new_name>/``. The response is the renamed
    custom domain, as a row of the list.

    Only the name of the Smarter resource changes, which is what manifests refer to. The domain name, and everything
    in DNS, stays the same.
    """
