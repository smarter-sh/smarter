"""Test an app's architecture: the plan of its manifests, the diagram, and when the diagram is redrawn."""

import datetime
from typing import Optional

import defusedxml.ElementTree as ElementTree
import yaml
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pydantic import JsonValue

from smarter.apps.backoffice.api.v1.contract.sam import sam_schema
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.appbuilder.api.web.urls import (
    AppBuilderApiWebReverseNames as Names,
)
from smarter.apps.frontoffice.appbuilder.architecture import drawing, plan, tree
from smarter.apps.frontoffice.appbuilder.const import ARCHITECTURE_PATH
from smarter.apps.frontoffice.appbuilder.manifests import ManifestIdentity
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.tasks import projects as tasks
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.lib.typing import SmarterDictType

from .base_classes import GUARDRAIL, TestAppProjectBase

DESK = "src/frontoffice/llm-clients/desk.yaml"
DOSAGE = "src/backoffice/guardrails/dosage.yaml"
SVG = "{http://www.w3.org/2000/svg}"


def manifest(kind: str, name: str, spec: Optional[JsonValue] = None) -> str:
    """Return a manifest's text."""
    document = {"apiVersion": "smarter.sh/v1", "kind": kind, "metadata": {"name": name}, "spec": spec or {}}
    return yaml.safe_dump(document)


def planned(kind: str, name: str, spec: Optional[JsonValue] = None) -> plan.PlannedManifest:
    """Return a manifest as the plan reads it."""
    return plan.planned_manifest(f"src/{name}.yaml", ManifestIdentity(kind=kind, name=name), manifest(kind, name, spec))


def shape(node: plan.PlanNode) -> JsonValue:
    """Return a node's name, or its kind if it has none, and those beneath it."""
    label = node.name or node.kind
    if not node.children:
        return label
    return {label: [shape(child) for child in node.children]}


def schema_has(schema: SmarterDictType, part: SmarterDictType, keys: list[str]) -> bool:
    """Return whether a kind's JSON Schema has a field, crossing lists and what is optional."""
    reference = part.get("$ref")
    if reference:
        return schema_has(schema, schema["$defs"][reference.split("/")[-1]], keys)
    alternatives = part.get("anyOf") or part.get("allOf")
    if alternatives:
        return any(schema_has(schema, alternative, keys) for alternative in alternatives)
    if part.get("type") == "array":
        return schema_has(schema, part["items"], keys)
    if not keys:
        return part.get("type") == "string"
    field = part.get("properties", {}).get(keys[0])
    return field is not None and schema_has(schema, field, keys[1:])


