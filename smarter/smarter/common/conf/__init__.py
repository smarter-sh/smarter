"""
Provide the configuration of the platform.

:data:`smarter_settings` is the object from which all code reads the configuration. It is created and validated once per
process, on the first import, so an invalid configuration prevents the process from starting:

.. code-block:: python

    from smarter.common.conf import smarter_settings

    smarter_settings.environment           # e.g. "prod"
    smarter_settings.platform_root_domain  # e.g. "example.com"

Most values come from environment variables with the prefix ``SMARTER_``. In local development, they are in the file
``.env``, and in a deployed environment, the Helm chart sets them. The package consists of:

- :mod:`~smarter.common.conf.settings`: the settings themselves, in one module per topic. Begin there to find or add a
  setting.
- :mod:`~smarter.common.conf.env`: functions that read and convert environment variables.
- :mod:`~smarter.common.conf.util`: helpers for the validators of the settings.
- :mod:`~smarter.common.conf.credentials`: rules that determine which kinds of pod receive which credentials.
- :mod:`~smarter.common.conf.const`: values that are needed before the settings are created.

The package doesn't import Django, because Django's own settings are derived from it.
"""

from .settings import Settings, smarter_settings

__all__ = [
    "smarter_settings",
    "Settings",  # for Sphinx autodoc
]
