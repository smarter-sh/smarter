"""
The kinds of Smarter Application Manifest (SAM): which exist, which are enabled, and who handles them.

A manifest is a YAML file in which a person describes a resource, and its ``kind`` says what the resource is: an
``LLMClient``, a ``Guardrail``, a ``Secret``. Each kind belongs to a Django app, but much of the platform deals with
kinds in general. The CLI must find the code that applies a manifest of any kind, the web console shows an icon for
each, and an operator may have turned some of them off. This package has what the platform knows about every kind.

- :mod:`~smarter.apps.core.platform.sam.kinds` has the kinds themselves, and their icons.
- :mod:`~smarter.apps.core.platform.sam.registry` finds the broker of a kind, the class that applies, describes and
  deletes its manifests.
- :mod:`~smarter.apps.core.platform.sam.apps` tells whether a kind is enabled, and mounts the URLs of the enabled apps.
- :mod:`~smarter.apps.core.platform.sam.schemas` returns the JSON Schema of a kind's manifest.
- :mod:`~smarter.apps.core.platform.sam.checks` reports a kind without a broker, and feature flags that contradict each
  other.

The base classes of the brokers and of the manifests' models are in :mod:`smarter.apps.core.manifest`.
"""
