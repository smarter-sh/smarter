# pylint: disable=W0613,C0115,R0913
"""
The verification of a Provider: the checks that it must pass before LLMClients may use it.

:func:`verify_provider` runs them, in a Celery task (:mod:`smarter.apps.backoffice.provider.tasks.verify`), and
activates a Provider that passes or deactivates one that fails. It stops at the first check that fails:

1. the API answers, and accepts the API key;
2. the Provider has a logo;
3. its contact email address and its support email address are verified;
4. its website, terms of service, documentation and privacy policy urls each return the page they should;
5. the terms of service were accepted;
6. the environment holds a production API key.

Each check is a function of its own. It records its result as a
:class:`~smarter.apps.backoffice.provider.models.ProviderVerification`, and is skipped while its last success is still
valid, which is for ``VERIFICATION_LIFETIME`` seconds. The verification of a Provider's models is separate: see
:mod:`smarter.apps.backoffice.provider.verification.provider_model`.
"""

from smarter.apps.backoffice.provider.models import (
    Provider,
    ProviderStatus,
    ProviderVerificationTypes,
)
from smarter.apps.backoffice.provider.signals import (
    provider_verification_failure,
    provider_verification_success,
)
from smarter.apps.backoffice.provider.utils import (
    get_provider_verification_for_type,
    set_provider_verification,
    test_web_page,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django import waffle


def should_log(level):
    """
    Return whether this module logs: while the PROVIDER_LOGGING or PLUGIN_LOGGING waffle switch is on.

    :param level: The level of the message, not used.
    :returns: True if the module's messages are logged.
    """
    return waffle.switch_is_active(waffle.SmarterWaffleSwitches.PROVIDER_LOGGING) or waffle.switch_is_active(
        waffle.SmarterWaffleSwitches.PLUGIN_LOGGING
    )


logger = logging.getSmarterLogger(__name__, condition_func=should_log)


def verify_provider_api_connectivity(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider's API answers 200 to a request that is authenticated with its API key.

    See :meth:`~smarter.apps.backoffice.provider.models.Provider.test_connectivity`, which sends the request.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises SmarterValueError: If the Provider has no base url.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.API_CONNECTIVITY
    )
    if provider_verification.is_valid:
        return True

    success = provider.test_connectivity()

    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_logo(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider has a logo, whose file name ends in ``.png``, ``.jpg``, ``.jpeg`` or ``.svg``.

    The file itself is not read.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """

    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.LOGO
    )
    if provider_verification.is_valid:
        return True

    success = provider.logo is not None
    if not (provider.logo.name or "").endswith((".png", ".jpg", ".jpeg", ".svg")):
        success = False

    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_contact_email(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider has a contact email address, and a date on which it was verified.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """

    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.CONTACT_EMAIL
    )
    if provider_verification.is_valid:
        return True

    success = provider.contact_email is not None and provider.contact_email_verified is not None
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_support_email(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider has a support email address, and a date on which it was verified.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """

    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.SUPPORT_EMAIL
    )
    if provider_verification.is_valid:
        return True

    success = provider.support_email is not None and provider.support_email_verified is not None
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_website_url(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider's website url returns an HTML page, whatever it says.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.WEBSITE_URL
    )
    if provider_verification.is_valid:
        return True

    success = provider.website_url is not None and test_web_page(provider.website_url, test_str="")
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_terms_of_service_url(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider's terms of service url returns an HTML page that contains "Terms of Service".

    The case of the text doesn't matter.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.TOS_URL
    )
    if provider_verification.is_valid:
        return True

    success = provider.terms_of_service_url is not None and test_web_page(
        provider.terms_of_service_url, test_str="Terms of Service"
    )
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_docs_url(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider's documentation url returns an HTML page that contains "Documentation".

    The case of the text doesn't matter.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.DOCS_URL
    )
    if provider_verification.is_valid:
        return True

    success = provider.docs_url is not None and test_web_page(provider.docs_url, test_str="Documentation")
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_privacy_policy_url(provider: Provider, **kwargs) -> bool:
    """
    Check that the Provider's privacy policy url returns an HTML page that contains "Privacy Policy".

    The case of the text doesn't matter.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.PRIVACY_POLICY_URL
    )
    if provider_verification.is_valid:
        return True

    success = provider.privacy_policy_url is not None and test_web_page(
        provider.privacy_policy_url, test_str="Privacy Policy"
    )
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_tos_accepted(provider: Provider, **kwargs) -> bool:
    """
    Check that a user accepted the vendor's terms of service, on a recorded date.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.TOS_ACCEPTANCE
    )
    if provider_verification.is_valid:
        return True

    success = provider.tos_accepted
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider_production_api_key(provider: Provider, **kwargs) -> bool:
    """
    Check that the environment holds the Provider's production API key, and that it isn't empty.

    The key is not tried. See :meth:`~smarter.apps.backoffice.provider.models.Provider.production_api_key`.

    :param provider: The Provider.
    :param kwargs: Unused.
    :returns: True if the check passes, or a previous success is still valid.
    :raises SmarterConfigurationError: If the environment variable is not set, which ends the verification with an error
        instead of recording a failure.
    """
    provider_verification = get_provider_verification_for_type(
        provider=provider, verification_type=ProviderVerificationTypes.PRODUCTION_API_KEY
    )
    if provider_verification.is_valid:
        return True

    success = provider.production_api_key() is not None and len(provider.production_api_key()) > 0
    set_provider_verification(provider_verification=provider_verification, is_successful=success)
    return success


def verify_provider(provider_id, **kwargs):
    """
    Run a Provider's checks, in the module's order, until one fails, then activate or deactivate the Provider.

    A Provider that passes them all becomes ``VERIFIED`` and is activated. One that fails any becomes ``FAILED`` and is
    deactivated. A Provider that is deprecated, suspended or flagged fails without any check. The signal
    ``provider_verification_success`` or ``provider_verification_failure`` reports the result. An id without a Provider
    is logged as an error, and nothing else happens.

    :param provider_id: The Provider's id.
    :param kwargs: Unused.
    :raises SmarterValueError: If the Provider has no base url.
    :raises SmarterConfigurationError: If the environment has no production API key for the Provider. The Provider then
        keeps its status, and the Celery task that called this function retries it.
    """
    try:
        provider = Provider.objects.get(id=provider_id)
    except Provider.DoesNotExist:
        logger.error("Provider with id %s does not exist", provider_id)
        return

    logger.info("Testing provider: %s", provider.name)
    if provider.is_active:
        logger.warning("Provider %s is already active.", provider.name)

    # blackball method
    success = True

    if provider.is_deprecated:
        logger.warning("Provider %s is deprecated, cannot verify.", provider.name)
        success = False

    if provider.is_suspended:
        logger.warning("Provider %s is suspended, cannot verify.", provider.name)
        success = False

    if provider.is_flagged:
        logger.warning("Provider %s is flagged, cannot verify.", provider.name)
        success = False

    # verify base_url with api_key
    success = success and verify_provider_api_connectivity(provider=provider)
    success = success and verify_provider_logo(provider=provider)
    success = success and verify_provider_contact_email(provider=provider)
    success = success and verify_provider_support_email(provider=provider)
    success = success and verify_provider_website_url(provider=provider)
    success = success and verify_provider_terms_of_service_url(provider=provider)
    success = success and verify_provider_docs_url(provider=provider)
    success = success and verify_provider_privacy_policy_url(provider=provider)
    success = success and verify_provider_tos_accepted(provider=provider)
    success = success and verify_provider_production_api_key(provider=provider)

    if success:
        # can_activate requires the status VERIFIED, so it is checked only after it is set.
        provider.status = ProviderStatus.VERIFIED
        provider.is_verified = True
        provider.save(update_fields=["status", "is_verified"])
        provider_verification_success.send(sender=Provider, provider=provider)
        try:
            # activate() sends provider_activated.
            provider.activate()
        except SmarterValueError as exc:
            logger.error("Activation failed for provider: %s, error: %s", provider.name, exc)
    else:
        provider.status = ProviderStatus.FAILED
        provider.is_verified = False
        provider.is_active = False
        provider.save(update_fields=["status", "is_active", "is_verified"])
        provider_verification_failure.send(sender=Provider, provider=provider)
