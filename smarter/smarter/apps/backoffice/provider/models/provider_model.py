"""
The ``ProviderModel`` model: one of the LLMs that a Provider offers.

A :class:`ProviderModel` holds the model's name, its limits, e.g. its context window, and a ``supports_*`` flag for
each of its capabilities, e.g. tools. The checks of those capabilities are in
:mod:`smarter.apps.backoffice.provider.models.provider_model_verification`.
"""

from django.db import models

from smarter.lib.django.models import TimestampedModel

from .provider import Provider


class ProviderModel(TimestampedModel):
    """
    A model that a Provider offers, e.g. ``gpt-5`` or ``claude-sonnet-5-5``.

    Its ``supports_*`` flags say what it can do, e.g. tools, streaming or image input, and its verifications
    (:class:`ProviderModelVerification`) check them. One of a Provider's models may be its default.
    """

    class Meta:
        verbose_name = "Provider Model"
        verbose_name_plural = "Provider Models"
        constraints = [
            models.UniqueConstraint(fields=["provider", "name"], name="provider_providermodel_unique"),
        ]

    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, blank=False, null=False)
    name = models.CharField(max_length=255, blank=False, null=False)
    description = models.TextField(blank=True, null=True)

    # good things
    is_default = models.BooleanField(default=False, blank=False, null=False)
    is_active = models.BooleanField(default=False, blank=False, null=False)

    # bad things
    is_deprecated = models.BooleanField(default=False, blank=False, null=False)
    is_flagged = models.BooleanField(default=False, blank=False, null=False)
    is_suspended = models.BooleanField(default=False, blank=False, null=False)

    # model configuration
    max_completion_tokens = models.PositiveIntegerField(default=4096, blank=False, null=False)
    temperature = models.FloatField(default=0.7, blank=False, null=False)
    top_p = models.FloatField(default=1.0, blank=False, null=False)

    #: The most tokens that one request and its answer may hold together, or null when Smarter doesn't know it.
    #: ``initialize_providers`` reads it from the vendor's model listing, when the vendor reports it, and the
    #: harness writes it when the model rejects a request as longer than its window. See
    #: :mod:`smarter.apps.backoffice.harness.base.compaction`.
    #: Example: 200000
    context_window = models.PositiveIntegerField(blank=True, null=True, default=None)

    # verifiable features - defaults to True
    supports_text_input = models.BooleanField(default=True, blank=False, null=False)
    supports_text_generation = models.BooleanField(default=True, blank=False, null=False)
    supports_translation = models.BooleanField(default=True, blank=False, null=False)
    supports_summarization = models.BooleanField(default=True, blank=False, null=False)

    # verifiable features - defaults to False
    supports_streaming = models.BooleanField(default=False, blank=False, null=False)
    supports_tools = models.BooleanField(default=False, blank=False, null=False)
    supports_image_input = models.BooleanField(default=False, blank=False, null=False)
    supports_audio_input = models.BooleanField(default=False, blank=False, null=False)
    supports_embedding = models.BooleanField(default=False, blank=False, null=False)
    supports_fine_tuning = models.BooleanField(default=False, blank=False, null=False)
    supports_search = models.BooleanField(default=False, blank=False, null=False)
    supports_code_interpreter = models.BooleanField(default=False, blank=False, null=False)
    supports_image_generation = models.BooleanField(default=False, blank=False, null=False)
    supports_audio_generation = models.BooleanField(default=False, blank=False, null=False)

    def __str__(self) -> str:
        """String representation of the model."""
        return f"{self.provider.name} - {self.name}"


__all__ = ["ProviderModel"]
