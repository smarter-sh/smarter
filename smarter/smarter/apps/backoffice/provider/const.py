"""
The Provider app's constants: its names, how long a verification lasts, and the built-in Providers' Secrets and hosts.

- :data:`namespace` and :data:`presentation_app_name` name the app, in its urls and where people read it;
- :data:`VERIFICATION_LIFETIME` and :data:`VERIFICATION_LEAD_TIME` say how long a Provider's or a model's successful
  verification stays valid, and how long before it expires it is due again (see
  :class:`~smarter.apps.backoffice.provider.models.ProviderVerification`);
- :data:`BUILTIN_PROVIDER_API_KEY_SECRET_NAMES` and :data:`BUILTIN_PROVIDER_ADMIN_API_KEY_SECRET_NAMES` name the
  Secrets that hold the built-in Providers' api keys, which ``initialize_providers`` gives them;
- :data:`BUILTIN_PROVIDER_HOSTS` are the hosts that the app calls itself, rather than through the tool worker;
- :data:`DEFAULT_EMBEDDING_PROVIDER` and :data:`DEFAULT_EMBEDDING_MODEL` embed texts unless a manifest says otherwise;
- :data:`TASK_NAME_PREFIX` starts the Celery name of every task of the app.
"""

import os

from django.utils.translation import gettext_noop

namespace = "provider"
"""The app's url namespace, e.g. in ``provider:provider_detail_view``, and the last part of its Django app's name."""

presentation_app_name = gettext_noop("Provider")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
VERIFICATION_LIFETIME = 60 * 60 * 24 * 10  # 10 calendar days, expressed in seconds
"""How long a successful verification stays valid, in seconds: 10 days."""

VERIFICATION_LEAD_TIME = 60 * 60 * 36  # 36 hours in seconds
"""How long before a verification expires it is due again, in seconds: 36 hours, so it never lapses."""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of the app's folder."""

GOOGLE_SERVICE_ACCOUNT_SECRET_NAME = "google_service_account"
"""The Smarter admin's Secret that holds the JSON key of the platform's Google service account."""

GOOGLE_MAPS_API_KEY_SECRET_NAME = "google_maps_api_key"
"""The Smarter admin's Secret that holds the Google Maps API key, which the weather Extension uses."""

BUILTIN_PROVIDER_API_KEY_SECRET_NAMES = {
    "anthropic": "anthropic_api_key",
    "cohere": "cohere_api_key",
    "fireworks": "fireworks_api_key",
    "googleai": "gemini_api_key",
    "metaai": "llama_api_key",
    "mistral": "mistral_api_key",
    "openai": "openai_api_key",
    "togetherai": "togetherai_api_key",
}
"""
The Smarter Secret of each built-in Provider's API key, the Smarter admin's, by the Provider's name.

The key's only source is that Secret (issue #1099): the init Job creates it from the platform's bootstrap secrets
(``manage.py initialize_bootstrap_secrets``), an admin may set it in the web console or with ``smarter apply``, and
``initialize_providers`` gives it to the Provider. No service reads the key from its environment.
"""

ADMIN_API_KEY_SECRET_SUFFIX = "_admin_api_key"
"""
The end of the name of the Secret that holds a Provider's admin API key, which reads the provider's own billing.

The Secret is ``<provider name>_admin_api_key``, e.g. ``openai_admin_api_key`` or ``anthropic_admin_api_key``, owned
by the Provider's owner, as the built-in Providers' API key Secrets are. An admin key is not the key that prompts are
sent with: OpenAI and Anthropic serve their organization's costs and usage only to an admin key, which in turn can't
call a model. See :mod:`smarter.apps.backoffice.provider.billing`.
"""

BUILTIN_PROVIDER_ADMIN_API_KEY_SECRET_NAMES = {
    "anthropic": f"anthropic{ADMIN_API_KEY_SECRET_SUFFIX}",
    "openai": f"openai{ADMIN_API_KEY_SECRET_SUFFIX}",
}
"""
The admin API key Secret of each built-in Provider whose billing Smarter can read.

Like the API keys, they are bootstrap secrets: ``manage.py initialize_bootstrap_secrets`` creates them from the
platform's bootstrap-secrets files, owned by the Smarter admin, who owns the built-in Providers.
"""

ANTHROPIC_API_HOST = "api.anthropic.com"
"""The host of Anthropic's api."""

ANTHROPIC_VERSION = "2023-06-01"
"""The version of Anthropic's api, which its models and billing endpoints require in ``anthropic-version``."""

BUILTIN_PROVIDER_HOSTS = frozenset(
    {
        ANTHROPIC_API_HOST,
        "api.cohere.ai",
        "api.cohere.com",
        "api.fireworks.ai",
        "api.llama.com",
        "api.meta.ai",
        "api.mistral.ai",
        "api.openai.com",
        "api.together.ai",
        "api.together.xyz",
        "generativelanguage.googleapis.com",
    }
)
"""
The hosts of the built-in Providers' APIs, which the app calls itself.

Any other Provider's ``base_url`` is a host that a manifest author chose, so a request to it goes through the
tool worker instead (ADR-038, decision 1): see :mod:`smarter.apps.backoffice.provider.egress`. These hosts are also the
"LLM providers" in the Helm chart's ``egressProxy.allowedDomains``, the hosts the app's pods may reach. Tests
keep the three lists in step: this one, the ``base_url`` of each Provider that ``initialize_providers``
creates, and the chart's.
"""

DEFAULT_EMBEDDING_PROVIDER = "openai"
"""The built-in Provider that embeds texts, unless a manifest names another."""

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"
"""The embedding model that compares texts by meaning, unless a manifest names another."""

TASK_NAME_PREFIX = "smarter.apps.provider.tasks"
"""
The start of every provider task's Celery name, e.g. ``smarter.apps.provider.tasks.verify_provider``.

The tasks were one module, ``tasks.py``, and are now a package. Each task names itself with this prefix and its
function's name, whatever its module, because any message already waiting in Redis uses those names.
"""
