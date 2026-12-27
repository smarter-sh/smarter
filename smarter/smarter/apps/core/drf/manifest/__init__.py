"""
The API key's manifest, of the kind ``SmarterAuthToken``: how a key is described in YAML, and what Smarter does with it.

An organization that keeps its platform's configuration in a Git repository can keep the list of its API keys there too:
who has one, what it is for, and from which networks it may be used. A manifest never contains the key's token.

- :mod:`~smarter.apps.core.drf.manifest.models` defines what a manifest may contain.
- :mod:`~smarter.apps.core.drf.manifest.brokers` carries out commands such as ``smarter apply`` on it.
- :mod:`~smarter.apps.core.drf.manifest.enum` names the keys of its ``spec``, for code that handles a manifest as a
  dictionary.
"""
