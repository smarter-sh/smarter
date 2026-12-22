"""
Pydantic models of the plugin data that the REST api's responses include.

:class:`PluginApiPluginMeta` is a plugin's metadata, as the REST api returns it, e.g. in an
LLMClient's plugins. It is the output of :class:`smarter.apps.backoffice.llmtool.serializers.PluginMetaSerializer`,
which the REST api returned before it was modeled, and which clients already read: the owner is
nested, rather than its id.

The models forbid extra fields: the api returns exactly what they declare.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Literal, Optional

from pydantic import Field

from smarter.apps.core.account.contract.models import (
    AccountApiModel,
    AccountApiUserProfile,
    MetaDataApiAnnotations,
)
from smarter.apps.core.account.serializers import user_can_delete
from smarter.lib.manifest.enum import SAMSharing

if TYPE_CHECKING:
    from smarter.apps.backoffice.llmtool.models import PluginMeta


PluginApiPluginClass = Literal["static", "api", "skill", "sql", "websearch", "imagesearch", "filelibrary"]
"""A plugin's class: the choices of ``PluginMeta.plugin_class``.

A test fails if the two differ.
"""


class PluginApiPluginMeta(AccountApiModel):
    """A plugin's metadata: a :class:`smarter.apps.backoffice.llmtool.models.PluginMeta`."""

    id: int = Field(..., description="The row's primary key.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    name: str = Field(..., description="MetaDataModel.name, in snake_case.")
    user_profile: AccountApiUserProfile = Field(..., description="The plugin's owner.")
    description: Optional[str] = Field(None, description="MetaDataModel.description.")
    plugin_class: PluginApiPluginClass = Field(..., description="PluginMeta.plugin_class.")
    version: Optional[str] = Field(None, description="MetaDataModel.version, e.g. 1.0.0.")
    annotations: MetaDataApiAnnotations = Field(None, description="MetaDataModel.annotations.")
    sharing: SAMSharing = Field(..., description="MetaDataWithOwnershipModel.sharing: who may see it.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    manifest_url: str = Field(..., description="The url of the plugin's manifest in the web console.")
    ready: bool = Field(..., description="Whether the plugin has the data and configuration that it needs.")
    kind: str = Field(..., description="The plugin's SAM kind, e.g. SqlPlugin.")
    can_delete: bool = Field(
        ...,
        description="Whether the requesting user may delete the plugin now: they own it, and nothing depends on it.",
    )
    detail_url: Optional[str] = Field(
        None,
        description="The url of the plugin's detail in the web console: its manifest, the resources that it uses, "
        "and those that use it.",
    )

    @classmethod
    def from_model(cls, plugin_meta: "PluginMeta", user: object = None) -> "PluginApiPluginMeta":
        """
        The contract's model of a plugin's metadata.

        :param plugin_meta: The row, whose ``user_profile`` and tags should be fetched with it.
        :type plugin_meta: smarter.apps.backoffice.llmtool.models.PluginMeta
        :param user: The requesting user, for ``can_delete``. None may delete nothing.
        :type user: object
        :returns: The model.
        :rtype: PluginApiPluginMeta
        """
        # the dashboard's resource detail imports the brokers, which import this module.
        # pylint: disable=import-outside-toplevel
        from smarter.apps.backoffice.dashboard.console_pages import resource_detail_url

        kind = plugin_meta.kind.value
        return cls(
            id=plugin_meta.pk,
            created_at=plugin_meta.created_at,
            updated_at=plugin_meta.updated_at,
            name=plugin_meta.name,
            user_profile=AccountApiUserProfile.from_model(plugin_meta.user_profile),
            description=plugin_meta.description,
            plugin_class=plugin_meta.plugin_class,  # type: ignore[arg-type]
            version=plugin_meta.version,
            annotations=plugin_meta.annotations,
            sharing=plugin_meta.sharing,  # type: ignore[arg-type]
            tags=[tag.name for tag in plugin_meta.tags.all()],
            manifest_url=plugin_meta.manifest_url,
            ready=plugin_meta.ready,
            kind=kind,
            can_delete=user_can_delete(plugin_meta, kind, user),
            detail_url=resource_detail_url(kind, plugin_meta.record_locator),
        )


__all__ = ["PluginApiPluginClass", "PluginApiPluginMeta"]
