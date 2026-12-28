"""
The settings, constants, exceptions and helper functions that all of Smarter uses.

- :mod:`smarter.common.conf` contains ``smarter_settings``, the configuration of the platform.
- :mod:`smarter.common.const` and :mod:`smarter.common.enum` contain constants and enumerations.
- :mod:`smarter.common.exceptions` contains the base classes of Smarter's exceptions.
- :mod:`smarter.common.helpers`, :mod:`smarter.common.mixins` and :mod:`smarter.common.utils` contain helper functions
  and classes.

The Django settings import :mod:`smarter.common.conf`, so that package can't depend on Django's models.
"""
