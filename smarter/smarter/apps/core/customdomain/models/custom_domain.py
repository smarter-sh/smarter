"""
The CustomDomain model: an organization's own internet domain, on which Smarter serves its applications.

By default, a deployed LLMClient has a host on the platform's domain. Most organizations prefer their own, such as
``support.example.com``. The organization registers ``example.com`` as a :class:`CustomDomain`, and delegates the
domain to Smarter, which can then create DNS records and TLS certificates for the hosts on it.

**What it provides**

- **The model**: :class:`CustomDomain` stores the domain, the id of its DNS zone, and the progress of its
  verification.
- **The verified domains**: :func:`get_cached_verified_domains` returns their names from the cache. Django's
  ``ALLOWED_HOSTS`` and the Proxy app read the list while they handle a request.
- **The default name**: :func:`custom_domain_name` derives a resource name from a domain name.
"""

import re
from datetime import datetime
from typing import Optional

from cache_results import cache_results
from django.db import models, transaction
from django.utils import timezone

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    UserProfile,
)
from smarter.apps.core.customdomain.signals import (
    custom_domain_verification_status_changed,
)
from smarter.lib import logging
from smarter.lib.django.validators import SmarterValidator
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.CUSTOM_DOMAIN_LOGGING])


@cache_results()
def get_cached_verified_domains() -> list[str]:
    """
    Return the domain names of all verified custom domains, of every account.

    The result is cached. :meth:`CustomDomain.set_verification_status` invalidates the cache, and so do the receivers
    that run when a CustomDomain is saved or deleted (:mod:`smarter.apps.core.customdomain.receivers`).

    :returns: The domain names, e.g. ``["example.com"]``.
    """
    return list(
        CustomDomain.objects.filter(verification_status=CustomDomain.VerificationStatusChoices.VERIFIED).values_list(
            "domain_name", flat=True
        )
    )


def custom_domain_name(domain_name: str) -> str:
    """
    Return the default resource name of a custom domain: its domain name in snake_case.

    :param domain_name: The domain, e.g. ``llmclient.example.com``.
    :returns: The name, e.g. ``llmclient_example_com``.
    """
    return re.sub(r"[^a-z0-9]+", "_", domain_name.lower()).strip("_")


