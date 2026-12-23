"""The Secret manifest's enumerated datatypes."""

from smarter.common.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMSecretSpecKeys(SmarterEnumAbstract):
    """Smarter API Secret Spec keys enumeration."""

    CONFIG = "config"
    VALUE = "value"
    DESCRIPTION = "description"
    EXPIRATION_DATE = "expiration_date"


class SAMSecretMetadataKeys(SmarterEnumAbstract):
    """Smarter API Secret Metadata keys enumeration."""

    NAME = "name"
    DESCRIPTION = "description"
    VERSION = "version"
    TAGS = "tags"
    ANNOTATIONS = "annotations"
    USERNAME = "username"
    ACCOUNT_NUMBER = "accountNumber"


class SAMSecretStatusKeys(SmarterEnumAbstract):
    """Smarter API Secret Metadata keys enumeration."""

    USERNAME = "username"
    ACCOUNT_NUMBER = "accountNumber"
    CREATED = "created"
    MODIFIED = "modified"
    LAST_ACCESSED = "last_accessed"
