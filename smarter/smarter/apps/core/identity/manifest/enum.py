"""
The keys of the ``spec`` of Account and User manifests, as constants.

Code that reads a manifest as a dictionary, or names one of its sections in an error message, can use a constant in
place of a string. A misspelled name is then an error in Python, instead of a section that is silently missing.
:class:`SAMAccountSpecKeys` and :class:`SAMUserSpecKeys` name the sections that are specific to these two kinds, and
:mod:`smarter.lib.manifest.enum` those that every kind has.

The enumerations don't define the manifests: the Pydantic models in ``manifest/models/`` do. The brokers use the models,
and at present only a test uses these enumerations.
"""

from smarter.common.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMAccountSpecKeys(SmarterEnumAbstract):
    """
    The keys of an Account manifest's ``spec``.

    ``CONFIG`` is the only one: every setting of an account, such as ``companyName`` or ``parent``, is within
    ``spec.config``. See :class:`~smarter.apps.core.identity.manifest.models.account.spec.SAMAccountSpecConfig`.
    """

    CONFIG = "config"


class SAMUserSpecKeys(SmarterEnumAbstract):
    """
    The keys of a User manifest's ``spec``.

    It defines only ``CONFIG``, which contains the user's name, email address and status. A manifest may also have
    ``spec.accounts``, the user's memberships, which has no member here. See
    :class:`~smarter.apps.core.identity.manifest.models.user.spec.SAMUserSpec`.
    """

    CONFIG = "config"
