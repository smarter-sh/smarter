"""
The Django settings, with one module for each environment.

``SMARTER_ENVIRONMENT`` selects the module: :mod:`~smarter.settings.local`, :mod:`~smarter.settings.alpha`,
:mod:`~smarter.settings.beta`, :mod:`~smarter.settings.next` or :mod:`~smarter.settings.prod`. The modules build on each
other, and each one adds only what differs:

1. :mod:`smarter.settings.base` contains the settings that all environments share, with a module for each subject.
2. :mod:`smarter.settings.base_aws` contains what all environments on AWS have in common.
3. The module of the environment contains, for example, the patterns of its hosts.
4. :mod:`smarter.settings.utils.overrides` applies the settings that the operator overrides with ``DJANGO_*`` environment
   variables or a file.

Most values come from ``smarter_settings``, which reads and validates the ``SMARTER_*`` environment variables. See
:mod:`smarter.common.conf`.
"""
