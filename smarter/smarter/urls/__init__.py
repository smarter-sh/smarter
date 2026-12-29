"""
The url configuration of each kind of host that the platform answers.

:mod:`smarter.hosts` selects one of them for each request, by the request's host:

- :mod:`smarter.urls.console`: the web console, and every host that no pattern matches, e.g. a custom domain.
- :mod:`smarter.urls.api`: the hosts of the REST API.
- :mod:`smarter.urls.llmclients`: the hosts of deployed LLMClients.
"""
