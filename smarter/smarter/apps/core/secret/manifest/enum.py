"""
The keys of a Secret manifest, as constants.

Code that reads a manifest as a dictionary, or names one of its sections in an error message, can use a constant in
place of a string. A misspelled name is then an error in Python, instead of a section that is silently missing. The
enumerations here name the keys of a Secret manifest, and :mod:`smarter.lib.manifest.enum` those that every kind has.

- :class:`SAMSecretSpecKeys`: the keys of the ``spec``, used by the example manifest of
  :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer`.
- :class:`SAMSecretMetadataKeys`: the keys of the ``metadata``. The broker uses ``NAME``.
- :class:`SAMSecretStatusKeys`: the keys of the ``status``.

The enumerations don't define the manifest: the Pydantic models in
:mod:`smarter.apps.core.secret.manifest.models.secret` do.
"""

from smarter.common.enum import SmarterEnumAbstract


###############################################################################
# Enums for manifest keys in error handlers and other on-screen messages
###############################################################################
class SAMSecretSpecKeys(SmarterEnumAbstract):
    """
    The keys of the ``spec`` of a Secret manifest, which contains the credential.

    - ``CONFIG``: the section ``spec.config``, in which the other keys are.
    - ``VALUE``: the credential itself, in plain text.
    - ``EXPIRATION_DATE``: when the credential expires.
    - ``DESCRIPTION``: a key that the manifest has in its ``metadata``, not in its ``spec``.

    See :class:`~smarter.apps.core.secret.manifest.models.secret.spec.SAMSecretSpecConfig`.
    """

    CONFIG = "config"
    VALUE = "value"
    DESCRIPTION = "description"
    EXPIRATION_DATE = "expiration_date"


class SAMSecretMetadataKeys(SmarterEnumAbstract):
    """
    The keys that identify and describe a Secret, in the ``metadata`` of its manifest.

    ``NAME`` is the one that matters most: other manifests refer to the Secret by it, and the broker reads it from the
    arguments of ``smarter describe``. ``DESCRIPTION``, ``VERSION``, ``TAGS`` and ``ANNOTATIONS`` are information for
    people and integrations.

    ``USERNAME`` and ``ACCOUNT_NUMBER`` name the owner, whom the manifest shows in its ``status``. The ``metadata``
    itself has no such fields. See :class:`~smarter.apps.core.secret.manifest.models.secret.metadata.SAMSecretMetadata`.
    """

    NAME = "name"
    DESCRIPTION = "description"
    VERSION = "version"
    TAGS = "tags"
    ANNOTATIONS = "annotations"
    USERNAME = "username"
    ACCOUNT_NUMBER = "accountNumber"


class SAMSecretStatusKeys(SmarterEnumAbstract):
    """
    The keys of the ``status`` of a Secret manifest, which Smarter writes and a client only reads.

    ``USERNAME`` and ``ACCOUNT_NUMBER`` identify the owner. ``CREATED``, ``MODIFIED`` and ``LAST_ACCESSED`` say when
    the Secret was created, last saved, and last read. See
    :class:`~smarter.apps.core.secret.manifest.models.secret.status.SAMSecretStatus`, which defines the section.
    """

    USERNAME = "username"
    ACCOUNT_NUMBER = "accountNumber"
    CREATED = "created"
    MODIFIED = "modified"
    LAST_ACCESSED = "last_accessed"
