"""Test Deboard, on the MariaDB server of the Docker stack: exporting an app with its data, and removing it."""

import gzip
import io
import zipfile
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

import yaml
from django.test import Client
from django.urls import reverse
from django.utils import timezone
from pydantic import JsonValue

from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.llmtool.models import PluginMeta
from smarter.apps.backoffice.storage import databases, server
from smarter.apps.backoffice.storage.files import save_file
from smarter.apps.backoffice.storage.models import Database, FileStore
from smarter.apps.backoffice.storage.provide import provide
from smarter.apps.backoffice.storage.tests.base_classes import TestStorageBase
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    AppDeboard,
    AppRemovalResult,
)
from smarter.apps.frontoffice.appbuilder.api.web.urls import (
    AppBuilderApiWebReverseNames as Names,
)
from smarter.apps.frontoffice.appbuilder.applies import apply_project
from smarter.apps.frontoffice.appbuilder.deboard import archive, state
from smarter.apps.frontoffice.appbuilder.deboard.differences import (
    differences_of,
    different_fields,
)
from smarter.apps.frontoffice.appbuilder.manifests import (
    ManifestIdentity,
    own_resource,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppSecret
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.tasks.deboard import build_app_deboard_pack
from smarter.apps.frontoffice.llmclient.models import LLMClient, LLMClientGuardrails
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)

from .base_classes import TestAppProjectBase

DOSAGE = "src/backoffice/guardrails/dosage.yaml"
CLINIC = "src/backoffice/databases/clinic.yaml"
NURSE = "src/frontoffice/llm-clients/a-nurse.yaml"
DESK = "src/frontoffice/llm-clients/z-desk.yaml"
SECRET_VALUE = "not-to-be-seen"


