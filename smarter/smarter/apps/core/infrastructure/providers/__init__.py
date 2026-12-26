"""
The cloud providers: the companies on whose infrastructure Smarter can run, and the choice of one of them.

An organization installs Smarter in its own cloud account, for example with Amazon Web Services. DNS, certificates and
file storage work differently in every cloud, so each supported cloud has a package or module here that hides the
differences. The operator selects one with ``SMARTER_PLATFORM_CLOUD_PROVIDER``, and the rest of the platform does not
know which it is.

**What it provides**

- :mod:`~smarter.apps.core.infrastructure.providers.aws`: Amazon Web Services, the default.
- :mod:`~smarter.apps.core.infrastructure.providers.memory`: a simulated cloud, for tests and local development.
- :mod:`~smarter.apps.core.infrastructure.providers.base`: the base class, and the instructions to add another cloud.
- :func:`get_provider`: the provider that the platform uses. :func:`register_provider` makes one available for
  selection, and :func:`configure_provider` replaces the selected one in a test.

**How it works**

1. When this package is imported, it registers the two providers under their names, ``aws`` and ``memory``.
2. Something reads ``infrastructure.dns``, and :func:`get_provider` is called for the first time. It finds the class
   that is registered as ``smarter_settings.platform_cloud_provider``, and creates the provider.
3. Every later call returns the same provider, so the process authenticates with the cloud once.

A test installs a provider of its own, and removes it afterwards:

.. code-block:: python

    from smarter.apps.core.infrastructure.providers import configure_provider
    from smarter.apps.core.infrastructure.providers.memory import InMemoryProvider

    configure_provider(InMemoryProvider)
    ...
    configure_provider(None)

The platform normally obtains the services of the provider from
:data:`smarter.apps.core.infrastructure.services.infrastructure`, and not from this package.
"""

from typing import Callable, Optional

from smarter.common.conf import smarter_settings

from ..const import CloudProviders
from ..exceptions import InfrastructureConfigurationError
from .aws import AWSProvider
from .base import CloudProvider
from .memory import InMemoryProvider

ProviderFactory = Callable[[], CloudProvider]

_registry: dict[str, ProviderFactory] = {}
_provider_factory: Optional[ProviderFactory] = None
_provider: Optional[CloudProvider] = None


def register_provider(name: str, factory: ProviderFactory) -> None:
    """
    Make a cloud provider available for selection with ``smarter_settings.platform_cloud_provider``.

    A provider that is registered under an existing name replaces the earlier one.

    :param name: The name of the provider, see :class:`~smarter.apps.core.infrastructure.const.CloudProviders`.
    :param factory: A function that returns the provider, e.g. its class.
    """
    _registry[str(name)] = factory


def registered_providers() -> list[str]:
    """
    Return the names of the providers that can be selected.

    :returns: The names, in alphabetical order, e.g. ``["aws", "memory"]``.
    """
    return sorted(_registry)


def configure_provider(factory: Optional[ProviderFactory]) -> None:
    """
    Replace the platform's cloud provider, normally with a simulated one in a test.

    The current provider is discarded, and the next call of :func:`get_provider` creates another.

    :param factory: A function that returns the provider, or None to restore the provider that
        ``smarter_settings.platform_cloud_provider`` names.
    """
    global _provider_factory, _provider  # pylint: disable=global-statement
    _provider_factory = factory
    _provider = None


def get_provider() -> CloudProvider:
    """
    Return the cloud provider of this process, and create it if necessary.

    :returns: The provider that the function given to :func:`configure_provider` created, or the one that
        ``smarter_settings.platform_cloud_provider`` names.
    :raises InfrastructureConfigurationError: If the setting names a provider that is not registered, e.g. ``azure``.
    """
    global _provider  # pylint: disable=global-statement
    if _provider is None:
        if _provider_factory is not None:
            _provider = _provider_factory()
        else:
            name = str(smarter_settings.platform_cloud_provider)
            factory = _registry.get(name)
            if factory is None:
                raise InfrastructureConfigurationError(
                    f"Cloud provider {name} is not supported. Supported providers: {', '.join(registered_providers())}"
                )
            _provider = factory()
    return _provider


register_provider(CloudProviders.AWS, AWSProvider)
register_provider(CloudProviders.MEMORY, InMemoryProvider)


__all__ = [
    "CloudProvider",
    "configure_provider",
    "get_provider",
    "register_provider",
    "registered_providers",
]
