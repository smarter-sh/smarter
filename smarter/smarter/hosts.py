"""
The hosts that the platform answers, and the url configuration of each.

One Django project serves the web console, the REST API and every deployed LLMClient, each on hosts of its own. For each
request, django-hosts selects the first pattern of :data:`host_patterns` that matches the ``Host`` header, and Django
then resolves the path with that pattern's url configuration. A host that matches none, such as the custom domain of an
LLMClient, is served as ``settings.DEFAULT_HOST``, the web console.

The examples are those of a platform whose root domain is ``example.com`` and whose subdomain is ``platform``. The
``alpha``, ``beta`` and ``next`` environments have the same hosts, with the environment's name added.

**The web console**, served by :mod:`smarter.urls.console`:

- ``platform.example.com``
- ``alpha.platform.example.com``, and the same for ``beta`` and ``next``
- ``localhost:9357`` and ``127.0.0.1:9357``, in the local environment

**The REST API**, served by :mod:`smarter.urls.api`:

- ``api.platform.example.com``
- ``alpha.api.platform.example.com``, and the same for ``beta`` and ``next``
- ``api.localhost:9357`` and ``api.127.0.0.1:9357``, in the local environment

**Deployed LLMClients**, served by :mod:`smarter.urls.llmclients`:

- ``<llmclient_name>.<account_number>.api.platform.example.com``
- ``<llmclient_name>.<account_number>.alpha.api.platform.example.com``, and the same for ``beta`` and ``next``

See https://django-hosts.readthedocs.io/.
"""

import re

from django_hosts import host, patterns

from .common.conf import smarter_settings
from .common.const import SmarterEnvironments
from .urls import api as smarter_api_urls
from .urls import console as smarter_console_urls
from .urls import llmclients as smarter_llmclients_urls

API_DOMAIN = re.escape(smarter_settings.root_api_domain)
"""
The root api domain, e.g. ``api.platform.example.com``, as a regular expression.

Deployed LLMClients are its subdomains, e.g. ``stackademy-sql.3141-5926-5359.api.platform.example.com``.
"""

host_patterns = patterns(
    "",
    # -------------------------------------------------------------------------
    # web console
    # -------------------------------------------------------------------------
    host(r"localhost:9357", smarter_console_urls, name="localhost"),  # for http://localhost:9357/
    host(r"127.0.0.1:9357", smarter_console_urls, name="127001"),  # for http://127.0.0.1:9357/
    host(
        rf"{smarter_settings.platform_host_subdomain}.{smarter_settings.platform_root_domain}",
        smarter_console_urls,
        name=smarter_settings.platform_subdomain,
    ),  # for https://platform.example.com/
    host(
        rf"{SmarterEnvironments.ALPHA}.{smarter_settings.platform_host_subdomain}.{smarter_settings.platform_root_domain}",
        smarter_console_urls,
        name=f"{SmarterEnvironments.ALPHA}_{smarter_settings.platform_subdomain}",
    ),  # for https://alpha.platform.example.com/
    host(
        rf"{SmarterEnvironments.BETA}.{smarter_settings.platform_host_subdomain}.{smarter_settings.platform_root_domain}",
        smarter_console_urls,
        name=f"{SmarterEnvironments.BETA}_{smarter_settings.platform_subdomain}",
    ),  # for https://beta.platform.example.com/
    host(
        rf"{SmarterEnvironments.NEXT}.{smarter_settings.platform_host_subdomain}.{smarter_settings.platform_root_domain}",
        smarter_console_urls,
        name=f"{SmarterEnvironments.NEXT}_{smarter_settings.platform_subdomain}",
    ),  # for https://next.platform.example.com/
    # -------------------------------------------------------------------------
    # API subdomains
    # -------------------------------------------------------------------------
    host(r"api.localhost:9357", smarter_api_urls, name="api_localhost"),  # for http://api.localhost:9357/
    host(r"api.127.0.0.1:9357", smarter_api_urls, name="api_127001"),  # for http://api.127.0.0.1:9357/
    host(
        API_DOMAIN,
        smarter_api_urls,
        name=smarter_settings.api_subdomain,
    ),  # for https://api.platform.example.com/
    host(
        rf"{SmarterEnvironments.ALPHA}\.{API_DOMAIN}",
        smarter_api_urls,
        name=f"{SmarterEnvironments.ALPHA}_{smarter_settings.api_subdomain}",
    ),  # for https://alpha.api.platform.example.com/
    host(
        rf"{SmarterEnvironments.BETA}\.{API_DOMAIN}",
        smarter_api_urls,
        name=f"{SmarterEnvironments.BETA}_{smarter_settings.api_subdomain}",
    ),  # for https://beta.api.platform.example.com/
    host(
        rf"{SmarterEnvironments.NEXT}\.{API_DOMAIN}",
        smarter_api_urls,
        name=f"{SmarterEnvironments.NEXT}_{smarter_settings.api_subdomain}",
    ),  # for https://next.api.platform.example.com/
    # -------------------------------------------------------------------------
    # Deployed named LLMClients
    # e.g. https://education.3141-5926-5359.alpha.api.platform.example.com/
    # -------------------------------------------------------------------------
    host(
        rf"(?P<llmclient_name>[\w\-]+)\.(?P<account_number>\d{{4}}-\d{{4}}-\d{{4}})\.{API_DOMAIN}",
        smarter_llmclients_urls,
        name="llmclient_named_api",
    ),  # for https://<llmclient_name>.<account_number>.api.platform.example.com/
    host(
        rf"(?P<llmclient_name>[\w\-]+)\.(?P<account_number>\d{{4}}-\d{{4}}-\d{{4}})\.{re.escape(SmarterEnvironments.ALPHA)}\.{API_DOMAIN}",
        smarter_llmclients_urls,
        name=f"llmclient_named_{SmarterEnvironments.ALPHA}_api",
    ),  # for https://<llmclient_name>.<account_number>.alpha.api.platform.example.com/
    host(
        rf"(?P<llmclient_name>[\w\-]+)\.(?P<account_number>\d{{4}}-\d{{4}}-\d{{4}})\.{re.escape(SmarterEnvironments.BETA)}\.{API_DOMAIN}",
        smarter_llmclients_urls,
        name=f"llmclient_named_{SmarterEnvironments.BETA}_api",
    ),  # for https://<llmclient_name>.<account_number>.beta.api.platform.example.com/
    host(
        rf"(?P<llmclient_name>[\w\-]+)\.(?P<account_number>\d{{4}}-\d{{4}}-\d{{4}})\.{re.escape(SmarterEnvironments.NEXT)}\.{API_DOMAIN}",
        smarter_llmclients_urls,
        name=f"llmclient_named_{SmarterEnvironments.NEXT}_api",
    ),  # for https://<llmclient_name>.<account_number>.next.api.platform.example.com/
)
"""
The patterns, in the order in which they are tried.

The ``name`` of a pattern identifies it to django-hosts, e.g. in ``settings.DEFAULT_HOST``.
"""

__all__ = ["host_patterns"]
