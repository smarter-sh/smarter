"""
The Pydantic models of the CustomDomain manifest, with one module for each of its sections.

Read them to learn which fields a manifest has, and which values are valid:

- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.model`: the manifest as a whole. Start here.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.metadata`: ``metadata``, the resource's name and
  description.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.spec`: ``spec``, the domain that the user chooses.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.status`: ``status``, the progress of the
  verification, which Smarter reports.
- :mod:`~smarter.apps.core.customdomain.manifest.models.custom_domain.const`: the name of the kind.
"""
