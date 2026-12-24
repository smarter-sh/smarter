"""A SkillPlugin's manifest and database rows: its PluginDataSkill, serializers and retrieved skill."""

import time
from typing import Optional, Type

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import SAMPluginSpecKeys
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.document import (
    SkillDocument,
    SkillDocumentError,
    normalize_resources,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.model import (
    SAMSkillPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.source import (
    SkillSourceError,
)
from smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.spec import SkillData
from smarter.apps.backoffice.llmtool.models import PluginDataSkill
from smarter.apps.backoffice.llmtool.plugin.base import PluginBase, SmarterPluginError
from smarter.apps.backoffice.llmtool.serializers import PluginSkillSerializer
from smarter.apps.backoffice.llmtool.signals import (
    skill_plugin_retrieval_failed,
    skill_plugin_retrieval_started,
    skill_plugin_retrieved,
)
from smarter.lib import json, logging
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.typing import SmarterDictType

from .common import SmarterSkillPluginError, should_log
from .sources.retrieval import RetrievedSkill, retrieve_skill

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


class SkillPluginRecords(PluginBase):
    """A SkillPlugin's manifest and database rows: its PluginDataSkill, serializers and retrieved skill."""

    SAMPluginType = SAMSkillPlugin
    _manifest: Optional[SAMSkillPlugin] = None
    _metadata_class: str = SAMPluginClasses.SKILL.value
    _plugin_data: Optional[PluginDataSkill] = None
    _plugin_data_serializer: Optional[PluginSkillSerializer] = None
    _retrieved_skill: Optional[RetrievedSkill] = None

    @property
    def manifest(self) -> Optional[SAMSkillPlugin]:
        """
        Return the Pydantic model representation of the plugin manifest.

        If the manifest has not been set but the plugin is in a ready state, it is
        reconstructed from the Django ORM data, using :meth:`to_json`. A remotely sourced
        skill is reconstructed with its ``source``, as the manifest author wrote it.

        :return: The manifest, or ``None`` if unavailable.
        :rtype: Optional[SAMSkillPlugin]
        """
        if not self._manifest and self.ready:
            # if we don't have a manifest but we do have Django ORM data then
            # we can work backwards to the Pydantic model
            manifest_json = self.to_json()
            if manifest_json is not None:
                self._manifest = SAMSkillPlugin(**manifest_json)  # type: ignore[call-arg]
        return self._manifest

    @property
    def plugin_data(self) -> Optional[PluginDataSkill]:
        """
        Return the plugin data as a Django ORM instance.

        - If the plugin data has already been set, it is returned directly.
        - If the plugin data exists in the database, it is retrieved.
        - If both a manifest and plugin metadata are present, but the plugin data does not
          exist in the database, it is created from the manifest.
        - Otherwise, ``None`` is returned.

        :return: The skill data, or ``None`` if unavailable.
        :rtype: Optional[PluginDataSkill]
        """
        if self._plugin_data:
            return self._plugin_data

        if not self.plugin_meta:
            # new Plugin scenario, or a plugin that is not ready. there's nothing in the database yet.
            return None

        try:
            self._plugin_data = PluginDataSkill.get_cached_object(plugin=self.plugin_meta)  # type: ignore[call-arg]
            logger.debug(
                "retrieved existing PluginDataSkill from database.",
            )
            return self._plugin_data
        except PluginDataSkill.DoesNotExist:
            logger.debug(
                "no existing PluginDataSkill found in database for plugin_meta: %s",
                self.plugin_meta,
            )

        # we only want a preexisting manifest ostensibly sourced
        # from the cli, not a lazy-loaded
        if self._manifest:
            # this is an update scenario. the Plugin exists in the database,
            # AND we've received manifest data from the cli.
            plugin_data_django_model = self.plugin_data_django_model
            if plugin_data_django_model is None:
                raise SmarterPluginError(f"{self.formatted_class_name}.plugin_data() the manifest has no plugin data.")
            self._plugin_data = PluginDataSkill(**plugin_data_django_model)
            self._plugin_data.save()
            logger.debug(
                "created new instance of %s from manifest and plugin metadata.",
                self.plugin_data_class.__name__,
            )
        return self._plugin_data

    @property
    def plugin_data_class(self) -> Type[PluginDataSkill]:
        """
        Return the Django ORM class used for skill plugin data.

        :return: The Django ORM class for skill plugin data.
        :rtype: Type[PluginDataSkill]
        """
        return PluginDataSkill

    @property
    def plugin_data_serializer(self) -> PluginSkillSerializer:
        """
        Return the serializer instance for the plugin's skill data.

        :return: The serializer instance for the plugin's skill data.
        :rtype: PluginSkillSerializer
        """
        if not self._plugin_data_serializer:
            self._plugin_data_serializer = PluginSkillSerializer(self.plugin_data)
        return self._plugin_data_serializer

    @property
    def plugin_data_serializer_class(self) -> Type[PluginSkillSerializer]:
        """
        Return the plugin data serializer class.

        :return: The serializer class for skill plugin data.
        :rtype: Type[PluginSkillSerializer]
        """
        return PluginSkillSerializer

    @property
    def retrieved_skill(self) -> Optional[RetrievedSkill]:
        """
        Return the skill retrieved from the manifest's ``skillData.source``, if any.

        The skill is retrieved once per plugin instance, when it is first needed, which is when
        the manifest is applied. Tool calls use the stored snapshot, and never retrieve it.

        :return: The retrieved skill, or ``None`` if the manifest does not refer to a remote skill.
        :rtype: Optional[RetrievedSkill]
        :raises SmarterSkillPluginError: If the skill cannot be retrieved, or is invalid.

        Sends ``skill_plugin_retrieval_started``, and then ``skill_plugin_retrieved`` or
        ``skill_plugin_retrieval_failed``.
        """
        if self._retrieved_skill:
            return self._retrieved_skill
        source = self._manifest.spec.skillData.source if self._manifest else None
        if not source:
            return None
        start_time = time.monotonic()
        skill_plugin_retrieval_started.send(sender=self.__class__, plugin=self, url=source.url)
        try:
            self._retrieved_skill = retrieve_skill(source.url)
        except (SkillSourceError, SkillDocumentError) as e:
            skill_plugin_retrieval_failed.send(
                sender=self.__class__,
                plugin=self,
                url=source.url,
                error=str(e),
                duration=time.monotonic() - start_time,
            )
            raise SmarterSkillPluginError(
                f"{self.formatted_class_name} {self._manifest.metadata.name} could not retrieve the skill at {source.url}: {e}"  # type: ignore[union-attr]
            ) from e
        skill_plugin_retrieved.send(
            sender=self.__class__,
            plugin=self,
            url=source.url,
            skill_name=self._retrieved_skill.document.name,
            resource_count=len(self._retrieved_skill.resources),
            duration=time.monotonic() - start_time,
        )
        return self._retrieved_skill

    @property
    def plugin_data_django_model(self) -> Optional[SmarterDictType]:
        """
        Transform the Pydantic manifest into a Django ORM-compatible dictionary.

        A verbatim skill is stored as written. A remotely sourced skill is retrieved, and a
        snapshot of it is stored, along with its source URL and the time it was retrieved.

        The tool description presented to the LLM is the skill's ``description``, which, per
        the specification, describes what the skill does and when to use it.

        :return: A dictionary of :class:`PluginDataSkill` fields, or ``None`` if the manifest is not available.
        :rtype: Optional[SmarterDictType]
        :raises SmarterSkillPluginError: If a remote skill cannot be retrieved, or is invalid.
        """
        if not self._manifest:
            return None
        skill_data: SkillData = self._manifest.spec.skillData
        retrieved = self.retrieved_skill
        document: Optional[SkillDocument]
        if retrieved:
            document = retrieved.document
            resources = retrieved.resources
            source_url = skill_data.source.url if skill_data.source else None
            source_retrieved_at = retrieved.retrieved_at
        else:
            document = skill_data.document
            resources = normalize_resources(skill_data.resources)
            source_url = None
            source_retrieved_at = None
        if not document:
            raise SmarterSkillPluginError(f"{self.formatted_class_name} {self.name} has no skill.")
        return {
            "plugin": self.plugin_meta,
            "description": document.description,
            "skill_document": document.document,
            "resources": resources,
            "source_url": source_url,
            "source_retrieved_at": source_retrieved_at,
        }

    def to_json(self, version: str = "v1") -> Optional[SmarterDictType]:
        """
        Serialize the SkillPlugin to a JSON-compatible dictionary suitable for Pydantic import.

        ``spec.skillData`` is rendered as the manifest author wrote it: ``source`` for a remotely
        sourced skill, otherwise the verbatim ``skill`` and its ``resources``.

        :param version: The API version to use for serialization. Only "v1" is supported.
        :type version: str
        :returns: A dictionary representing the plugin in JSON format, or ``None`` if the plugin is not ready.
        :rtype: Optional[SmarterDictType]
        :raises SmarterPluginError: If the data is not a valid JSON object, or an unsupported version is specified.
        """
        if not self.ready:
            return None
        if version != "v1":
            raise SmarterPluginError(f"Invalid version: {version}")
        retval = super().to_json(version=version)
        if not isinstance(retval, dict) or not self.plugin_data:
            raise SmarterPluginError(
                f"{self.formatted_class_name}.to_json() error: {self.name} plugin data is not a valid JSON object."
            )
        spec = retval[SAMKeys.SPEC.value]
        spec.pop(SAMPluginSpecKeys.DATA.value, None)
        spec[self.data_key] = self.plugin_data.manifest_data()
        return json.loads(json.dumps(retval))
