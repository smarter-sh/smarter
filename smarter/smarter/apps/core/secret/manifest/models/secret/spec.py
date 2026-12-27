"""
The ``spec`` of a Secret manifest: the credential itself, and when it stops being valid.

This is the only place in which a user writes a credential for Smarter:

.. code-block:: yaml

    spec:
      sharing: private
      config:
        value: <the password>
        expiration_date: 2030-12-31

**How it works**

1. ``smarter apply`` sends the manifest, and :class:`SAMSecretSpecConfig` validates it. The value is in plain text in
   the model.
2. :class:`~smarter.apps.core.secret.manifest.transformers.secret.SecretTransformer` encrypts the value, and stores
   only the ciphertext.
3. Whenever the model is converted to JSON or a dict, :meth:`SAMSecretSpecConfig.mask_value` replaces the value, so
   ``smarter describe`` returns ``********`` and the last four characters.

**Rules**

- The masked text never becomes the credential. If a described manifest is applied again, the stored credential is
  kept. If the masked text belongs to another credential, or there is no stored one, Smarter refuses the manifest.
- Only the conversion masks the value. The attribute ``value``, and the ``str()`` of the model, contain the plain
  text, so never log either.
"""

import os
import re
from datetime import datetime, timezone
from typing import ClassVar, Optional

from pydantic import Field, field_serializer, field_validator

from smarter.apps.core.manifest.models import (
    AbstractSAMOwnedSpecBase,
    AbstractSAMSpecBase,
)
from smarter.common.utils import mask_string

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"

MASKED_VALUE_PATTERN = re.compile(r"\*{4,8}.{4}")
"""
The form of a masked credential.

It is four to eight asterisks, and then four characters, which are asterisks too if the credential is short.
"""


def is_masked_value(value: str) -> bool:
    """
    Return whether a value looks like the masked text that ``smarter describe`` returns in place of a credential.

    :param value: The value of ``spec.config.value``.
    :returns: True for e.g. ``********word`` and ``************``.
    """
    match = MASKED_VALUE_PATTERN.fullmatch(value)
    return match is not None


class SAMSecretSpecConfig(AbstractSAMSpecBase):
    """
    The credential that a Secret keeps, and the date on which it expires.

    It is the ``spec.config`` section of a Secret manifest. The value can be any text that another system accepts as
    proof of identity: a password, an API key, an access token, or the whole JSON key of a cloud service account.

    **Fields**

    - ``value``: the credential, in plain text. Smarter encrypts it before it stores it. In every response, it is
      masked: ``smarter describe`` returns asterisks and the last four characters, which is enough to recognize a key.
      A value of fewer than eight characters is masked entirely.
    - ``expiration_date``: when the credential expires, as a date or a time. A time without a time zone is in UTC.
      Smarter doesn't delete an expired Secret, or obtain a new credential. A Proxy refuses to use an expired one. If
      the field is omitted for an existing Secret, the stored date is kept. ``expiration_date: null`` removes it.

    To change a credential, apply the manifest again with the new value. To change something else, e.g. the
    description, the output of ``smarter describe`` can be applied with its masked value, which keeps the credential.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    value: str = Field(
        ...,
        description=(f"{class_identifier}.value[str]. Required. The unencrypted value of the {MANIFEST_KIND}."),
    )
    expiration_date: Optional[datetime] = Field(
        default=None,
        description=(f"{class_identifier}.expiration_date[str]. Optional. The expiration date of the {MANIFEST_KIND}."),
    )

    @field_validator("expiration_date")
    def ensure_utc(cls, v):
        """
        Interpret an ``expiration_date`` without a time zone as UTC.

        :param v: The expiration date, or None.
        :returns: The date with a time zone, or None.
        :raises ValueError: If the value is not a datetime.
        """
        if v is None:
            return v
        if isinstance(v, datetime):
            if v.tzinfo is None:
                return v.replace(tzinfo=timezone.utc)
            return v
        raise ValueError("expiration_date must be a datetime object")

    @field_serializer("value")
    def mask_value(self, v: str) -> str:
        """
        Mask the credential whenever the model is converted to JSON or a dict, so that no response contains it.

        :param v: The credential.
        :returns: Asterisks and the last four characters of the credential, or only asterisks if it has fewer than
            eight characters.
        """
        if not v:
            return v
        return mask_string(v)


class SAMSecretSpec(AbstractSAMOwnedSpecBase):
    """
    The specification of a Secret: the credential, and who besides its owner may manage it.

    It is the part of the manifest that the owner writes, whereas Smarter writes the ``status``.

    **Fields**

    - ``config``: the credential and its expiration date.
    - ``sharing``: ``private``, the default, or ``shared``. A private Secret can be read by its owner, and by
      superusers. A shared one may also be managed by the administrators of the owner's account, who can refer to it
      in their own resources.

    Sharing a Secret is narrower than sharing any other resource. The other members of the account, who aren't
    administrators, still can't read it or give it to a resource that sends it to an address of their choice.
    """

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMSecretSpecConfig = Field(
        ...,
        description=(f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."),
    )
