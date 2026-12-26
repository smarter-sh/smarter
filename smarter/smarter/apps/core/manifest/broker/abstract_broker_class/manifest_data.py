"""
The second layer of the abstract broker: the manifest as the client sent it, before its values are validated.

A client's YAML arrives as a dict, and may be incomplete, be meant for another kind, or contain a misspelled key. This
layer keeps the dict, rejects what is wrong with it as a whole, and gives its sections to the kind's Pydantic model,
which validates the values.

For example, a user applies a Guardrail, and has misspelled a key of its ``spec``:

1. ``manifest_data_setter()`` compares the manifest's kind with the broker's.
2. ``raise_for_unknown_keys()`` finds the key, which the Pydantic model would have ignored, and the user receives an
   error that names it.

The validated manifest is in the layer :mod:`~smarter.apps.core.manifest.broker.abstract_broker_class.manifest`.
"""

from typing import (
    Optional,
)

from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerError,
)
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.exceptions import SAMValidationError
from smarter.lib.manifest.keys import unknown_keys
from smarter.lib.typing import SmarterDictType

from .state import BrokerState
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerManifestData(BrokerState[ModelT, MetaModelT]):
    """
    The client's manifest as a dict, and the access to its sections.

    It is the second layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    Set the manifest with :meth:`manifest_data_setter`. :attr:`manifest_data` returns it once it has every required
    section, and :attr:`missing_manifest_sections` names those that it lacks. A kind's broker passes
    :attr:`manifest_sections` to its Pydantic model.
    """

    @property
    def manifest_data(self) -> Optional[SmarterDictType]:
        """
        The client's manifest, as a dict, if it has every section that a manifest requires.

        A broker's :attr:`manifest` validates this dict with the kind's Pydantic model. Manifest
        data that lacks an ``apiVersion``, a ``kind``, ``metadata`` or a ``spec``, or has an empty
        one, is not a manifest yet, so it is None here, and the broker is not ready.

        :returns: The manifest data, or None if there is none, or it is incomplete.
        """
        data = self._manifest_data
        if data is None:
            return None
        missing = self.missing_manifest_sections
        if missing:
            logger.debug(
                "the manifest data has no %s.",
                ", ".join(missing),
            )
            return None
        return data

    @property
    def missing_manifest_sections(self) -> list[str]:
        """
        The sections that the client's manifest data lacks, or has empty, of apiVersion, kind, metadata and spec.

        :returns: The missing sections' keys, e.g. ``["spec"]``, or an empty list if there is no
            manifest data, or it has every section.
        """
        missing: list[str] = []
        data = self._manifest_data
        if data is None:
            return missing
        for key in (SAMKeys.APIVERSION, SAMKeys.KIND, SAMKeys.METADATA, SAMKeys.SPEC):
            if not data.get(key.value):
                missing.append(key.value)
        return missing

    def manifest_data_setter(self, value: Optional[SmarterDictType]) -> None:
        """
        Set the client's manifest, as a dict.

        :param value: The manifest, as a dict, e.g. from
            :func:`~smarter.lib.manifest.parsing.parse_manifest`, or None to unset it.
        :raises SmarterValueError: If the value is not a dict.
        :raises SAMBrokerError: If the manifest's kind is not the broker's kind.
        :raises SAMValidationError: If the manifest has keys that its Pydantic model does not define.
        """
        if value is None:
            self._manifest_data = None
            return
        if not isinstance(value, dict):
            raise SmarterValueError(f"manifest data must be a dict, not a {type(value).__name__}")
        manifest_kind = value.get(SAMKeys.KIND.value)
        if manifest_kind != self.kind:
            raise SAMBrokerError(f"manifest kind '{manifest_kind}' does not match broker kind '{self.kind}'")
        self.raise_for_unknown_keys(value)
        self._manifest_data = value

    @property
    def manifest_metadata(self) -> Optional[SmarterDictType]:
        """
        The ``metadata`` of the client's manifest data.

        :returns: The metadata, or None if there is no manifest data, or it has no metadata.
        """
        if self._manifest_data is None:
            return None
        metadata = self._manifest_data.get(SAMKeys.METADATA.value)
        if not isinstance(metadata, dict):
            return None
        return metadata

    @property
    def manifest_status(self) -> Optional[SmarterDictType]:
        """
        The ``status`` of the client's manifest data.

        :returns: The status, or None if there is no manifest data, or it has no status.
        """
        if self._manifest_data is None:
            return None
        status = self._manifest_data.get(SAMKeys.STATUS.value)
        return status

    @property
    def manifest_sections(self) -> SmarterDictType:
        """
        The apiVersion, kind, metadata and spec of the client's manifest data, to validate a SAM model with.

        A broker builds its manifest with, e.g., ``SAMGuardrail.model_validate(self.manifest_sections)``.
        The client's ``status`` is left out, because it is read-only. A section that the manifest data
        doesn't have is None, which the model's validation rejects. Each call returns a new dict, which
        a broker may add the status to.

        :returns: A dict with the keys ``apiVersion``, ``kind``, ``metadata`` and ``spec``.
        """
        data = self._manifest_data or {}
        sections: SmarterDictType = {}
        for key in (SAMKeys.APIVERSION, SAMKeys.KIND, SAMKeys.METADATA, SAMKeys.SPEC):
            sections[key.value] = data.get(key.value)
        return sections

    def raise_for_unknown_keys(self, manifest: object) -> None:
        """
        Raise a validation error if the manifest has keys that its Pydantic model does not define.

        The models ignore such keys, so that a misspelled key, e.g. ``defaultTemperatura``, would
        otherwise be silently ignored, rather than be reported to the client as an error.

        :param manifest: The manifest, as a dict. Anything else is not checked, nor is a manifest of a
            broker whose Pydantic model is :class:`~smarter.apps.core.manifest.models.AbstractSAMBase` itself.
        :raises SAMValidationError: If the manifest has keys that its Pydantic model does not define.
        """
        if not isinstance(manifest, dict):
            return
        model = self._pydantic_model
        if not issubclass(model, AbstractSAMBase):
            return
        if model is AbstractSAMBase:
            return
        unknown = unknown_keys(model, manifest)
        if unknown:
            raise SAMValidationError(
                f"The {self.kind} manifest has keys that it does not define: {', '.join(unknown)}. "
                "Check their spelling, or remove them."
            )
