"""
The HTTP API of the customdomain app, which serves the web console.

There is one, :mod:`~smarter.apps.core.customdomain.api.web`. The app has no REST API of its own. The ``smarter``
command line creates, registers and deletes domains through the manifest broker,
:mod:`smarter.apps.core.customdomain.manifest.brokers.custom_domain`, and the REST API of LLMClients,
:mod:`smarter.apps.frontoffice.llmclient.api.v1`, attaches an LLMClient to a domain.
"""
