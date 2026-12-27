"""
The keys of an API key's manifest, for code that builds or reads one as a dictionary.

A manifest of the kind ``SmarterAuthToken`` describes an API key in YAML. The broker's example manifest is a dictionary
with the same keys. :class:`SAMSmarterAuthTokenSpecKeys` names the one that is specific to this kind, so that a
misspelled key is an error in Python instead of a manifest that can't be applied. The keys that every kind shares are in
:mod:`smarter.lib.manifest.enum`.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMSmarterAuthTokenSpecKeys(SmarterEnumAbstract):
    """
    The keys of the ``spec`` of an API key's manifest.

    There is one, ``CONFIG``: the section that contains the owner's username, whether the key is active, and the
    networks from which it may be used. The manifest broker uses it to build the example that ``smarter manifest``
    displays. :class:`~smarter.apps.core.drf.manifest.models.auth_token.spec.SAMSmarterAuthTokenSpecConfig` defines the
    section's contents.
    """

    CONFIG = "config"
