"""
The serializers of a plugin and of each of its parts, in camelCase, for the api and the plugin's manifest.

A plugin's class (:mod:`smarter.apps.backoffice.llmtool.plugin`) uses the serializer of its kind of data to render its
manifest. :class:`PluginSerializer` nests the parts in one document. A credential is always the name of its Secret,
never its value.
"""

import sys
from typing import TYPE_CHECKING, Union

from django.db.models import QuerySet
from rest_framework import serializers

from smarter.apps.backoffice.connection.models import ApiConnection, SqlConnection
from smarter.apps.core.account.serializers import (
    MetaDataWithOwnershipModelSerializer,
    UserProfileSerializer,
)
from smarter.lib.django.camel_case_serializer import (
    SmarterCamelCaseSerializer,
)

from .manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from .models import (
    PluginDataApi,
    PluginDataFileLibrary,
    PluginDataImageSearch,
    PluginDataSkill,
    PluginDataSql,
    PluginDataStatic,
    PluginDataWebsearch,
    PluginMeta,
    PluginPrompt,
    PluginSelector,
)

if TYPE_CHECKING:
    from smarter.apps.core.secret.models import Secret


def is_sphinx_build():
    """Return whether the code is running in a Sphinx docs build, which has imported ``sphinx``."""
    return "sphinx" in sys.modules


class PluginMetaSerializer(MetaDataWithOwnershipModelSerializer):
    """
    Serializes a ``PluginMeta``: a plugin's name, owner, class and tags.

    The owner, ``kind``, ``manifestUrl`` and ``ready`` are read only.

    .. code-block:: python

        PluginMetaSerializer(plugin_meta).data
        # {"name": "stackademy_sql", "pluginClass": "sql", "version": "0.1.0", "tags": ["sql"], ...}
    """

    user_profile = UserProfileSerializer(read_only=True)
    annotations = serializers.JSONField()
    kind = serializers.CharField(source="kind.value", read_only=True)

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginMeta
        fields = [
            "id",
            "created_at",
            "updated_at",
            "name",
            "user_profile",
            "description",
            "plugin_class",
            "version",
            "annotations",
            "sharing",
            "tags",
            "manifest_url",
            "ready",
            "kind",
        ]
        read_only_fields = ["user_profile"]


class PluginSelectorSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginSelector``: when a plugin is offered to the LLM.

    It is ``spec.selector`` of the plugin's manifest.

    .. code-block:: python

        PluginSelectorSerializer(plugin_selector).data
        # {"directive": "search_terms", "searchTerms": ["course", "class"]}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginSelector
        fields = ["directive", SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value]


class PluginPromptSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginPrompt``: a plugin's prompt settings.

    It is ``spec.prompt`` of the plugin's manifest. ``maxTokens``, the manifest's name, is the model's
    ``max_completion_tokens``.

    .. code-block:: python

        PluginPromptSerializer(plugin_prompt).data
        # {"provider": "openai", "systemRole": "...", "model": "...", "temperature": 0.5, "maxTokens": 256}
    """

    # maxTokens is part of the Plugin manifest contract (spec.prompt.maxTokens) and is
    # provider-neutral. It is stored as max_completion_tokens, which is what the
    # OpenAI-compatible providers receive.
    max_tokens = serializers.IntegerField(source="max_completion_tokens")

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginPrompt
        fields = ["provider", "system_role", "model", "temperature", "max_tokens"]


class PluginSkillSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataSkill``: a SkillPlugin's skill.

    It has the whole SKILL.md, its parsed frontmatter, the tools that it may use, and its bundled files by path. A file
    whose content is unavailable, e.g. a binary one, is null. ``sourceUrl`` and ``sourceRetrievedAt`` are null for a
    skill that is written in the manifest.

    .. code-block:: python

        PluginSkillSerializer(plugin_data).data
        # {"skillDocument": "---...name: code-review......", "allowedTools": ["Read", "Grep"], "sourceUrl": None, ...}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataSkill
        fields = [
            "description",
            "skill_document",
            "metadata",
            "allowed_tools",
            "resources",
            "source_url",
            "source_retrieved_at",
        ]


class PluginWebsearchSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataWebsearch``: a WebsearchPlugin's settings.

    They are the search api, the options of searching and of reading pages, the allowed and blocked domains, the timeout
    and the cache's lifetime. The api key is the name of its Secret, never its value.

    .. code-block:: python

        PluginWebsearchSerializer(plugin_data).data
        # {"searchProvider": "brave", "searchApiKey": "brave_search_api_key", "searchMaxResults": 5, ...}
    """

    search_api_key: "serializers.SlugRelatedField[Secret]" = serializers.SlugRelatedField(
        slug_field="name", read_only=True
    )

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataWebsearch
        fields = [
            "description",
            "search_provider",
            "search_api_key",
            "search_max_results",
            "search_safe_search",
            "search_country",
            "search_language",
            "search_freshness",
            "fetch_enabled",
            "fetch_max_characters",
            "fetch_respect_robots_txt",
            "allowed_domains",
            "blocked_domains",
            "timeout",
            "cache_ttl",
        ]


class PluginImageSearchSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataImageSearch``: an ImageSearchPlugin's settings.

    They are the search's parameters, the filters, whether urls are validated, the timeout and the cache's lifetime. The
    api key is the name of its Secret, never its value.

    .. code-block:: python

        PluginImageSearchSerializer(plugin_data).data
        # {"apiKeySecretName": "brave_search_api_key", "count": 10, "safesearch": "strict", ...}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataImageSearch
        fields = [
            "description",
            "api_key_secret_name",
            "query_terms",
            "llm_search_params",
            "count",
            "country",
            "search_lang",
            "safesearch",
            "spellcheck",
            "file_type",
            "min_width",
            "min_height",
            "allowed_domains",
            "blocked_domains",
            "validate_urls",
            "timeout",
            "cache_ttl",
        ]


class PluginFileLibrarySerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataFileLibrary``: a FileLibraryPlugin's settings.

    They are where the files are, how Smarter signs in to read them, and how the plugin chooses them. A credential is
    the name of its Secret, never its value, and the plugin's OAuth tokens are left out.

    .. code-block:: python

        PluginFileLibrarySerializer(plugin_data).data
        # {"bucket": "acme-training", "selection": "leastShown", ...}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataFileLibrary
        fields = [
            "description",
            "source",
            "bucket",
            "region",
            "prefix",
            "role_arn",
            "external_id",
            "cloudfront_domain",
            "cloudfront_key_pair_id",
            "cloudfront_private_key_secret_name",
            "folder",
            "drive_id",
            "item_id",
            "tenant",
            "oauth_client_id",
            "oauth_client_secret_secret_name",
            "service_account_key_secret_name",
            "access",
            "selection",
            "extensions",
            "content_types",
            "limit",
            "cache_ttl",
        ]


class PluginStaticSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataStatic``: a StaticPlugin's data.

    The description is left out, because the manifest's ``metadata.description`` is the same.

    .. code-block:: python

        PluginStaticSerializer(plugin_data).data
        # {"staticData": {"contact": {"name": "Willy Wonka"}}}
    """

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataStatic
        fields = ["static_data"]


class PluginSqlSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataSql``: a SqlPlugin's query.

    It is ``spec.sqlData`` of the plugin's manifest, with the description, and the SqlConnection by name.

    .. code-block:: python

        PluginSqlSerializer(plugin_data).data
        # {"connection": "stackademy", "sqlQuery": "SELECT ...", "access": "read", "limit": 10, ...}
    """

    queryset: Union[QuerySet[SqlConnection], list[SqlConnection]]
    if is_sphinx_build():
        queryset = []
    else:
        queryset = SqlConnection.objects.all()

    # in a Sphinx build, an empty list stands in for the queryset, which DRF requires of a writable field.
    connection: "serializers.SlugRelatedField[SqlConnection]" = serializers.SlugRelatedField(
        slug_field="name", queryset=queryset  # type: ignore[arg-type]
    )

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataSql
        fields = [
            "connection",
            "description",
            "parameters",
            "sql_query",
            "access",
            "test_values",
            "limit",
        ]


class PluginApiSerializer(SmarterCamelCaseSerializer):
    """
    Serializes a ``PluginDataApi``: an ApiPlugin's request.

    It has the ApiConnection by name. The parameters and the test values are left out;
    :class:`~smarter.apps.backoffice.llmtool.plugin.api.ApiPlugin` adds them to the manifest.

    .. code-block:: python

        PluginApiSerializer(plugin_data).data
        # {"connection": "stackademy", "method": "GET", "endpoint": "/api/v1/demos/...", "limit": 10, ...}
    """

    queryset: Union[QuerySet[ApiConnection], list[ApiConnection]]
    if is_sphinx_build():
        queryset = []
    else:
        queryset = ApiConnection.objects.all()

    # in a Sphinx build, an empty list stands in for the queryset, which DRF requires of a writable field.
    connection: "serializers.SlugRelatedField[ApiConnection]" = serializers.SlugRelatedField(
        slug_field="name", queryset=queryset  # type: ignore[arg-type]
    )

    # pylint: disable=missing-class-docstring
    class Meta:
        model = PluginDataApi
        fields = [
            "connection",
            "method",
            "endpoint",
            "url_params",
            "headers",
            "body",
            "limit",
        ]


class PluginSerializer(PluginMetaSerializer):
    """
    Serializes a whole plugin: its PluginMeta, with its selector, its prompt settings and its data nested.

    The data is in ``staticData``, ``sqlData`` or ``apiData``, by the plugin's class. The keys of data that the plugin
    doesn't have are absent, so any other class of plugin has none of them.
    """

    selector = PluginSelectorSerializer(source="plugin_selector_plugin", read_only=True)
    prompt = PluginPromptSerializer(source="plugin_prompt_plugin", read_only=True)
    static_data = PluginStaticSerializer(source="plugin_data_base_plugin.plugindatastatic", read_only=True)
    sql_data = PluginSqlSerializer(source="plugin_data_base_plugin.plugindatasql", read_only=True)
    api_data = PluginApiSerializer(source="plugin_data_base_plugin.plugindataapi", read_only=True)

    # pylint: disable=C0115
    class Meta(PluginMetaSerializer.Meta):
        fields = PluginMetaSerializer.Meta.fields + [
            "selector",
            "prompt",
            "static_data",
            "sql_data",
            "api_data",
        ]
