"""The configuration of the platform.

See :mod:`smarter.common.conf.settings`.
"""

from .settings import Settings, smarter_settings

__all__ = [
    "smarter_settings",
    "Settings",  # for Sphinx autodoc
]
