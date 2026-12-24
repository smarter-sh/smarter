"""
The Provider app's signal receivers: they queue verifications, log changes, and keep the Provider list's cache fresh.

Django connects them when the app is ready
(:class:`~smarter.apps.core.platform.app_config.SmarterAppConfig` imports this module):

- ``provider_verification_requested`` and ``model_verification_requested`` queue the Celery task that verifies a
  Provider or a model, through :mod:`smarter.apps.backoffice.provider.tasks.queue`;
- a ProviderModel's ``post_save`` requests its verification when the model is created, or when one of its
  ``supports_*`` fields is turned on;
- the other receivers log what happened: a verification's result, a Provider's change of state (activated,
  suspended, deprecated, flagged and their reverses), a save, an embedding's start, success or failure. They log only
  while the ``RECEIVER_LOGGING`` waffle switch is on;
- :func:`~smarter.lib.django.listview_cache.connect_listview_cache` drops the web console's cached pages of the Provider
  list when a Provider, a Proxy or a Secret, which the list shows, changes.
"""

# pylint: disable=W0613

from datetime import date
from typing import Optional, Union, cast

from django.db.models.signals import post_save
from django.dispatch import receiver

from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.listview_cache import connect_listview_cache

from .models import (
    Provider,
    ProviderModel,
    ProviderModelVerification,
    ProviderVerification,
)
from .signals import (
    embed_failed,
    embed_started,
    embed_success,
    llm_context_compacted,
    llm_context_compaction_failed,
    llm_request_retried,
    model_verification_failure,
    model_verification_requested,
    model_verification_success,
    provider_activated,
    provider_billing_failed,
    provider_billing_read,
    provider_deactivated,
    provider_deprecated,
    provider_flagged,
    provider_suspended,
    provider_undeprecated,
    provider_unflagged,
    provider_unsuspended,
    provider_verification_failure,
    provider_verification_requested,
    provider_verification_success,
)


def should_log(level):
    """Return whether this module logs: while the RECEIVER_LOGGING waffle switch is on."""
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.RECEIVER_LOGGING)


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


