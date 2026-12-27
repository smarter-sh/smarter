"""
The SAM engine: the base classes with which every kind of Smarter resource reads, validates and applies its manifests.

A Smarter resource, such as an LLMClient or a Secret, is described by a Smarter Application Manifest (SAM), a YAML
document with an ``apiVersion``, a ``kind``, ``metadata`` and a ``spec``. Every kind needs the same machinery around it:
validation of the document, and the commands of the Smarter CLI, such as ``apply`` and ``describe``. This app provides
that machinery once, so a kind only adds what is particular to it.

**What it provides**

- **The manifest's models**: :mod:`~smarter.apps.core.manifest.models` contains the Pydantic base classes of a manifest
  and its sections. :class:`~smarter.apps.core.manifest.models.AbstractSAMBase` is the whole document.
- **The broker**: :class:`~smarter.apps.core.manifest.broker.AbstractBroker` converts a manifest to and from a Django
  ORM row, and implements the CLI's commands.
- **The controller**: :class:`~smarter.apps.core.manifest.controller.AbstractController` selects the Python class that
  handles a manifest whose kind has several implementations.

**Where the rest is**

The models and the broker of each kind are in the app that owns the kind. The registry that finds a kind's broker is
:mod:`smarter.apps.core.platform.sam.registry`. SAM's vocabulary, such as its keys, enumerations, parsing and
exceptions, depends on no app, and is in :mod:`smarter.lib.manifest`. A user owns each resource, so this app is built
on the account app.
"""
