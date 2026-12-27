"""
Test that every broker knows the references that :attr:`smarter_types.kinds.SAMKinds.references` lists.

A broker says which resources use one of its own in ``dependents()``, which keeps a resource from being deleted while
another uses it, and which resources its own uses in ``references()``, from which the web console draws a dependency
tree. Both are written by hand, so a reference that is added to a manifest is easily left out of them.

For each field of :attr:`~smarter_types.kinds.SAMKinds.references`, the test saves a row that refers to another, as the
kind's broker stores that field, and asks both brokers about it. A field that is in neither :data:`SETTERS` nor
:data:`NOT_CHECKED` fails :meth:`TestReferences.test_every_reference_is_checked`.
"""

from typing import Callable
from unittest.mock import patch

from django.db import models
from django.db.models.signals import post_delete, post_save, pre_delete, pre_save

from smarter.apps.backoffice.connection.models import ApiConnection, SqlConnection
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmhost.models import LLMHost, LLMHostCompute
from smarter.apps.backoffice.llmtool.models import (
    PluginDataApi,
    PluginDataFileLibrary,
    PluginDataImageSearch,
    PluginDataSql,
    PluginDataWebsearch,
    PluginMeta,
    PluginPrompt,
)
from smarter.apps.backoffice.mcpclient.models import MCPClient
from smarter.apps.backoffice.orchestrator.models import (
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.backoffice.proxy.models import Proxy, ProxyGuardrails
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.vectorsearch.models import Vectorsearch
from smarter.apps.backoffice.vectorstore.models import VectorstoreMeta
from smarter.apps.core.account.tests.factories import (
    admin_user_factory,
    factory_account_teardown,
)
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.customdomain.models import CustomDomain
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.manifest.broker import SAMDependents
from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.interview.models import Interview
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    LLMClientAgent,
    LLMClientAPIKey,
    LLMClientGuardrails,
    LLMClientMCPClients,
    LLMClientPlugin,
    LLMClientVectorsearches,
)
from smarter.lib.typing import SmarterDictType

PATH_SEPARATOR = "__"
"""Between a JSON field and the keys inside it, as in Django's lookups.

A key of ``0`` is the first item of a list.
"""

MODELS: dict[SAMKinds, type[models.Model]] = {
    SAMKinds.API_CONNECTION: ApiConnection,
    SAMKinds.SQL_CONNECTION: SqlConnection,
    SAMKinds.DATABASE: Database,
    SAMKinds.FILE_STORE: FileStore,
    SAMKinds.AUTH_TOKEN_V2: SmarterAuthToken,
    SAMKinds.AUTH_TOKEN: SmarterAuthToken,
    SAMKinds.SECRET: Secret,
    SAMKinds.GUARDRAIL: Guardrail,
    SAMKinds.LLM_CLIENT: LLMClient,
    SAMKinds.CUSTOM_DOMAIN: CustomDomain,
    SAMKinds.CATALOG: Catalog,
    SAMKinds.INTERVIEW: Interview,
    SAMKinds.LLM_HOST: LLMHost,
    SAMKinds.LLM_HOST_COMPUTE: LLMHostCompute,
    SAMKinds.MCP_CLIENT: MCPClient,
    SAMKinds.ORCHESTRATOR: Orchestrator,
    SAMKinds.PROVIDER: Provider,
    SAMKinds.PROXY: Proxy,
    SAMKinds.VECTORSEARCH: Vectorsearch,
    SAMKinds.VECTORSTORE: VectorstoreMeta,
}
"""The Django model of each kind whose references are checked, except the plugins', which is PluginMeta."""

Setter = Callable[["TestReferences", SAMKinds, models.Model], models.Model]
"""Saves a resource of a kind that refers to another, and returns it."""