# ------------------------------------------------------------------------------
# Model verification handlers
@receiver(model_verification_requested, dispatch_uid="model_verification_requested_receiver")
def handle_model_verification_requested(sender, instance: ProviderModel, **kwargs):
    """
    Queue the Celery task that verifies a provider model.

    :param sender: The signal's sender.
    :param instance: The ProviderModel to verify.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Model verification requested for model: %s", instance.name)

    # pylint: disable=C0415
    from .tasks.queue import queue_verify_provider_model

    queue_verify_provider_model(instance)


@receiver(model_verification_success, dispatch_uid="model_verification_success_receiver")
def handle_model_verification_success(
    sender,
    provider_model: Optional[ProviderModel] = None,
    provider_model_verification: Optional[ProviderModelVerification] = None,
    **kwargs,
):
    """
    Log that a provider model's verification succeeded.

    :param sender: The signal's sender.
    :param provider_model: The ProviderModel; taken from ``provider_model_verification`` when
        not given.
    :param provider_model_verification: The verification that succeeded, if known.
    :param kwargs: Other signal arguments, not used.
    """
    if provider_model_verification:
        if not provider_model:
            # the ForeignKey is non-null, but pyright cannot see a ForeignKey's type.
            provider_model = cast(ProviderModel, provider_model_verification.provider_model)
        logger.info(
            "Model verification successful for model: %s with verification: %s",
            provider_model.name,
            provider_model_verification.verification_type,
        )
    elif provider_model:
        logger.info("Model verification successful for model: %s", provider_model.name)
    else:
        logger.info("Model verification successful for an unknown model for an unknown reason")


@receiver(model_verification_failure, dispatch_uid="model_verification_failure_receiver")
def handle_model_verification_failure(
    sender,
    provider_model: Union[ProviderModel, None] = None,
    provider_model_verification: Union[ProviderModelVerification, None] = None,
    **kwargs,
):
    """
    Log that a provider model's verification failed.

    A failed check is the provider's answer about the model, e.g. that a listed image model can't chat, and the
    platform deactivates the model, which nobody needs to fix. So a failed check is a WARNING, and the model's
    own failure, which always follows one, an INFO that says it was deactivated (#1299).

    :param sender: The signal's sender.
    :param provider_model: The ProviderModel; taken from ``provider_model_verification`` when
        not given.
    :param provider_model_verification: The verification that failed, if known.
    :param kwargs: Other signal arguments, not used.
    """
    if provider_model_verification:
        if not provider_model:
            # the ForeignKey is non-null, but pyright cannot see a ForeignKey's type.
            provider_model = cast(ProviderModel, provider_model_verification.provider_model)
        logger.warning(
            "Model verification failed for model: %s with verification: %s",
            provider_model.name if provider_model else "Unknown",
            provider_model_verification.verification_type if provider_model_verification else "Unknown",
        )
    elif provider_model:
        logger.info("Model verification failed for model: %s, so it is deactivated", provider_model.name)
    else:
        logger.warning("Model verification failed for an unknown model for an unknown reason")


# ------------------------------------------------------------------------------

# ------------------------------------------------------------------------------
# Provider handlers
# ------------------------------------------------------------------------------


@receiver(provider_verification_requested, dispatch_uid="verification_requested_receiver")
def handle_provider_verification_requested(sender, instance: Provider, **kwargs):
    """
    Queue the Celery task that verifies a provider.

    :param sender: The signal's sender.
    :param instance: The Provider to verify.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Test requested for provider: %s", instance.name)

    # pylint: disable=C0415
    from .tasks.queue import queue_verify_provider

    queue_verify_provider(instance)


@receiver(provider_verification_success, dispatch_uid="verification_success_receiver")
def handle_provider_verification_success(
    sender, provider: Optional[Provider] = None, provider_verification: Optional[ProviderVerification] = None, **kwargs
):
    """
    Log that a provider's verification succeeded.

    :param sender: The signal's sender.
    :param provider: The Provider; taken from ``provider_verification`` when not given.
    :param provider_verification: The verification that succeeded, if known.
    :param kwargs: Other signal arguments, not used.
    """
    if provider_verification:
        if not provider:
            # the ForeignKey is non-null, but pyright cannot see a ForeignKey's type.
            provider = cast(Provider, provider_verification.provider)
        logger.info(
            "Test passed for provider: %s with verification: %s",
            provider.name,
            provider_verification.verification_type,
        )
    elif provider:
        logger.info("Test passed for provider: %s", provider.name)
    else:
        logger.info("Test passed for an unknown provider for an unknown reason")


@receiver(provider_verification_failure, dispatch_uid="verification_failure_receiver")
def handle_provider_verification_failure(
    sender, provider: Optional[Provider] = None, provider_verification: Optional[ProviderVerification] = None, **kwargs
):
    """
    Log that a provider's verification failed.

    :param sender: The signal's sender.
    :param provider: The Provider; taken from ``provider_verification`` when not given.
    :param provider_verification: The verification that failed, if known.
    :param kwargs: Other signal arguments, not used.
    """
    if provider_verification:
        if not provider:
            # the ForeignKey is non-null, but pyright cannot see a ForeignKey's type.
            provider = cast(Provider, provider_verification.provider)
        logger.error(
            "Test failed for provider: %s with verification: %s",
            provider.name,
            provider_verification.verification_type,
        )
    elif provider:
        logger.error("Test failed for provider: %s", provider.name)
    else:
        logger.error("Test failed for an unknown provider for an unknown reason")


@receiver(provider_deactivated, dispatch_uid="provider_deactivated_receiver")
def handle_provider_deactivated(sender, instance: Provider, **kwargs):
    """
    Log that a provider was deactivated.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider deactivated: %s", instance.name)


@receiver(provider_activated, dispatch_uid="provider_activated_receiver")
def handle_provider_activated(sender, instance: Provider, **kwargs):
    """
    Log that a provider was activated.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider activated: %s", instance.name)


@receiver(provider_activated, dispatch_uid="provider_verified_receiver")
def handle_provider_verified(sender, instance: Provider, **kwargs):
    """
    Log that a provider was verified.

    This receiver is connected to the ``provider_activated`` signal.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider verified: %s", instance.name)


@receiver(provider_suspended, dispatch_uid="provider_suspended_receiver")
def handle_provider_suspended(sender, instance: Provider, **kwargs):
    """
    Log that a provider was suspended.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider suspended: %s", instance.name)


@receiver(provider_unsuspended, dispatch_uid="provider_unsuspended_receiver")
def handle_provider_unsuspended(sender, instance: Provider, **kwargs):
    """
    Log that a provider was unsuspended.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider unsuspended: %s", instance.name)


@receiver(provider_deprecated, dispatch_uid="provider_deprecated_receiver")
def handle_provider_deprecated(sender, instance: Provider, **kwargs):
    """
    Log that a provider was deprecated.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider deprecated: %s", instance.name)


@receiver(provider_undeprecated, dispatch_uid="provider_undeprecated_receiver")
def handle_provider_undeprecated(sender, instance: Provider, **kwargs):
    """
    Log that a provider was undeprecated.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider undeprecated: %s", instance.name)


@receiver(provider_flagged, dispatch_uid="provider_flagged_receiver")
def handle_provider_flagged(sender, instance: Provider, **kwargs):
    """
    Log that a provider was flagged.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider flagged: %s", instance.name)


@receiver(provider_unflagged, dispatch_uid="provider_unflagged_receiver")
def handle_provider_unflagged(sender, instance: Provider, **kwargs):
    """
    Log that a provider was unflagged.

    :param sender: The signal's sender.
    :param instance: The Provider.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider unflagged: %s", instance.name)


@receiver(post_save, sender=Provider)
def log_provider_save(sender, instance: Provider, created: bool, **kwargs):
    """
    Log that a provider was created or updated.

    :param sender: The Provider model class.
    :param instance: The saved Provider.
    :param created: True if the Provider was created, False if it was updated.
    :param kwargs: Other signal arguments, not used.
    """
    if created:
        logger.info("Created Provider: %s", instance.name)
    else:
        logger.info("Updated Provider: %s", instance.name)


# ------------------------------------------------------------------------------
# Provider Model handlers
# ------------------------------------------------------------------------------


@receiver(post_save, sender=ProviderModel)
def provider_model_save(sender, instance: ProviderModel, created: bool, **kwargs):
    """
    Log when a provider model, of any kind, e.g. a chat, embedding or speech model, is saved.

    Sends ``model_verification_requested`` when the model is created. On an update, it sends it
    when a ``supports_*`` field is true on the instance but false on the model's database row.

    :param sender: The ProviderModel model class.
    :param instance: The saved ProviderModel.
    :param created: True if the ProviderModel was created, False if it was updated.
    :param kwargs: Other signal arguments, not used.
    """
    # pylint: disable=W0212
    supports_fields = [f.name for f in instance._meta.fields if f.name.startswith("supports_")]

    # determine whether we need to run verifications
    if created:
        logger.info("Created ProviderModel: %s for Provider: %s", instance.name, instance.provider.name)
        model_verification_requested.send(
            sender=ProviderModel,
            instance=instance,
            provider=instance.provider,
        )
    else:
        logger.info("Updated ProviderModel: %s for Provider: %s", instance.name, instance.provider.name)
        try:
            old_instance = sender.objects.get(pk=instance.pk)
            for field in supports_fields:
                old_value = getattr(old_instance, field)
                new_value = getattr(instance, field)
                if not old_value and new_value:
                    model_verification_requested.send(
                        sender=ProviderModel,
                        instance=instance,
                        provider=instance.provider,
                    )
                    break
        except sender.DoesNotExist:
            pass


# ------------------------------------------------------------------------------
# Provider Model Verification handlers
# ------------------------------------------------------------------------------


@receiver(post_save, sender=ProviderModelVerification)
def provider_model_verification_save(sender, instance: ProviderModelVerification, created: bool, **kwargs):
    """
    Log when a provider model verification is saved.

    :param sender: The ProviderModelVerification model class.
    :param instance: The saved ProviderModelVerification.
    :param created: True if the verification was created, False if it was updated.
    :param kwargs: Other signal arguments, not used.
    """
    if created:
        logger.info(
            "Created Model Verification: %s for Provider Model: %s",
            instance.verification_type,
            instance.provider_model.name,
        )
    else:
        logger.info(
            "Updated Model Verification: %s for Provider Model: %s",
            instance.verification_type,
            instance.provider_model.name,
        )


@receiver(embed_started)
def handle_embed_started(sender, backend, provider, user_profile, **kwargs):
    """
    Log that an embedding request started.

    :param sender: The signal's sender.
    :param backend: The embedding backend.
    :param provider: The embedding provider.
    :param user_profile: The user profile that made the request.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info(
        "embed started for backend: %s, provider: %s, user_profile: %s",
        backend,
        provider,
        user_profile,
    )


@receiver(embed_success)
def handle_embed_success(sender, backend, provider, user_profile, **kwargs):
    """
    Log that an embedding request succeeded.

    :param sender: The signal's sender.
    :param backend: The embedding backend.
    :param provider: The embedding provider.
    :param user_profile: The user profile that made the request.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info(
        "embed succeeded for backend: %s, provider: %s, user_profile: %s",
        backend,
        provider,
        user_profile,
    )


@receiver(embed_failed)
def handle_embed_failed(sender, backend, provider, user_profile, **kwargs):
    """
    Log that an embedding request failed.

    :param sender: The signal's sender.
    :param backend: The embedding backend.
    :param provider: The embedding provider.
    :param user_profile: The user profile that made the request.
    :param kwargs: Other signal arguments, not used.
    """
    logger.error(
        "embed failed for backend: %s, provider: %s, user_profile: %s",
        backend,
        provider,
        user_profile,
    )


@receiver(llm_request_retried, dispatch_uid="llm_request_retried")
def handle_llm_request_retried(sender, provider_name: Optional[str], model: str, parameter: str, retry: str, **kwargs):
    """
    Log, at INFO, a request that a Provider's model rejected, and that the harness sent again.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model that rejected the request.
    :param parameter: What it rejected, e.g. ``temperature``.
    :param retry: How the request is sent again, e.g. ``default_temperature``.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider %s: model %s rejected %s, retrying: %s", provider_name, model, parameter, retry)


@receiver(llm_context_compacted, dispatch_uid="llm_context_compacted")
def handle_llm_context_compacted(
    sender,
    provider_name: Optional[str],
    model: str,
    prompt_id: Optional[int],
    trigger: str,
    tokens_before: int,
    tokens_after: int,
    summarized_messages: int,
    cleared_results: int,
    **kwargs,
):
    """
    Log, at INFO, a conversation that the harness compacted: its counts, never its text.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model of the request that was compacted.
    :param prompt_id: The chat session's Prompt id.
    :param trigger: Why, ``threshold`` or ``overflow``.
    :param tokens_before: The request's estimated tokens before.
    :param tokens_after: Its estimated tokens after.
    :param summarized_messages: How many messages the summary covers.
    :param cleared_results: How many tool results are cleared.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info(
        "Provider %s: compacted prompt %s for model %s (%s): about %s tokens to %s, %s messages summarized, "
        "%s tool results cleared",
        provider_name,
        prompt_id,
        model,
        trigger,
        tokens_before,
        tokens_after,
        summarized_messages,
        cleared_results,
    )


@receiver(llm_context_compaction_failed, dispatch_uid="llm_context_compaction_failed")
def handle_llm_context_compaction_failed(
    sender, provider_name: Optional[str], model: str, prompt_id: Optional[int], error: str, **kwargs
):
    """
    Log, at WARNING, a conversation that the harness failed to summarize, whose oldest turns are cut instead.

    :param sender: The signal's sender.
    :param provider_name: The Provider's name.
    :param model: The model that was to write the summary.
    :param prompt_id: The chat session's Prompt id.
    :param error: Why it failed.
    :param kwargs: Other signal arguments, not used.
    """
    logger.warning(
        "Provider %s: failed to summarize prompt %s with model %s, so its oldest turns are cut: %s",
        provider_name,
        prompt_id,
        model,
        error,
    )


@receiver(provider_billing_read, dispatch_uid="provider_billing_read")
def handle_provider_billing_read(sender, provider: Provider, vendor: str, start: date, end: date, **kwargs):
    """
    Log, at INFO, a read of what a Provider's vendor billed.

    :param sender: The signal's sender.
    :param provider: The Provider.
    :param vendor: The vendor whose api was read.
    :param start: The range's first day.
    :param end: The range's last day.
    :param kwargs: Other signal arguments, not used.
    """
    logger.info("Provider %s: read the %s billing from %s to %s", provider.name, vendor, start, end)


@receiver(provider_billing_failed, dispatch_uid="provider_billing_failed")
def handle_provider_billing_failed(sender, provider: Provider, vendor: str, error: str, **kwargs):
    """
    Log, at WARNING, a read of a Provider's billing that failed.

    The error's message comes from the vendor's response, so it isn't logged: the report shows it to the superuser.

    :param sender: The signal's sender.
    :param provider: The Provider.
    :param vendor: The vendor, or an empty string.
    :param error: The error's message.
    :param kwargs: Other signal arguments, not used.
    """
    logger.warning("Provider %s: its %s billing could not be read", provider.name, vendor or "unknown")


# the list view's cached pages are stale when the resources that it shows change. See smarter.apps.core.account.api.web.listview.
connect_listview_cache("Provider", "provider.Provider", "proxy.Proxy", "secret.Secret")
