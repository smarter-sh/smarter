"""ProxyRequestRecord model: one row per request that a Proxy handles, for its usage reports."""

from decimal import Decimal

from django.db import models

from smarter.apps.account.models import Account, UserProfile
from smarter.apps.proxy.models.proxy import Proxy
from smarter.lib.django.models import TimestampedModel


class ProxyRequestRecord(TimestampedModel):
    """
    One request that a Proxy forwarded, refused, or could not forward.

    It says who sent the request, with which Smarter API key, and the tokens and cost that it used.

    The Proxy's usage reports (:mod:`smarter.apps.proxy.reports.usage`) are built from these rows. Charges can't answer
    them: a request's charges to its Proxy, its caller, the caller's account and its API key are separate rows, with
    nothing to tie them together. A row keeps the caller's username and the key's name, so that it still reads
    after the user or the key is deleted. It never keeps a body, a header or a key's token.

    Rows are written by :func:`~smarter.apps.proxy.tasks.reports.usage.record_proxy_request`, which
    :class:`~smarter.apps.proxy.services.ProxyForwarder` queues for every request.
    """

    proxy = models.ForeignKey(Proxy, on_delete=models.CASCADE, related_name="request_records")
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    user_profile = models.ForeignKey(UserProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    username = models.CharField(max_length=150, blank=True, default="", help_text="The caller's username.")
    key_id = models.UUIDField(
        null=True,
        blank=True,
        db_index=True,
        help_text="The key_id of the Smarter API key that sent the request, or null, e.g. for the web console.",
    )
    key_name = models.CharField(max_length=255, blank=True, default="", help_text="The API key's name.")
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=255, help_text="The path, relative to the Proxy's base URL.")
    status = models.PositiveSmallIntegerField(help_text="The provider's HTTP status, or the Proxy's own error status.")
    model = models.CharField(max_length=255, blank=True, default="", help_text="The model that answered.")
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("0"), help_text="In USD.")
    elapsed_ms = models.PositiveIntegerField(default=0, help_text="How long the request took, in milliseconds.")

    class Meta:
        indexes = [
            models.Index(fields=["proxy", "created_at"], name="proxy_record_proxy_created"),
            models.Index(fields=["proxy", "account", "created_at"], name="proxy_record_account_created"),
        ]

    def __str__(self) -> str:
        return f"{self.proxy_id} {self.method} {self.path} {self.status}"  # type: ignore[attr-defined]