class CustomDomain(MetaDataWithOwnershipModel):
    """
    An internet domain that belongs to a user's organization, on which Smarter may serve that user's applications.

    By default, an LLMClient that is deployed on Smarter has an address on the platform's own domain. Most
    organizations want their customers, employees or students to see their own name instead. Each application then has
    an address of its own under the custom domain. In practice:

    - a company registers ``example.com``, and its help desk's LLMClient, ``support``, answers at
      ``support.example.com``;
    - a university registers ``ai.example.edu``, and its students call the Proxies ``openai`` and ``anthropic`` at
      ``openai.ai.example.edu`` and ``anthropic.ai.example.edu``;
    - a consultant registers ``clinic.example``, which belongs to a client, for one application.

    Any number of Proxies can share a domain, but at most one LLMClient can use it.

    **The organization keeps the domain**

    Registering a CustomDomain doesn't buy or transfer a domain. The organization already owns it, at a registrar of
    its choice, and delegates it to Smarter: it copies the name servers that Smarter gives it into the domain's NS
    records. Only somebody who controls the domain can do that, so the delegation is also the proof of ownership. From
    then on, Smarter can create the domain's DNS records and TLS certificates without any further work by the
    organization.

    **From registration to use**

    1. ``smarter apply`` creates a CustomDomain from a manifest.
    2. ``smarter deploy`` registers the domain, which creates its DNS zone.
    3. The organization changes the NS records at its registrar, and Smarter checks periodically whether the change
       has taken effect.
    4. The domain is verified, and :data:`~smarter.apps.core.customdomain.signals.custom_domain_verified` is sent.
       Every resource that refers to the domain, as ``LLMClient.custom_domain`` does, is then deployed on it.

    **Ownership**

    Like every Smarter resource, a CustomDomain belongs to a :class:`~smarter.apps.core.account.models.UserProfile`,
    has a name, a description, a version, tags and annotations, and may be shared. Two owners can each have a
    CustomDomain of the same domain, because only ``name`` is unique, per owner.
    :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` prevents a conflict
    between accounts: it refuses to register a domain that another account has.

    **Verification**

    ``verification_status`` tracks the domain through verification: Not Verified, Verifying, Verified or Failed. A
    domain is Verified when its NS records are delegated to its DNS zone, and its cert-manager ClusterIssuer is Ready
    (:mod:`smarter.apps.core.customdomain.cluster_issuer`). ``verified_at`` records when, and ``verification_message``
    the step that is incomplete. Resources are served only on verified domains.

    Change the status only with :meth:`set_verification_status`, which also invalidates the caches that depend on it.

    **Example**

    .. code-block:: python

        custom_domain = CustomDomain.objects.create(user_profile=user_profile, domain_name="llmclient.example.com")
        custom_domain.name  # "llmclient_example_com"
        custom_domain.is_verified  # False

        custom_domain.set_verification_status(CustomDomain.VerificationStatusChoices.VERIFIED)
        CustomDomain.get_verified_domains()  # ["llmclient.example.com"]
    """

    # pylint: disable=C0115
    class Meta:
        verbose_name_plural = "Custom Domains"
        constraints = [
            models.UniqueConstraint(fields=["user_profile", "name"], name="customdomain_customdomain_unique"),
        ]

    objects = MetaDataWithOwnershipModelManager()

    #: The AWS Hosted Zone ID associated with this custom domain. This ID is used for DNS management via AWS Route 53.
    #: Example: "Z1234567890ABCDEF"
    #: Blank until ``smarter deploy`` registers the domain with AWS.
    aws_hosted_zone_id = models.CharField(max_length=255, blank=True, default="")

    #: The custom domain name for the LLMClient. This should be a valid DNS hostname.
    #: Example: "llmclient.example.com"
    domain_name = models.CharField(max_length=255)

    class VerificationStatusChoices(models.TextChoices):
        """
        The state of a custom domain's verification: whether Smarter can serve applications on it.

        Anybody can type a domain name into a manifest. Verification confirms that the organization controls the
        domain, because only its owner can delegate it to Smarter, and that Smarter can issue TLS certificates for it.

        - ``NOT_VERIFIED``: the domain has not been registered yet. This is the default. The next step is ``smarter
          deploy``.
        - ``VERIFYING``: the domain is registered, and Smarter checks periodically whether it is delegated. The
          organization must change the domain's NS records at its registrar, if it hasn't done so.
        - ``VERIFIED``: the domain is delegated, and its certificate issuer is Ready. Resources are served on the
          domain.
        - ``FAILED``: the domain was still not verified at the last check, or cannot be verified because it is not
          registered. ``verification_message`` contains the reason. Smarter makes no further checks until the domain
          is deployed again, or an administrator runs ``manage.py verify_custom_domain``.

        The :func:`~smarter.apps.core.customdomain.tasks.register_custom_domain.register_custom_domain` and
        :func:`~smarter.apps.core.customdomain.tasks.verify_custom_domain.verify_custom_domain` tasks set the status.
        """

        NOT_VERIFIED = "Not Verified", "Not Verified"
        VERIFYING = "Verifying", "Verifying"
        VERIFIED = "Verified", "Verified"
        FAILED = "Failed", "Failed"

    #: Where the custom domain is in verification. A domain is Verified when its NS records are
    #: delegated to its Route53 hosted zone, and its certificate issuer is Ready.
    verification_status = models.CharField(
        max_length=32,
        choices=VerificationStatusChoices,
        default=VerificationStatusChoices.NOT_VERIFIED,
    )

    #: When the custom domain was last verified, or None if it is not verified.
    verified_at = models.DateTimeField(blank=True, null=True)

    #: Why the custom domain is not verified yet, or why its verification failed: the verification
    #: step that is blocking it. Blank once it is verified.
    verification_message = models.CharField(max_length=1024, blank=True, default="")

    @property
    def is_verified(self) -> bool:
        """
        Whether the custom domain is verified, and resources can therefore be served on it.

        :returns: True if ``verification_status`` is ``Verified``.
        """
        return self.verification_status == self.VerificationStatusChoices.VERIFIED

    def set_verification_status(self, status: str, message: str = "") -> None:
        """
        Save a new verification status, and announce the change.

        The method sets ``verified_at`` to the current time if the status is Verified, and to None otherwise. It
        invalidates the cached list of verified domains, and sends
        :data:`~smarter.apps.core.customdomain.signals.custom_domain_verification_status_changed`, so that the lists
        that show the status invalidate their cached pages. The row is saved with ``update()``, which sends no
        ``post_save`` signal.

        :param status: One of :class:`VerificationStatusChoices`.
        :param message: The reason that the domain is not verified, of which the first 1024 characters are kept. It is
            discarded if the status is Verified.
        """
        verified_at: Optional[datetime] = None
        if status == self.VerificationStatusChoices.VERIFIED:
            verified_at = timezone.now()
            message = ""
        self.verification_status = status
        self.verified_at = verified_at
        self.verification_message = message[:1024]
        CustomDomain.objects.filter(pk=self.pk).update(
            verification_status=self.verification_status,
            verified_at=self.verified_at,
            verification_message=self.verification_message,
        )
        get_cached_verified_domains.invalidate()  # type: ignore[attr-defined]
        # update() sends no post_save, so the lists that show the verification status are told here.
        custom_domain_verification_status_changed.send(
            sender=self.__class__,
            custom_domain_id=self.pk,
            verification_status=self.verification_status,
        )

    @classmethod
    def get_verified_domains(cls) -> list[str]:
        """
        Return the domain names of all verified custom domains, from the cache if possible.

        :returns: The domain names. See :func:`get_cached_verified_domains`.
        """
        return get_cached_verified_domains()

    def clone(
        self,
        new_name: Optional[str] = None,
        new_version: Optional[str] = None,
        user_profile: Optional[UserProfile] = None,
    ) -> "CustomDomain":
        """
        Save a copy of this custom domain, with a new name, version or owner.

        A copy in the same account refers to the same DNS zone, and is as verified as the original. A copy in another
        account is neither registered nor verified, because verification is the proof that an organization controls the
        domain, and that proof must not pass to another organization.

        :param new_name: The copy's name. See
            :meth:`~smarter.apps.core.account.models.MetaDataWithOwnershipModel.clone`.
        :param new_version: The copy's version. Defaults to this version.
        :param user_profile: The copy's owner. Defaults to this owner.
        :returns: The copy.
        """
        # the copy must never be visible as verified in another account, not even briefly.
        with transaction.atomic():
            copy: CustomDomain = super().clone(  # type: ignore[assignment]
                new_name=new_name, new_version=new_version, user_profile=user_profile
            )
            if copy.user_profile.account_id != self.user_profile.account_id:  # type: ignore[attr-defined]
                copy.aws_hosted_zone_id = ""
                copy.verification_status = self.VerificationStatusChoices.NOT_VERIFIED
                copy.verified_at = None
                copy.verification_message = ""
                copy.save()
        return copy

    def save(self, *args, **kwargs):
        """
        Validate the domain name, and save the custom domain.

        A custom domain that has no name is named after its domain, by :func:`custom_domain_name`.

        :param args: Positional arguments of Django's ``save()``.
        :param kwargs: Keyword arguments of Django's ``save()``.
        :raises SmarterValueError: If the domain name is not a valid host name.
        """
        if self.domain_name:
            SmarterValidator.validate_domain(self.domain_name)
            if not self.name:
                self.name = custom_domain_name(self.domain_name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        """
        Return the domain name.

        :returns: The name, or ``undefined`` if it isn't set.
        """
        return str(self.domain_name) if self.domain_name else "undefined"


__all__ = [
    "CustomDomain",
    "custom_domain_name",
    "get_cached_verified_domains",
]