class TestArchitecture(TestAppProjectBase):
    """
    Test that the repository's diagram and the page display the same tree, which the manifests determine.

    The tests save manifests with the function that a Celery worker runs, which also draws the diagram. :meth:`texts`
    reads the names in the diagram, and :meth:`live` requests the tree that the page displays. They prove these rules:

    - A resource is beneath each resource that uses it, and one that nothing uses is beneath the app.
    - Resources that refer to each other appear without an endless tree, and a tree that grows too large is cut.
    - Every reference that the tree follows is a field of the kind's schema, and none of them contains a credential.
    - The diagram is drawn again when a manifest or the app's name changes.
    - The status of a deployment comes from the database, and never from the cluster.

    The project's name contains ``<`` and ``>``, which the diagram must escape to be valid XML.
    """

    def setUp(self):
        super().setUp()
        self.project = self.new_project("Clinic <front> desk")

    def save(self, path: str, content: str, kind: str, name: str) -> None:
        """Have a worker save a manifest."""
        self.assertTrue(tasks.save_app_file(self.project.pk, path, content, timezone.now().isoformat(), kind, name))

    def picture(self) -> AppFile:
        """Return the project's picture."""
        return AppFile.objects.get(project=self.project, path=ARCHITECTURE_PATH)

    def texts(self) -> list[str]:
        """Return the picture's texts, which also shows that it is valid XML."""
        root = ElementTree.fromstring(self.picture().content)
        return [element.text or "" for element in root.iter(f"{SVG}text")]

    def live(self) -> SmarterDictType:
        """Return the tree that the page shows."""
        client = Client()
        client.force_login(self.non_admin_user)
        url = reverse(f"{Names.namespace}:{Names.architecture}", kwargs={"hashed_id": self.project.hashed_id})
        response = client.post(url, data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content[:500])
        return response.json()["tree"]

    def test_every_reference_is_a_field_of_its_kind(self):
        """A field that a kind renames would silently lose the resources that it names."""
        for kind, fields in [*SAMKinds.all_references().items(), *plan.REFERENCES.items()]:
            schema = sam_schema(SAMKinds(kind).value)
            for path in fields:
                with self.subTest(kind=kind, path=path):
                    self.assertTrue(schema_has(schema, schema["properties"]["spec"], path.split(".")))

    def test_which_references_are_in_the_tree(self):
        """Those of smarter-types, without a Budget's and those to people, and with an LLMClient's extensions."""
        self.assertNotIn(SAMKinds.BUDGET.value, plan.REFERENCES)
        llmclient = plan.REFERENCES[SAMKinds.LLM_CLIENT.value]
        self.assertEqual(llmclient["plugins"], plan.PLUGINS)
        self.assertEqual(llmclient["extensions"], (plan.EXTENSION_KIND,))
        self.assertEqual(llmclient["apiKey"], (SAMKinds.AUTH_TOKEN_V2.value, SAMKinds.AUTH_TOKEN.value))
        for path in ("config.approval.approvers", "config.agents.llmClients.accountNumber"):
            self.assertIn(path, SAMKinds.LLM_CLIENT.references)
            self.assertNotIn(path, llmclient)

    def test_a_certificates_key_is_not_a_reference(self):
        """A SqlConnection's sslKey is the key itself, which must never become the name of a node."""
        spec: JsonValue = {"connection": {"password": "clinic_password", "sslKey": "the key's PEM content"}}
        references = plan.references_of(SAMKinds.SQL_CONNECTION.value, spec)
        self.assertEqual([reference.name for reference in references], ["clinic_password"])

    def test_a_catalog_uses_its_source(self):
        """The plugin that a Catalog reads its items from is beneath the Catalog."""
        nodes = [planned("Catalog", "menu", {"source": {"plugin": "dishes"}}), planned("SqlPlugin", "dishes")]
        self.assertEqual(shape(plan.AppPlan("X", nodes).tree()), {"X": [{"menu": ["dishes"]}]})

    def test_what_an_app_is_built_from(self):
        """Each resource is beneath the one that uses it, and what nothing uses is beneath the app."""
        llm: JsonValue = {
            "config": {
                "prompt": {
                    "provider": "openai",
                    "deployed": True,
                    "customDomain": {"domain_name": "clinic.example"},
                },
                "agents": {"llmClients": [{"name": "nurse"}]},
            },
            "plugins": ["visits", "elsewhere"],
        }
        nodes = [
            planned("LLMClient", "desk", llm),
            planned("LLMClient", "nurse"),
            planned("SqlPlugin", "visits", {"connection": "clinic"}),
            planned("Database", "clinic"),
            planned("CustomDomain", "clinic_domain", {"config": {"domainName": "clinic.example"}}),
            planned("Budget", "monthly"),
        ]
        root = plan.AppPlan("Clinic", nodes).tree()
        made = [plan.DNS_KIND, plan.TLS_KIND, plan.INGRESS_KIND]
        visits = {"visits": [{"clinic": [plan.MARIADB_KIND]}]}
        desk = {"desk": ["openai", "clinic_domain", "nurse", visits, "elsewhere", *made]}
        self.assertEqual(shape(root), {"Clinic": [desk, "monthly"]})
        elsewhere = root.children[0].children[4]
        self.assertEqual((elsewhere.path, elsewhere.kind), ("", plan.ANY_PLUGIN))

    def test_resources_that_name_each_other(self):
        """Two LLMClients that ask each other are both in the tree, which ends."""

        def asks(name: str) -> SmarterDictType:
            return {"config": {"agents": {"llmClients": [{"name": name}]}}}

        nodes = [planned("LLMClient", "a", asks("b")), planned("LLMClient", "b", asks("a"))]
        self.assertEqual(shape(plan.AppPlan("X", nodes).tree()), {"X": [{"a": [{"b": ["a"]}]}]})
        itself = planned("LLMClient", "a", asks("a"))
        self.assertEqual(shape(plan.AppPlan("X", [itself]).tree()), {"X": [{"a": ["a"]}]})

    def test_a_tree_that_would_never_end(self):
        """Resources that each use all of the next ones make a tree that is cut, and a picture that says so."""
        nodes = []
        for position in range(14):
            names: list[JsonValue] = [{"name": f"n{later}"} for later in range(position + 1, 14)]
            nodes.append(planned("LLMClient", f"n{position}", {"config": {"agents": {"llmClients": names}}}))
        root = plan.AppPlan("X", nodes).tree()
        rows = drawing.rows_of(root)
        self.assertLess(len(rows), 14 * plan.MAXIMUM_NODES)
        svg = drawing.draw(root)
        self.assertIn(f"And {len(rows) - drawing.MAXIMUM_ROWS} more", svg)
        self.assertLess(len(svg), 60_000)

    def test_manifests_that_cannot_be_read(self):
        """A person may be in the middle of changing one."""
        identity = ManifestIdentity(kind="LLMClient", name="desk")
        for content in ("kind: [", "- a", "kind: LLMClient", "spec: {config: 3, plugins: {a: b}}"):
            with self.subTest(content=content):
                read = plan.planned_manifest(DESK, identity, content)
                self.assertEqual((read.references, read.is_deployed), ((), False))

    def test_the_picture_follows_the_manifests(self):
        """A worker draws it when a manifest is written or deleted, and when the app is renamed."""
        self.save(DOSAGE, GUARDRAIL.format(name="dosage", description="x"), "Guardrail", "dosage")
        desk = manifest("LLMClient", "desk", {"guardrails": ["dosage"], "config": {"prompt": {"deployed": True}}})
        self.save(DESK, desk, "LLMClient", "desk")
        made = [plan.DNS_KIND, plan.TLS_KIND, plan.INGRESS_KIND]
        app = ["APP", "Clinic <front> desk"]
        self.assertEqual(self.texts(), [*app, "LLMCLIENT", "desk", "GUARDRAIL", "dosage", *made])

        drawn_at = self.picture().written_at
        self.save(DESK, f"# The front desk.\n{desk}", "LLMClient", "desk")
        self.assertEqual(self.picture().written_at, drawn_at)

        self.assertTrue(tasks.delete_app_file(self.project.pk, DESK, timezone.now().isoformat()))
        self.assertEqual(self.texts(), [*app, "GUARDRAIL", "dosage"])
        AppProject.objects.filter(pk=self.project.pk).update(name="Vet\x00 line " + "x" * 80)
        self.project.refresh_from_db()
        self.assertTrue(drawing.save_architecture(self.project))
        self.assertTrue(self.texts()[1].startswith("Vet line xxx"))
        self.assertTrue(self.texts()[1].endswith("…"))

    def test_a_manifest_that_is_applied_before_it_is_saved(self):
        """The later save has the same moment, and changes nothing."""
        moment = datetime.datetime(2026, 12, 24, tzinfo=datetime.timezone.utc).isoformat()
        text = GUARDRAIL.format(name="dosage", description="x")
        arguments = (self.project.pk, DOSAGE, text, moment, "Guardrail", "dosage")
        self.assertTrue(tasks.save_app_apply(*arguments))
        self.assertFalse(tasks.save_app_file(*arguments))
        self.assertIn("dosage", self.texts())

    def test_an_app_without_resources(self):
        """The picture and the page show the app alone."""
        self.assertTrue(drawing.save_architecture(self.project))
        self.assertEqual(len(self.texts()), 3)
        live = self.live()
        self.assertEqual((live["kind"], live["name"], live["children"]), ("App", self.project.name, []))

    def test_before_anything_is_applied(self):
        """Everything is planned, but what the platform has already, or what nobody has made."""
        secret = Secret(name=f"desk_key_{self.hash_suffix}", user_profile=self.non_admin_user_profile)
        secret.encrypted_value = Secret.encrypt("not-to-be-seen")
        secret.save()
        self.addCleanup(secret.delete)
        # an LLMClient's apiKey names a Smarter api key, and its authentication a Secret.
        api_key, _ = SmarterAuthToken.objects.create(  # type: ignore[misc]
            user=self.non_admin_user,
            user_profile=self.non_admin_user_profile,
            name=f"desk_api_key_{self.hash_suffix}",
            description="Test API Key",
        )
        self.addCleanup(api_key.delete)
        spec: JsonValue = {
            "apiKey": api_key.name,
            "guardrails": ["nobody_made_this"],
            "extensions": ["nobody-made-this"],
            "config": {
                "prompt": {"deployed": True, "customDomain": {"domain_name": "nobody.example"}},
                "authentication": {"secret": secret.name},
            },
        }
        self.save(DESK, manifest("LLMClient", "desk", spec), "LLMClient", "desk")
        [desk] = self.live()["children"]
        self.assertEqual((desk["status"], desk["recordLocator"], desk["url"]), ("planned", None, None))
        found = {child["name"] or child["kind"]: child["status"] for child in desk["children"]}
        self.assertEqual(
            found,
            {
                "nobody.example": "missing",
                "nobody-made-this": "missing",
                "nobody_made_this": "missing",
                secret.name: None,
                api_key.name: None,
                plan.DNS_KIND: "planned",
                plan.TLS_KIND: "planned",
                plan.INGRESS_KIND: "planned",
            },
        )
        locators = {child["name"]: child["recordLocator"] for child in desk["children"]}
        self.assertEqual(locators[secret.name], secret.record_locator)
        self.assertEqual(locators[api_key.name], api_key.record_locator)

    def test_how_far_a_deployment_is(self):
        """What the deployment recorded says what the platform has, and nothing asks the cluster."""
        dns = LLMClient.DnsVerificationStatusChoices
        tls = LLMClient.TlsCertificateIssuanceStatusChoices
        cases = [
            (dns.VERIFYING, tls.NO_CERTIFICATE, ["pending", "pending", "pending"]),
            (dns.VERIFIED, tls.REQUESTED, ["ready", "pending", "ready"]),
            (dns.VERIFIED, tls.ISSUED, ["ready", "ready", "ready"]),
            (dns.FAILED, tls.FAILED, ["failed", "failed", "pending"]),
        ]
        self.llmclient.deployed = True
        self.addCleanup(self.llmclient.refresh_from_db)
        for dns_status, tls_status, expected in cases:
            with self.subTest(dns=dns_status, tls=tls_status):
                self.llmclient.dns_verification_status = dns_status.value
                self.llmclient.tls_certificate_issuance_status = tls_status.value
                nodes = tree.deployment_nodes(self.llmclient)
                self.assertEqual([node.status for node in nodes], expected)
                self.assertEqual({node.name for node in nodes}, {self.llmclient.hostname})
