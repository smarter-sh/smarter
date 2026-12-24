"""The Account and User manifests' enumerated datatypes."""

from smarter.common.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMAccountSpecKeys(SmarterEnumAbstract):
    """Smarter API Account Spec keys enumeration."""

    CONFIG = "config"


class SAMUserSpecKeys(SmarterEnumAbstract):
    """Smarter API User Spec keys enumeration."""

    CONFIG = "config"