class TestDeboard(TestAppProjectBase, TestStorageBase, TestLLMClientQueuedTasksMixin):
    """
    Test that a user can apply an app, download it, and remove it.

    :meth:`apply_app` applies the manifests in ``data/deboard/app.yaml``: two LLMClients, one of which uses the other, a
    Guardrail, a Database and a FileStore. The Database is real, on the MariaDB server of the Docker stack. The private
    bucket is in memory, and the tests do the work of the Celery workers by calling the tasks' functions. The page's
    requests go through the web console's API.

    The tests prove these rules:

    - The archive contains the repository, every row and every file, and no value of a Secret.
    - An app can be removed only after the user has downloaded an archive that accounts for all of its data.
    - A resource that something else uses is kept, with the reason, and the removal can be tried again.
    - Only resources that the app created and the user still owns are deleted.
    - The archive lists each way in which a manifest differs from its resource, and ignores differences without an
      effect.
    - One archive is built at a time, and a failed or expired one doesn't block the next.
    """

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.non_admin_user)
        self.project = self.new_project("Clinic front desk")
        self.addCleanup(state.forget_pack, self.project.pk)

    def post(self, name: str):
        """POST to one of the api's urls, for the test's project."""
        url = reverse(f"{Names.namespace}:{name}", kwargs={"hashed_id": self.project.hashed_id})
        return self.client.post(url, data="{}", content_type="application/json")

    def save(self, path: str, content: str, kind: str = "", name: str = "") -> AppFile:
        """Save a file of the project's."""
        return AppFile.objects.create(
            project=self.project, path=path, content=content, kind=kind, name=name, written_at=timezone.now()
        )

    def delete_app(self) -> None:
        """Delete what the test's app left on the platform, and on the database server."""
        owned = {"user_profile": self.non_admin_user_profile}
        # the LLMClient that asks another is deleted before it.
        for llmclient in LLMClient.objects.filter(**owned).order_by("name"):
            llmclient.delete()
        for database in Database.objects.filter(**owned):
            self.delete_database(database)
        FileStore.objects.filter(**owned).delete()
        Guardrail.objects.filter(**owned).delete()
        Secret.objects.filter(**owned).delete()

    def apply_app(self) -> None:
        """Write the app's manifests and apply them, as the page does, and do what the workers do then."""
        self.addCleanup(self.delete_app)
        text = self.data_text().replace("SUFFIX", str(self.hash_suffix))
        manifests = yaml.safe_load(text)
        for path, manifest in manifests.items():
            self.save(path, yaml.safe_dump(manifest), manifest["kind"], manifest["metadata"]["name"])
        results = apply_project(self.project, list(manifests))
        self.assertEqual([(result.status, result.message) for result in results], [("applied", "")] * len(manifests))
        for file in AppFile.objects.filter(project=self.project):
            AppFile.objects.filter(pk=file.pk).update(
                applied_digest=content_digest(file.content), applied_at=timezone.now()
            )
        self.database = Database.objects.get(user_profile=self.non_admin_user_profile)
        databases.provision(self.database.pk)
        self.database.refresh_from_db()
        self.file_store = FileStore.objects.get(user_profile=self.non_admin_user_profile)
        provide(self.file_store)
        self.file_store.refresh_from_db()

    def data_text(self) -> str:
        """Return the text of the app's manifests."""
        path = Path(__file__).parent / "data" / "deboard" / "app.yaml"
        return path.read_text(encoding="utf-8")

    def prepare(self) -> AppDeboard:
        """Prepare the download, as the page and then a worker do, and return how far it is."""
        response = self.post(Names.deboard_prepare)
        self.assertEqual(response.status_code, HTTPStatus.ACCEPTED)
        build_app_deboard_pack(*self.app_builder_tasks["build_app_deboard_pack"].delay.call_args.args)
        return self.status()

    def status(self) -> AppDeboard:
        """Return how far the download is, as the page reads it."""
        response = self.post(Names.deboard)
        self.assertNotIn("storage.memory.example", response.content.decode())
        return AppDeboard.model_validate(response.json())

    def zip_file(self) -> zipfile.ZipFile:
        """Return the one file that was uploaded."""
        keys = [key for key in self.objects if key.startswith(archive.STORAGE_PREFIX)]
        self.assertEqual(len(keys), 1)
        return zipfile.ZipFile(io.BytesIO(self.objects[keys[0]].content))

    def remove(self) -> dict[str, str]:
        """Remove the app, and return what became of each resource, by its manifest's path."""
        response = self.post(Names.remove)
        self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
        results = AppRemovalResult.model_validate(response.json()).results
        self.messages = {item.path: item.message for item in results}
        return {item.path: item.status for item in results}

    def test_the_whole_way_out(self):
        """The download has the repository, the rows and the files, and only then can the app be removed."""
        self.apply_app()
        self.as_owner(self.database, "CREATE TABLE visits (name VARCHAR(20))")
        self.as_owner(self.database, "INSERT INTO visits VALUES ('Vaccine day')")
        save_file(self.file_store, "2026/welcome.txt", b"Welcome.", "text/plain")
        self.save("docs/Design.md", "# The clinic")
        AppSecret.objects.create(project=self.project, name="booking_key", description="The booking system's key.")
        secret = Secret(name="booking_key", user_profile=self.non_admin_user_profile)
        secret.encrypted_value = Secret.encrypt(SECRET_VALUE)
        secret.save()

        self.assertEqual(self.status().status, "none")
        self.assertEqual(self.post(Names.remove).status_code, HTTPStatus.CONFLICT)
        ready = self.prepare()
        self.assertEqual((ready.status, ready.step, ready.has_link), ("ready", "", True))
        self.assertEqual(ready.differences, [])
        self.assertEqual(ready.databases, [f"Database {self.database.name}"])
        self.assertEqual(ready.file_stores, [f"FileStore {self.file_store.name}"])

        zipped = self.zip_file()
        root = "clinic-front-desk"
        self.assertEqual(zipped.read(f"{root}/repository/docs/Design.md"), b"# The clinic")
        self.assertIn(f"{root}/repository/{DESK}", zipped.namelist())
        sql = gzip.decompress(zipped.read(f"{root}/databases/{self.database.name}.sql.gz")).decode()
        self.assertIn("CREATE TABLE `visits`", sql)
        self.assertIn("Vaccine day", sql)
        self.assertEqual(zipped.read(f"{root}/files/{self.file_store.name}/2026/welcome.txt"), b"Welcome.")
        readme = zipped.read(f"{root}/README.md").decode()
        self.assertIn("- `booking_key`: The booking system's key.", readme)
        self.assertIn("The repository and the platform agreed", readme)
        self.assertNotIn(SECRET_VALUE, "".join(zipped.read(name).decode("latin-1") for name in zipped.namelist()))

        # preparing it isn't enough: the person must have it.
        self.assertEqual(self.post(Names.remove).status_code, HTTPStatus.CONFLICT)
        url = self.post(Names.deboard_download).json()["url"]
        self.assertIn(archive.STORAGE_PREFIX, url)
        self.assertTrue(self.status().is_downloaded)
        # the desk asks the nurse, so the nurse is deleted once the desk is gone, and the guardrail after both.
        self.assertEqual(set(self.remove().values()), {"deleted"})
        self.assertEqual(len(self.messages), 5)
        self.assertFalse(LLMClient.objects.filter(user_profile=self.non_admin_user_profile).exists())
        self.assertFalse(Database.objects.filter(pk=self.database.pk).exists())
        self.assertEqual(self.queued("remove_database")[0][0], self.database.database_name)
        # what the person entered themselves stays, as the project does.
        self.assertTrue(Secret.objects.filter(pk=secret.pk).exists())
        states = {file.state for file in AppFile.objects.filter(project=self.project).exclude(kind="")}
        self.assertEqual(states, {"new"})
        self.assertEqual(self.status().status, "none")
        server.drop_database(str(self.database.database_name))

    def test_the_architecture_of_an_applied_app(self):
        """The page shows what the platform has of the app: its resources, its addresses and its data."""
        self.apply_app()
        guardrail = AppFile.objects.get(project=self.project, path=DOSAGE)
        AppFile.objects.filter(pk=guardrail.pk).update(content=f"# Changed.\n{guardrail.content}")
        desks = LLMClient.objects.filter(name=f"deboard_desk_{self.hash_suffix}")
        desks.update(deployed=True, dns_verification_status=LLMClient.DnsVerificationStatusChoices.VERIFIED)
        self.save("src/backoffice/guardrails/gone.yaml", "x: [", "Guardrail", "never_applied")

        def by_name(node) -> dict[str, dict]:
            return {child["name"]: child for child in node["children"]}

        root = by_name(self.post(Names.architecture).json()["tree"])
        letters = root[self.file_store.name]
        self.assertEqual(
            [(child["kind"], child["name"], child["status"], child["usedBytes"]) for child in letters["children"]],
            [("S3 folder", self.file_store.folder, "ready", 0)],
        )
        database = root[self.database.name]
        self.assertEqual(database["status"], "applied")
        kinds = {child["kind"]: child for child in database["children"]}
        self.assertEqual(sorted(kinds), ["MariaDB database", "Secret", "SqlConnection"])
        self.assertEqual(kinds["MariaDB database"]["limitBytes"], self.database.limit_bytes)
        desk = root[f"deboard_desk_{self.hash_suffix}"]
        self.assertTrue(desk["detailUrl"].startswith("/api/web/console/resource/LLMClient/llmclient-"))
        # the nurse and the guardrail are beneath the desk, and not beneath the app too.
        self.assertNotIn(f"deboard_nurse_{self.hash_suffix}", root)
        beneath = {child["kind"]: child["status"] for child in desk["children"]}
        self.assertEqual(beneath["Guardrail"], "modified")
        self.assertEqual((beneath["DNS record"], beneath["TLS certificate"]), ("ready", "pending"))

        # one manifest is deleted, and another's resource is.
        AppFile.objects.filter(project=self.project, path=DESK).update(is_deleted=True, content="")
        self.file_store.delete()
        root = by_name(self.post(Names.architecture).json()["tree"])
        self.assertEqual(root[f"deboard_desk_{self.hash_suffix}"]["status"], "leftover")
        self.assertEqual(root[f"deboard_nurse_{self.hash_suffix}"]["status"], "applied")
        self.assertEqual(root[f"deboard_letters_{self.hash_suffix}"]["status"], "missing")
        self.assertEqual(root["never_applied"]["status"], "planned")

    def test_what_differs(self):
        """Each way in which the repository and the platform disagree, and no other."""
        self.apply_app()
        self.assertEqual(differences_of(self.project), [])
        self.save("src/backoffice/guardrails/new.yaml", "kind: Guardrail", "Guardrail", "deboard_new")
        Guardrail.objects.filter(user_profile=self.non_admin_user_profile).update(description="Changed in the console.")
        AppFile.objects.filter(project=self.project, path=CLINIC).update(content="kind: Database\n")
        AppFile.objects.filter(project=self.project, path=NURSE).update(is_deleted=True, content="")
        LLMClient.objects.filter(name=f"deboard_desk_{self.hash_suffix}").delete()
        found = {item.path: (item.state, item.fields) for item in differences_of(self.project)}
        expected = {
            DOSAGE: ("changed", ["metadata.description"]),
            CLINIC: ("modified", []),
            NURSE: ("deleted", []),
            DESK: ("missing", []),
            "src/backoffice/guardrails/new.yaml": ("new", []),
        }
        self.assertEqual(found, expected)
        # a changed manifest that names another resource, and a deleted one whose resource is gone too.
        AppFile.objects.filter(project=self.project, path=CLINIC).update(name="deboard_renamed")
        LLMClient.objects.filter(user_profile=self.non_admin_user_profile).delete()
        found = {item.path: (item.state, item.fields) for item in differences_of(self.project)}
        self.assertEqual(found[CLINIC], ("missing", []))
        self.assertNotIn(NURSE, found)
        readme = archive.readme_text(self.project, state.DeboardPack(pack_id="x"), timezone.now())
        self.assertIn("Smarter keeps no data for this app.", readme)
        lines = "\n".join(archive.difference_lines(differences_of(self.project)))
        self.assertIn("was changed on the platform since it was applied: `metadata.description`.", lines)

    def test_a_manifest_that_cannot_be_compared(self):
        self.apply_app()
        module = "smarter.apps.frontoffice.appbuilder.deboard.differences"
        with patch(f"{module}.services.manifest_data", return_value=(None, "broken")):
            self.assertEqual({item.state for item in differences_of(self.project)}, {"unknown"})
        broken = "kind: ["
        AppFile.objects.filter(project=self.project, path=DOSAGE).update(
            content=broken, applied_digest=content_digest(broken)
        )
        self.assertEqual([(item.path, item.state) for item in differences_of(self.project)], [(DOSAGE, "unknown")])

    def test_which_values_mean_the_same(self):
        same: list[tuple[JsonValue, JsonValue]] = [
            ({"a": 0.5}, {"a": "0.50", "b": 1}),
            ({"search_type": True}, {"searchType": "True"}),
            ({"a": ["x", "y"]}, {"a": ["y", "x"]}),
            ({"a": None}, {"a": []}),
            ({"a": "text\n"}, {"a": "text"}),
            ({"deployed": True}, {"deployed": False}),
            ({"a": [{"b": 1}]}, {"a": [{"b": 1, "c": 2}]}),
        ]
        for manifest, described in same:
            with self.subTest(manifest=manifest):
                self.assertEqual(different_fields(manifest, described, "spec"), [])
        different: list[tuple[JsonValue, JsonValue, str]] = [
            ({"a": {"b": 1}}, {"a": {"b": 2}}, "spec.a.b"),
            ({"a": {"b": 1}}, {}, "spec.a.b"),
            ({"a": ["x"]}, {"a": ["x", "y"]}, "spec.a"),
            ({"a": ["x"]}, {"a": ["y"]}, "spec.a"),
            ({"a": True}, {"a": "False"}, "spec.a"),
        ]
        for manifest, described, field in different:
            with self.subTest(manifest=manifest):
                self.assertEqual(different_fields(manifest, described, "spec"), [field])

    def test_what_something_else_uses_is_kept(self):
        """A resource that the person's other LLMClient uses stays, and removing it can be tried again."""
        self.apply_app()
        guardrail = Guardrail.objects.get(user_profile=self.non_admin_user_profile)
        other = LLMClient.objects.create(name=f"deboard_other_{self.hash_suffix}", user_profile=self.user_profile)
        self.addCleanup(LLMClient.objects.filter(pk=other.pk).delete)
        LLMClientGuardrails.objects.create(llmclient=other, guardrail=guardrail)
        self.prepare()
        self.post(Names.deboard_download)
        results = self.remove()
        self.assertEqual({path for path, status in results.items() if status == "kept"}, {DOSAGE})
        self.assertTrue(self.messages[DOSAGE])
        self.assertTrue(self.status().is_downloaded)
        other.delete()
        self.assertEqual(self.remove(), {DOSAGE: "deleted"})
        server.drop_database(str(self.database.database_name))

    def test_a_file_store_that_is_being_applied_again(self):
        """Its files are in the download, though its status is pending for a moment."""
        self.apply_app()
        save_file(self.file_store, "welcome.txt", b"Welcome.", "text/plain")
        FileStore.objects.filter(pk=self.file_store.pk).update(status=FileStore.StatusChoices.PENDING)
        self.assertEqual(self.prepare().file_stores, [f"FileStore {self.file_store.name}"])
        self.assertIn(f"clinic-front-desk/files/{self.file_store.name}/welcome.txt", self.zip_file().namelist())

    def test_data_that_is_not_in_the_download(self):
        """A FileStore that was made after the download keeps the app from being removed."""
        self.prepare()
        self.post(Names.deboard_download)
        self.apply_app()
        self.assertEqual(self.post(Names.remove).status_code, HTTPStatus.CONFLICT)
        left_out = self.prepare().left_out
        self.assertEqual(left_out, [f"Database {self.database.name}", f"FileStore {self.file_store.name}"])

    def test_a_download_that_fails(self):
        """The page stops waiting.

        It says why only if the person can put it right.
        """
        self.apply_app()
        self.as_owner(self.database, "CREATE TABLE visits (id INT)")
        self.provider.storage.fail = "the bucket is gone"
        failed = self.prepare()
        self.assertEqual((failed.status, failed.problem, failed.has_link), ("failed", "", False))
        self.assertEqual(self.post(Names.deboard_download).status_code, HTTPStatus.CONFLICT)
        self.provider.storage.fail = None
        Database.objects.filter(pk=self.database.pk).update(owner_password=None)
        failed = self.prepare()
        self.assertEqual(failed.status, "failed")
        self.assertIn("Apply the Database's manifest again", failed.problem)

    def test_one_download_at_a_time(self):
        """A second request waits for the first one's file, and a task that comes twice makes it once."""
        self.post(Names.deboard_prepare)
        self.post(Names.deboard_prepare)
        task = self.app_builder_tasks["build_app_deboard_pack"].delay
        task.assert_called_once()
        project_id, pack_id = task.call_args.args
        self.assertFalse(build_app_deboard_pack(project_id, "another"))
        self.assertTrue(build_app_deboard_pack(project_id, pack_id))
        self.assertFalse(build_app_deboard_pack(project_id, pack_id))

    def test_a_link_and_a_state_that_expired(self):
        self.prepare()
        pack = state.pack_of(self.project.pk)
        assert pack is not None
        self.assertGreater(state.redis().ttl(state.pack_key(self.project.pk)), state.LINK_SECONDS)
        pack.link_expires_at = timezone.now() - timedelta(seconds=1)
        state.save_pack(self.project.pk, pack)
        self.assertFalse(self.status().has_link)
        self.assertEqual(self.post(Names.deboard_download).status_code, HTTPStatus.CONFLICT)
        state.redis().set(state.pack_key(self.project.pk), "{}")
        self.assertEqual(self.status().status, "none")

    def test_which_resource_is_the_persons_own(self):
        for kind in ("Budget", "Nonsense", "SqlPlugin"):
            identity = ManifestIdentity(kind=kind, name="deboard_nothing")
            self.assertIsNone(own_resource(self.non_admin_user_profile, identity))

    def test_a_manifest_of_a_deprecated_kind_finds_its_resource(self):
        """An app whose manifest says Plugin still finds its plugin, whose own kind is StaticPlugin."""
        name = f"deboard_plugin_{self.hash_suffix}".lower()
        plugin = PluginMeta.objects.create(name=name, user_profile=self.non_admin_user_profile, plugin_class="static")
        self.addCleanup(PluginMeta.objects.filter(pk=plugin.pk).delete)
        for kind in ("Plugin", "StaticPlugin"):
            identity = ManifestIdentity(kind=kind, name=name)
            self.assertEqual(own_resource(self.non_admin_user_profile, identity), plugin)
        self.assertIsNone(own_resource(self.non_admin_user_profile, ManifestIdentity(kind="SqlPlugin", name=name)))
