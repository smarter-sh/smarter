"""
The fourth layer of the abstract broker: the validated manifest, and its conversion to the fields of a database row.

The manifest is what a person wrote, and the row is what Smarter stores. ``apply()`` has to get from one to the other,
and to save only what is different. This layer has the steps that are the same for every kind:

1. The kind's ``manifest`` property validates the client's data with its Pydantic model.
2. ``manifest_to_django_orm()`` converts the metadata to the row's fields, adds the owner, and determines whether the
   resource is private or shared.
3. The kind's broker adds the fields of its own ``spec``.
4. ``assign_changed_fields()`` and ``tags_changed()`` compare the result with the existing row.

``validation_errors()`` checks a manifest and lists everything that is wrong with it. The database stays unchanged.
"""

import contextlib
from abc import abstractmethod
from typing import (
    Optional,
    Type,
    Union,
)

from django.db import models
from pydantic import ValidationError

from smarter.apps.core.account.models import (
    MetaDataWithOwnershipModel,
)
from smarter.apps.core.journal.enum import (
    SmarterJournalCliCommands,
)
from smarter.apps.core.manifest.models import (
    AbstractSAMBase,
    AbstractSAMOwnedSpecBase,
    client_manifest_validation,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib import logging
from smarter.lib.django.models.utils import assign_changed_fields, tags_changed
from smarter.lib.manifest.broker.error_classes import (
    SAMBrokerError,
    SAMBrokerNotImplementedError,
    SAMBrokerNotReadyError,
)
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .identity import BrokerIdentity
from .types import MetaModelT, ModelT
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class BrokerManifest(BrokerIdentity[ModelT, MetaModelT]):
    """
    The resource's manifest as a Pydantic model, and the conversion of its metadata to Django ORM fields.

    It is the fourth layer of :class:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker`, and is
    used only as a part of it.

    A subclass for a kind implements :attr:`manifest`, and calls :meth:`manifest_to_django_orm` in its own ``apply()``.
    :meth:`validation_errors` is a classmethod, with which a manifest can be checked before there is a broker.
    """

    @property
    def SAMModelClass(self) -> Type[AbstractSAMBase]:
        """The Pydantic model that validates the kind's manifests."""
        return self._pydantic_model

    @property
    @abstractmethod
    def manifest(self) -> Optional[Union[AbstractSAMBase, SmarterDictType]]:
        """
        The resource's manifest, as the kind's Pydantic model.

        A subclass builds it on first access, from :attr:`manifest_sections` if the client sent a manifest, or else from
        the ORM row.

        :returns: The manifest, or None if there is neither.
        """
        raise SAMBrokerNotImplementedError("Subclasses must implement the manifest property.")

    def manifest_setter(self, value: Optional[Union[AbstractSAMBase, SmarterDictType]]) -> None:
        """
        Set the broker's manifest.

        A Pydantic model also sets the broker's API version, name and kind. A dict becomes the client's manifest data,
        and is validated with the Pydantic model immediately, so that an invalid manifest fails here, as the client's
        error.

        :param value: The manifest, as a Pydantic model or a dict, or None to unset it.
        :raises SmarterValueError: If a dict lacks a section, or has another ``apiVersion`` than the broker.
        :raises SAMBrokerError: If the manifest's kind is not the broker's kind.
        :raises SAMValidationError: If the manifest is invalid, or has unknown keys. Pydantic may raise its own
            ``ValidationError`` instead.
        """
        if value is None:
            self._manifest = None
            return
        if isinstance(value, AbstractSAMBase):
            self._manifest = value
            self._api_version = self._manifest.apiVersion
            self.name_cached_property_setter(self._manifest.metadata.name)
            self.kind_setter(self._manifest.kind)
        elif isinstance(value, dict):
            self.manifest_data_setter(value)
            if self.manifest_data is None:
                missing = ", ".join(self.missing_manifest_sections)
                raise SmarterValueError(f"The {self.kind} manifest is not valid: it has no {missing}.")
            # build the Pydantic model now, so that an invalid manifest fails here, as the client's error.
            if not self.manifest:
                logger.warning(
                    "the %s manifest could not be built from the manifest data.",
                    self.kind,
                )
            manifest_api_version = value.get(SAMKeys.APIVERSION.value)
            if self.api_version != manifest_api_version:
                raise SmarterValueError(
                    f"cannot set manifest from dict: manifest apiVersion '{manifest_api_version}' does not match broker apiVersion '{self.api_version}'"
                )

        if self._manifest:
            self._validated = True
            self._created = True
        else:
            self._validated = False
            self._created = False
            logger.warning(
                "manifest is not set after attempt to set it. validated and created flags set to False.",
            )

    def manifest_sharing(self) -> dict[str, str]:
        """
        Return the ``sharing`` field to save for the manifest's ``spec.sharing``.

        A manifest that omits it means the default, regardless of the resource's current sharing. The default is
        private, except for the Smarter account's own resources. See
        :meth:`~smarter.apps.core.account.models.metadata_with_ownership.sharing.OwnedResourceSharing.default_sharing`.

        :returns: ``{"sharing": <value>}``, or an empty dict for a kind that cannot be shared, e.g. an Account.
        """
        if not isinstance(self.manifest, AbstractSAMBase) or self.user_profile is None:
            return {}
        spec = self.manifest.spec
        if not isinstance(spec, AbstractSAMOwnedSpecBase):
            return {}
        default = MetaDataWithOwnershipModel.default_sharing(self.user_profile)
        sharing = spec.sharing or default
        return {"sharing": sharing}

    def manifest_to_django_orm(self) -> SmarterDictType:
        """
        Convert the manifest's metadata to the fields of the resource's Django ORM model.

        The keys are converted from camelCase to snake_case. The keys of the annotations are the user's own data, so
        they are kept as they are. A subclass calls this method first, and then adds the fields of its ``spec``. The
        result is suitable for creating the row, or for :meth:`assign_changed_fields` to update it.

        :returns: The metadata's fields, the ``user_profile`` that owns the resource, and ``sharing`` if the kind has
            it.
        :raises SAMBrokerNotReadyError: If the manifest is not loaded, or the broker has no user profile.
        :raises SAMBrokerError: If the metadata cannot be converted to a dict.
        """
        if not isinstance(self.manifest, AbstractSAMBase):
            raise SAMBrokerNotReadyError(f"{self.kind} {self.name} not found", thing=self.kind)
        if self.user_profile is None:
            raise SAMBrokerNotReadyError(
                message="No user profile set for the broker",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        metadata = self.manifest.metadata.model_dump()
        # annotation keys are user data, such as "smarter.sh/created-by", so they keep their case.
        has_annotations = "annotations" in metadata
        annotations = metadata.pop("annotations", None)
        metadata = self.to_snake_case(metadata)
        if has_annotations and isinstance(metadata, dict):
            metadata["annotations"] = annotations
        if not isinstance(metadata, dict):
            raise SAMBrokerError(
                message=f"Manifest metadata could not be converted to a dictionary. Expected a dictionary after to_snake_case transformation, but got {type(metadata)}",
                thing=self.kind,
                command=SmarterJournalCliCommands.APPLY,
            )
        retval = {
            "user_profile": self.user_profile,
            **metadata,
            **self.manifest_sharing(),
        }

        return retval

    @staticmethod
    def assign_changed_fields(instance: models.Model, data: SmarterDictType) -> list[str]:
        """
        Set the fields of an ORM instance whose values differ from the manifest's.

        A broker's ``apply()`` saves the instance only when this returns a field. See
        :func:`smarter.lib.django.models.utils.assign_changed_fields`.

        :param instance: The ORM instance.
        :param data: The fields from the manifest, from ``manifest_to_django_orm()``.
        :returns: The names of the fields that were set, because their values changed.
        """
        return assign_changed_fields(instance, data)

    @staticmethod
    def tags_changed(instance: models.Model, tags: list[str]) -> bool:
        """
        Return whether the tags of an ORM instance differ from the manifest's.

        See :func:`smarter.lib.django.models.utils.tags_changed`.

        :param instance: The ORM instance, which has a ``tags`` TaggableManager.
        :param tags: The manifest's tags.
        :returns: True if the instance is new, or its tags differ.
        """
        return tags_changed(instance, tags)

    @classmethod
    def validation_errors(cls, manifest: SmarterDictType, external_checks: bool = True) -> list[SmarterDictType]:
        """Validate a manifest against the broker's Pydantic model, without saving it.

        Pydantic's errors keep their ``loc``, the path of the invalid value in the manifest.
        Errors that the model's validators raise as other exceptions, e.g. ``SAMValidationError``,
        have an empty ``loc``.

        By default the manifest is validated as one that a client sent, inside
        :func:`~smarter.apps.core.manifest.models.client_manifest_validation`, so validators that check
        something outside of the manifest also run, e.g. that an image url responds. A caller that
        must not make requests on a client's behalf, such as an anonymous endpoint, passes
        ``external_checks=False``.

        Example:

        .. code-block:: python

            SAMGuardrailBroker.validation_errors({"apiVersion": "smarter.sh/v1", "kind": "Guardrail"})
            # [{"loc": ["metadata"], "message": "Field required", "type": "missing"}, ...]

        :param manifest: The manifest, as a dict.
        :param external_checks: Whether to run the validators that check something outside of the manifest.
        :returns: The manifest's errors, as dicts with a ``loc``, a ``message`` and a ``type``, or an empty list.
        """
        context = client_manifest_validation() if external_checks else contextlib.nullcontext()
        try:
            with context:
                cls._pydantic_model.model_validate(manifest)
        except ValidationError as e:
            errors = []
            for error in e.errors():
                loc = [str(part) for part in error["loc"]]
                errors.append({"loc": loc, "message": error["msg"], "type": error["type"]})
            return errors
        # pylint: disable=broad-except
        except Exception as e:
            message = getattr(e, "message", None)
            if not message:
                message = str(e)
            if not message:
                message = type(e).__name__
            return [{"loc": [], "message": message, "type": type(e).__name__}]
        return []