def field_value(path: str, value: object) -> tuple[str, object]:
    """
    Return the name of a model's field, and the value that holds another at a path inside it.

    :param path: The field, e.g. ``credentials``, or a JSON field with the keys inside it, e.g. ``source__plugin``.
    :param value: The value at the path.
    :returns: The field's name, and its value, e.g. ``("source", {"plugin": "menu"})``.
    """
    field_name, *keys = path.split(PATH_SEPARATOR)
    for key in reversed(keys):
        if key == "0":
            value = [value]
        else:
            value = {key: value}
    return field_name, value


def linked(field_name: str) -> Setter:
    """Create a resource whose foreign key is the other resource."""

    def setter(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
        return test.create(kind, **{field_name: target})

    return setter


def named(path: str) -> Setter:
    """Create a resource that holds the other's name, in a field or inside a JSON field."""

    def setter(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
        field_name, value = field_value(path, getattr(target, "name"))
        return test.create(kind, **{field_name: value})

    return setter


def listed(link_model: type[models.Model], source_field: str, target_field: str) -> Setter:
    """Create a resource that a row of a link table links to the other."""

    def setter(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
        source = test.create(kind)
        test.save(link_model(**{source_field: source, target_field: target}))
        return source

    return setter


def plugin_linked(data_model: type[models.Model], field_name: str) -> Setter:
    """Create a plugin whose data has the other resource as a foreign key."""

    def setter(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
        plugin = test.create(kind)
        test.save(data_model(**{"plugin": plugin, field_name: target}))
        return plugin

    return setter


def plugin_named(data_model: type[models.Model], field_name: str) -> Setter:
    """Create a plugin whose data holds the other resource's name."""

    def setter(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
        plugin = test.create(kind)
        test.save(data_model(**{"plugin": plugin, field_name: getattr(target, "name")}))
        return plugin

    return setter


def sql_plugin(test: "TestReferences", kind: SAMKinds, target: models.Model) -> models.Model:
    """Create a SqlPlugin on a SqlConnection, or on a Database, which has a SqlConnection of its own."""
    connection = target
    if isinstance(target, Database):
        connection = getattr(target, "connection")
    plugin = test.create(kind)
    test.save(PluginDataSql(plugin_id=plugin.pk, connection_id=connection.pk))
    return plugin


SETTERS: dict[tuple[SAMKinds, str], Setter] = {
    (SAMKinds.API_PLUGIN, "connection"): plugin_linked(PluginDataApi, "connection"),
    (SAMKinds.SQL_PLUGIN, "connection"): sql_plugin,
    (SAMKinds.WEBSEARCH_PLUGIN, "websearchData.search.apiKey"): plugin_linked(PluginDataWebsearch, "search_api_key"),
    (SAMKinds.IMAGE_SEARCH_PLUGIN, "imageSearchData.apiKey"): plugin_named(
        PluginDataImageSearch, "api_key_secret_name"
    ),
    (SAMKinds.FILE_LIBRARY_PLUGIN, "fileLibraryData.source.fileStore.name"): plugin_linked(
        PluginDataFileLibrary, "file_store"
    ),
    (SAMKinds.FILE_LIBRARY_PLUGIN, "fileLibraryData.source.dropbox.clientSecret"): plugin_named(
        PluginDataFileLibrary, "oauth_client_secret_secret_name"
    ),
    (SAMKinds.FILE_LIBRARY_PLUGIN, "fileLibraryData.source.oneDrive.clientSecret"): plugin_named(
        PluginDataFileLibrary, "oauth_client_secret_secret_name"
    ),
    (SAMKinds.FILE_LIBRARY_PLUGIN, "fileLibraryData.source.googleDrive.serviceAccountKey"): plugin_named(
        PluginDataFileLibrary, "service_account_key_secret_name"
    ),
    (SAMKinds.FILE_LIBRARY_PLUGIN, "fileLibraryData.source.s3.cloudfront.privateKey"): plugin_named(
        PluginDataFileLibrary, "cloudfront_private_key_secret_name"
    ),
    (SAMKinds.API_CONNECTION, "connection.apiKey"): linked("api_key"),
    (SAMKinds.API_CONNECTION, "connection.proxyPassword"): linked("proxy_password"),
    (SAMKinds.SQL_CONNECTION, "connection.password"): linked("password"),
    (SAMKinds.SQL_CONNECTION, "connection.proxyPassword"): linked("proxy_password"),
    (SAMKinds.GUARDRAIL, "config.provider"): named("config__provider"),
    (SAMKinds.LLM_CLIENT, "config.prompt.provider"): named("provider"),
    (SAMKinds.LLM_CLIENT, "config.experiment.variants.prompt.provider"): named(
        "experiment__variants__0__prompt__provider"
    ),
    (SAMKinds.LLM_CLIENT, "config.media.images.provider"): named("media__images__provider"),
    (SAMKinds.LLM_CLIENT, "config.media.speech.provider"): named("media__speech__provider"),
    (SAMKinds.LLM_CLIENT, "config.media.transcription.provider"): named("media__transcription__provider"),
    (SAMKinds.LLM_CLIENT, "config.prompt.customDomain.domain_name"): linked("custom_domain"),
    (SAMKinds.LLM_CLIENT, "config.interview"): linked("interview"),
    (SAMKinds.LLM_CLIENT, "config.agents.llmClients.name"): listed(LLMClientAgent, "llmclient", "agent"),
    (SAMKinds.LLM_CLIENT, "config.authentication.secret"): linked("authentication_secret"),
    (SAMKinds.LLM_CLIENT, "plugins"): listed(LLMClientPlugin, "llmclient", "plugin_meta"),
    (SAMKinds.LLM_CLIENT, "mcpClients"): listed(LLMClientMCPClients, "llmclient", "mcpclient"),
    (SAMKinds.LLM_CLIENT, "vectorsearches"): listed(LLMClientVectorsearches, "llmclient", "vectorsearch"),
    (SAMKinds.LLM_CLIENT, "guardrails"): listed(LLMClientGuardrails, "llmclient", "guardrail"),
    (SAMKinds.LLM_CLIENT, "apiKey"): listed(LLMClientAPIKey, "llmclient", "api_key"),
    (SAMKinds.CATALOG, "source.plugin"): named("source__plugin"),
    (SAMKinds.CATALOG, "source.mcpClient"): named("source__mcpClient"),
    (SAMKinds.INTERVIEW, "order.catalog"): linked("catalog"),
    (SAMKinds.LLM_HOST, "compute"): linked("compute"),
    (SAMKinds.LLM_HOST, "model.tokenSecret"): named("spec__model__tokenSecret"),
    (SAMKinds.LLM_HOST, "network.apiKeySecret"): linked("api_key_secret"),
    (SAMKinds.MCP_CLIENT, "config.credentials"): linked("credentials"),
    (SAMKinds.MCP_CLIENT, "config.oauth.clientSecret"): named("oauth__config__clientSecret"),
    (SAMKinds.ORCHESTRATOR, "config.harnesses.llmClientName"): listed(OrchestratorHarness, "orchestrator", "llmclient"),
    (SAMKinds.PROVIDER, "provider.api_key"): linked("api_key"),
    (SAMKinds.PROXY, "provider"): linked("provider"),
    (SAMKinds.PROXY, "apiKey"): linked("api_key_secret"),
    (SAMKinds.PROXY, "customDomain"): linked("custom_domain"),
    (SAMKinds.PROXY, "guardrails"): listed(ProxyGuardrails, "proxy", "guardrail"),
    (SAMKinds.VECTORSEARCH, "config.vectorstore_name"): linked("vectorstore"),
    (SAMKinds.VECTORSEARCH, "config.auth_secret_name"): linked("auth_secret"),
    (SAMKinds.VECTORSTORE, "connection"): linked("connection"),
    (SAMKinds.VECTORSTORE, "embeddings.provider"): linked("embeddings_provider"),
}
"""How each field of :attr:`~smarter_types.kinds.SAMKinds.references` is stored, by its kind and its path."""

for plugin_kind in SAMKinds.all_plugins():
    SETTERS[(plugin_kind, "prompt.provider")] = plugin_named(PluginPrompt, "provider")

NOT_CHECKED: dict[tuple[SAMKinds, str], str] = {
    (SAMKinds.BUDGET, "resources.name"): "A Budget limits its resources, and deleting one detaches the Budget from it.",
    (SAMKinds.PROMPT, "llmclient"): "Prompts are an LLMClient's chat history, which is deleted with it.",
    (SAMKinds.USER, "config.passwordSecret"): "The Secret's value is copied when the manifest is applied.",
}
"""The fields whose resource may be deleted, and why."""

PEOPLE = (SAMKinds.ACCOUNT, SAMKinds.USER)
"""Kinds that are kept while they own anything, not while they are named.

See :mod:`smarter.apps.core.identity.manifest.brokers.user.dependencies`.
"""

NOT_IN_REFERENCES = {(SAMKinds.SQL_PLUGIN, SAMKinds.DATABASE)}
"""A SqlPlugin on a Database is stored with the Database's SqlConnection, which is what ``references()`` returns."""


def checked_references() -> list[tuple[SAMKinds, str, tuple[SAMKinds, ...]]]:
    """Return every field that must be checked: its kind, its path, and the kinds that it may name."""
    retval = []
    for kind in SAMKinds:
        for path, named_kinds in kind.references.items():
            targets = tuple(named_kind for named_kind in named_kinds if named_kind not in PEOPLE)
            if targets and (kind, path) not in NOT_CHECKED:
                retval.append((kind, path, targets))
    return retval


class TestReferences(TestAccountMixin):
    """
    Test each broker's ``dependents()`` and ``references()`` against ``SAMKinds.references``.

    For each reference that smarter-types lists, a test saves a resource that refers to another, then expects the
    referred resource's broker to return the first as a dependent, and the first one's broker to return the other as a
    reference. :meth:`create` and :meth:`save` write the rows without signals or a model's own ``save()``, so nothing is
    deployed or queued, and :meth:`delete_saved` deletes them after the test.
    """

    saved: list[models.Model]
    counter: int

    def setUp(self):
        super().setUp()
        self.saved = []
        self.counter = 0
        self.addCleanup(self.delete_saved)

    def delete_saved(self) -> None:
        """Delete the rows that a test saved, the last first, without signals."""
        for row in reversed(self.saved):
            with patch.object(pre_delete, "send"), patch.object(post_delete, "send"):
                type(row)._base_manager.filter(pk=row.pk).delete()  # pylint: disable=protected-access

    def save(self, row: models.Model) -> models.Model:
        """
        Save a row as Django does, without its model's own ``save()``, and without signals.

        So nothing is deployed, refreshed or queued, and a row needs only the fields that the test is about.
        """
        with patch.object(pre_save, "send"), patch.object(post_save, "send"):
            models.Model.save(row)
        self.saved.append(row)
        return row

    def create(self, kind: SAMKinds, **fields: object) -> models.Model:
        """
        Save a resource of a kind, with a name of its own.

        :param kind: Its kind.
        :param fields: Its fields. Its owner is the class's user profile, unless they have another.
        :returns: The resource. A plugin is its PluginMeta.
        """
        self.counter += 1
        values: dict[str, object] = {
            "name": f"test_references_{self.hash_suffix}_{self.counter}",
            "user_profile": self.user_profile,
        }
        model = MODELS.get(kind, PluginMeta)
        if model is PluginMeta:
            values["plugin_class"] = kind.value
        elif kind == SAMKinds.SECRET:
            values["encrypted_value"] = Secret.encrypt("test")
        elif kind == SAMKinds.PROVIDER:
            values["is_active"] = True
        elif kind == SAMKinds.DATABASE:
            values["connection"] = self.create(SAMKinds.SQL_CONNECTION)
        elif model is SmarterAuthToken:
            values["user"] = self.admin_user
            values["digest"] = f"{self.hash_suffix}{self.counter}"
        elif kind == SAMKinds.PROXY and "provider" not in fields:
            values["provider"] = self.create(SAMKinds.PROVIDER)
        elif kind == SAMKinds.VECTORSEARCH and "vectorstore" not in fields:
            values["vectorstore"] = self.create(SAMKinds.VECTORSTORE)
        elif kind == SAMKinds.CUSTOM_DOMAIN:
            values["domain_name"] = f"test-{self.hash_suffix}-{self.counter}.example.com"
        values.update(fields)
        return self.save(model(**values))

    def rows_of(self, dependents: SAMDependents) -> list[models.Model]:
        """Return every row that a broker returned, of any kind."""
        retval: list[models.Model] = []
        for _, rows in dependents:
            retval.extend(rows)
        return retval

    def dependents(self, kind: SAMKinds, resource: models.Model) -> list[models.Model]:
        """Return the resources that use a resource, from the broker of its kind."""
        broker = registry.get_broker(kind.value)
        assert broker is not None
        return self.rows_of(broker.dependents(resource))

    def references(self, kind: SAMKinds, resource: models.Model) -> list[models.Model]:
        """Return the resources that a resource uses, from the broker of its kind."""
        broker = registry.get_broker(kind.value)
        assert broker is not None
        return self.rows_of(broker.references(resource))

    def test_every_reference_is_checked(self):
        """A reference that is added to SAMKinds must be stored here, or left out for a reason."""
        checked = {(kind, path) for kind, path, _ in checked_references()}
        self.assertEqual(checked - set(SETTERS), set(), "add these to SETTERS, or to NOT_CHECKED with the reason")
        self.assertEqual(set(SETTERS) - checked, set(), "SAMKinds.references no longer has these")
        for kind, path in NOT_CHECKED:
            self.assertIn(path, kind.references)

    def test_brokers_know_every_reference(self):
        """A resource that another refers to has it as a dependent, and the other has it as a reference."""
        for kind, path, targets in checked_references():
            for target_kind in targets:
                with self.subTest(kind=kind.value, path=path, names=target_kind.value):
                    target = self.create(target_kind)
                    source = SETTERS[(kind, path)](self, kind, target)
                    dependents = self.dependents(target_kind, target)
                    self.assertEqual(dependents.count(source), 1, "dependents() of what is named")
                    if (kind, target_kind) not in NOT_IN_REFERENCES:
                        references = self.references(kind, source)
                        self.assertEqual(references.count(target), 1, "references() of what names it")

    def test_every_foreign_key_to_a_secret(self):
        """
        Each foreign key to Secret, of any model, is a condition of one of the queries of a Secret's dependents.

        Most of the keys are ``SET_NULL``. If a Secret's ``dependents()`` left one out, the Secret could be deleted
        while it is in use, and the resource would silently lose its credential.
        """
        secret = self.create(SAMKinds.SECRET)
        broker = registry.get_broker(SAMKinds.SECRET.value)
        assert broker is not None
        conditions = []
        for _, rows in broker.dependents(secret):
            # the rows that are found by name are generators, which have no query.
            if isinstance(rows, models.QuerySet):
                _, _, condition = str(rows.query).partition(" WHERE ")
                conditions.append((str(rows.query), condition))

        relations = []
        # include_hidden adds the keys whose related_name is "+".
        for field in Secret._meta.get_fields(include_hidden=True):
            if isinstance(field, models.ManyToOneRel):
                relations.append(field)
        self.assertGreater(len(relations), 10)
        for relation in relations:
            table = relation.related_model._meta.db_table
            column = relation.field.column
            with self.subTest(table=table, column=column):
                found = any(
                    f"`{table}`" in query and f"`{column}` = {secret.pk}" in condition
                    for query, condition in conditions
                )
                self.assertTrue(found, "add the model to SAMSecretBroker.dependents()")

    def test_oauth_tokens(self):
        """The Secrets of OAuth tokens, which no manifest names, are in use by the plugin or MCPClient they belong to."""
        plugin = self.create(SAMKinds.FILE_LIBRARY_PLUGIN)
        access_token = self.create(SAMKinds.SECRET)
        refresh_token = self.create(SAMKinds.SECRET)
        # create() returns a row of any model.
        assert isinstance(plugin, PluginMeta)
        assert isinstance(access_token, Secret) and isinstance(refresh_token, Secret)
        self.save(
            PluginDataFileLibrary(plugin=plugin, oauth_access_token=access_token, oauth_refresh_token=refresh_token)
        )
        mcp_token = self.create(SAMKinds.SECRET)
        mcpclient = self.create(SAMKinds.MCP_CLIENT, oauth_refresh_token=mcp_token)
        cases = (
            (SAMKinds.FILE_LIBRARY_PLUGIN, plugin, access_token),
            (SAMKinds.FILE_LIBRARY_PLUGIN, plugin, refresh_token),
            (SAMKinds.MCP_CLIENT, mcpclient, mcp_token),
        )
        for kind, source, token in cases:
            with self.subTest(kind=kind.value, token=token.pk):
                self.assertEqual(self.dependents(SAMKinds.SECRET, token), [source])
                self.assertIn(token, self.references(kind, source))

    def test_a_name_is_looked_up_for_its_owner(self):
        """A resource that names another only depends on the one that its own owner finds, not on a namesake."""
        other_user, other_account, other_profile = admin_user_factory()
        self.addCleanup(factory_account_teardown, other_user, other_account, other_profile)
        # a superuser may use every account's Secrets, which is not what this is about.
        self.user_profile.user.is_superuser = False
        self.user_profile.user.save()
        self.addCleanup(self.make_superuser)
        cases: tuple[tuple[SAMKinds, str, SAMKinds], ...] = (
            (SAMKinds.IMAGE_SEARCH_PLUGIN, "imageSearchData.apiKey", SAMKinds.SECRET),
            (SAMKinds.LLM_HOST, "model.tokenSecret", SAMKinds.SECRET),
            (SAMKinds.MCP_CLIENT, "config.oauth.clientSecret", SAMKinds.SECRET),
            (SAMKinds.CATALOG, "source.plugin", SAMKinds.STATIC_PLUGIN_V2),
            (SAMKinds.CATALOG, "source.mcpClient", SAMKinds.MCP_CLIENT),
        )
        for kind, path, target_kind in cases:
            with self.subTest(kind=kind.value, path=path):
                target = self.create(target_kind)
                namesake = self.create(target_kind, user_profile=other_profile, name=getattr(target, "name"))
                source = SETTERS[(kind, path)](self, kind, target)
                self.assertIn(source, self.dependents(target_kind, target))
                self.assertNotIn(source, self.dependents(target_kind, namesake))

    def make_superuser(self) -> None:
        """Make the class's admin a superuser again."""
        self.user_profile.user.is_superuser = True
        self.user_profile.user.save()

    def test_a_missing_resource(self):
        """A resource that names one that doesn't exist refers to nothing, rather than failing."""
        cases: tuple[tuple[SAMKinds, SmarterDictType], ...] = (
            (SAMKinds.LLM_HOST, {"spec": {"model": {"tokenSecret": "no_such_secret"}}}),
            (SAMKinds.CATALOG, {"source": {"plugin": "no_such_plugin"}}),
            (SAMKinds.CATALOG, {"source": {"mcpClient": "no_such_mcpclient"}}),
            (SAMKinds.MCP_CLIENT, {"oauth": {"config": {"clientSecret": "no_such_secret"}}}),
        )
        for kind, fields in cases:
            with self.subTest(kind=kind.value, fields=fields):
                resource = self.create(kind, **fields)
                self.assertEqual(self.references(kind, resource), [])
