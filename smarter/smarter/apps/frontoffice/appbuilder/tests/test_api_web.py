"""Test the API of App Builder's page, its contract, the page itself, and the links to it."""

from http import HTTPStatus
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.test import Client, RequestFactory
from django.urls import resolve, reverse
from django.utils import timezone

from smarter.apps.backoffice.console.context_processors import sidebar_context
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.backoffice.provider.models import Provider
from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.appbuilder import chats
from smarter.apps.frontoffice.appbuilder.api.web import contract, views
from smarter.apps.frontoffice.appbuilder.api.web.urls import (
    AppBuilderApiWebReverseNames as Names,
)
from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH
from smarter.apps.frontoffice.appbuilder.models import (
    AppFile,
    AppProject,
    AppRecord,
    AppSecret,
)
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.projects import project_of
from smarter.apps.frontoffice.appbuilder.urls import AppBuilderReverseNames
from smarter.apps.frontoffice.appbuilder.views.pages import (
    AppBuilderProjectView,
    AppBuilderView,
)
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .base_classes import GUARDRAIL, TestAppProjectBase


class TestAppBuilderApi(TestAppProjectBase):
    """
    Test the API of App Builder's page with the browser session of an ordinary user.

    :meth:`post` sends a request as the page does, and the tests parse the responses with the models of the contract.
    They prove these rules:

    - The page can create, open, rename and delete a project, delete its conversation, read its files and apply its
      manifests.
    - The status of an app in the list follows from the states of its manifests.
    - Applying never replaces a resource that the app didn't create, and then applies none of the other manifests
      either.
    - A project of another user is answered with ``404``, also to a superuser, and a visitor without a session gets
      ``401``.
    - The value of a Secret is saved encrypted, and is in no response or log.
    - Only a user who may change App Builder's LLMClient gets the link to its manifest.

    The class also checks that the committed JSON Schema matches the contract. If that test fails, run ``make
    app-builder-contract``. The test's own LLMClient stands in for App Builder's.
    """

    client: Client

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.client.force_login(self.non_admin_user)

    def post(self, name: str, project_id: str = "", body: object = None):
        """POST to one of the api's urls."""
        kwargs = {"hashed_id": project_id} if project_id else None
        url = reverse(f"{Names.namespace}:{name}", kwargs=kwargs)
        return self.client.post(url, data=json.dumps(body or {}), content_type="application/json")

    def test_create_open_rename_and_delete(self):
        """The whole life of a project, as the console's page drives it."""
        response = self.post(Names.create)
        self.assertEqual(response.status_code, HTTPStatus.CREATED)
        item = contract.AppProjectItem.model_validate(response.json())
        self.assertEqual(item.name, "Untitled app")
        page = contract.AppProjectPage.model_validate(self.post(Names.project_list).json())
        self.assertEqual(page.objects[0].id, item.id)

        project = project_of(self.non_admin_user, item.id)
        assert project is not None
        AppFile.objects.create(project=project, path=DESIGN_PATH, content="# Plan", written_at=timezone.now())
        AppRecord.objects.create(project=project, key="1", kind="decision", text="English.", reason="Most of them.")
        AppRecord.objects.create(project=project, key="2", kind="decision", text="Old.", status="withdrawn")
        with patch.object(chats, "app_builder_llmclient", return_value=self.llmclient):
            opened = contract.AppProjectDetail.model_validate(self.post(Names.detail, item.id).json())
            again = contract.AppProjectDetail.model_validate(self.post(Names.detail, item.id).json())
        self.assertEqual(opened.chat, again.chat)
        self.assertEqual(opened.chat.api_url, f"/api/v1/llm-clients/{self.llmclient.hashed_id}/")
        self.assertEqual((opened.design_path, opened.design), (DESIGN_PATH, "# Plan"))
        self.assertEqual([record.text for record in opened.records], ["English."])
        self.assertTrue(opened.explains_git)

        renamed = self.post(Names.rename, item.id, {"name": " Vet line "})
        self.assertEqual(renamed.json()["name"], "Vet line")
        deleted = contract.AppProjectDeleted.model_validate(self.post(Names.delete, item.id).json())
        self.assertEqual(deleted.id, item.id)
        self.assertFalse(AppProject.objects.filter(pk=project.pk).exists())

    def test_who_may_change_the_model(self):
        """The page says which LLM answers, and gives the manifest's page only to a person who may change it."""
        llmclient = LLMClient.objects.create(
            user_profile=self.user_profile,
            name=f"app_builder_{self.hash_suffix}",
            provider="openai",
            default_model="gpt-test",
        )
        self.addCleanup(llmclient.delete)
        provider = Provider.objects.filter(name="openai").select_related("user_profile__user").first()
        assert provider is not None
        lookup = patch.object(contract, "get_cached_active_provider_for_user", side_effect=[provider, provider, None])
        with lookup as mocked:
            theirs = contract.AppLlm.from_llmclient(llmclient, self.non_admin_user)
            admins = contract.AppLlm.from_llmclient(llmclient, self.admin_user)
            unknown = contract.AppLlm.from_llmclient(llmclient, self.non_admin_user)
        mocked.assert_any_call("openai", self.non_admin_user.username)
        self.assertEqual((theirs.provider, theirs.model), ("openai", "gpt-test"))
        self.assertEqual(theirs.provider_owner, provider.user_profile.user.username)
        self.assertEqual(theirs.manifest_url, "")
        self.assertEqual(theirs.contact_email, smarter_settings.platform_branding_support_email)
        self.assertEqual(theirs.contact_name, smarter_settings.platform_branding_primary_contact)
        self.assertEqual(admins.manifest_url, llmclient.manifest_url)
        self.assertEqual(unknown.provider_owner, "")

    def test_the_manifests_and_the_secrets(self):
        """The person enters a Secret's value: it is saved encrypted, and never sent back or logged."""
        project = self.new_project()
        now = timezone.now()
        digest = content_digest("# template")
        AppFile.objects.create(
            project=project, path=DESIGN_PATH, content="# template", generated_digest=digest, written_at=now
        )
        for path, name, deleted in (("src/b.yaml", "b", False), ("src/a.yaml", "a", True)):
            AppFile.objects.create(
                project=project, path=path, kind="Guardrail", name=name, content="x", written_at=now, is_deleted=deleted
            )
        name = f"clinic_password_{self.hash_suffix}"
        AppSecret.objects.create(project=project, name=name, description="The clinic's database.")
        self.addCleanup(Secret.objects.filter(name=name).delete)
        value = "hunter2-correct-horse"

        def opened() -> contract.AppProjectDetail:
            with patch.object(chats, "app_builder_llmclient", return_value=self.llmclient):
                return contract.AppProjectDetail.model_validate(self.post(Names.detail, project.hashed_id).json())

        detail = opened()
        self.assertEqual(detail.design, "")
        self.assertEqual([(item.name, item.state) for item in detail.manifests], [("b", "new")])
        self.assertFalse(detail.secrets[0].is_saved)
        bodies: list[tuple[SmarterDictType, HTTPStatus]] = [
            ({"name": name}, HTTPStatus.BAD_REQUEST),
            ({"name": name, "secret": "  "}, HTTPStatus.BAD_REQUEST),
            ({"name": "not_requested", "secret": value}, HTTPStatus.NOT_FOUND),
            ({"name": name, "secret": f" {value}\n"}, HTTPStatus.OK),
        ]
        with self.assertLogs(level="DEBUG") as logs:
            for body, status in bodies:
                response = self.post(Names.save_secret, project.hashed_id, body)
                self.assertEqual(response.status_code, status)
                self.assertNotIn(value, response.content.decode())
        self.assertNotIn(value, "\n".join(logs.output))
        self.assertTrue(opened().secrets[0].is_saved)
        secret = Secret.objects.get(name=name, user_profile=self.non_admin_user_profile)
        self.assertEqual(secret.get_secret(), value)
        self.assertNotIn(value, str(secret.encrypted_value))

    def test_the_list_says_how_far_each_app_is(self):
        """An app's status follows its manifests: see AppProjectRow."""
        kept = {"kind": "Guardrail", "name": "kept", "content": "a"}
        applied = {**kept, "applied_digest": content_digest("a")}
        cases: list[tuple[str, list[dict[str, str]], int, int]] = [
            ("designing", [], 0, 0),
            ("new", [kept], 1, 0),
            ("modified", [applied, kept], 2, 1),
            ("applied", [applied, applied], 2, 2),
        ]
        expected = {}
        for status, files, manifests, applied_manifests in cases:
            project = self.new_project(status)
            for number, file in enumerate(files):
                AppFile.objects.create(project=project, path=f"src/{number}.yaml", written_at=timezone.now(), **file)
            expected[project.hashed_id] = (status, manifests, applied_manifests)
        page = contract.AppProjectPage.model_validate(self.post(Names.project_list).json())
        found = {row.id: (row.status, row.manifests, row.applied_manifests) for row in page.objects}
        self.assertEqual(found, expected)

    def test_apply(self):
        """The user's own click applies the manifests that they agreed to, as the assistant's tool does."""
        project = self.new_project()
        names = {"src/a.yaml": f"clinic_a_{self.hash_suffix}", "src/b.yaml": f"clinic_b_{self.hash_suffix}"}
        self.addCleanup(Guardrail.objects.filter(name__in=names.values()).delete)
        for path, name in names.items():
            content = GUARDRAIL.format(name=name, description="Blocks secrets.")
            AppFile.objects.create(
                project=project, path=path, kind="Guardrail", name=name, content=content, written_at=timezone.now()
            )

        def applied(*paths: str) -> list[tuple[str, str]]:
            response = self.post(Names.apply, project.hashed_id, {"manifests": list(paths)})
            self.assertEqual(response.status_code, HTTPStatus.OK, response.content[:500])
            items = contract.AppApplyResult.model_validate(response.json()).results
            return [(item.status, item.message) for item in items]

        self.assertEqual(applied("src/a.yaml", "src/a.yaml", "src/gone.yaml"), [("applied", "")])
        guardrail = Guardrail.objects.get(name=names["src/a.yaml"])
        self.assertEqual(guardrail.user_profile, self.non_admin_user_profile)
        self.app_builder_tasks["save_app_apply"].delay.assert_called_once()
        self.assertEqual(applied("src/gone.yaml"), [])
        # the user's own resource, and then somebody else's, which this app didn't make: nothing is applied.
        self.app_builder_tasks["save_app_apply"].delay.reset_mock()
        own, skipped = applied("src/a.yaml", "src/b.yaml")
        self.assertEqual((own[0], skipped), ("failed", ("skipped", "")))
        self.assertIn("You already have", own[1])
        Guardrail.objects.filter(pk=guardrail.pk).update(user_profile=self.user_profile)
        self.assertIn("Somebody else has", applied("src/a.yaml")[0][1])
        self.app_builder_tasks["save_app_apply"].delay.assert_not_called()
        self.assertFalse(Guardrail.objects.filter(name=names["src/b.yaml"]).exists())
        self.assertEqual(self.post(Names.apply, project.hashed_id).status_code, HTTPStatus.BAD_REQUEST)

    def test_forgetting_the_conversation(self):
        """The conversation is gone, the app is kept, and opening it again starts a new conversation."""
        project = self.new_project()
        assert project.prompt is not None
        old_key = project.prompt.session_key
        AppFile.objects.create(project=project, path=DESIGN_PATH, content="# Plan", written_at=timezone.now())
        response = self.post(Names.forget, project.hashed_id)
        self.assertEqual(response.json()["id"], project.hashed_id)
        with patch.object(chats, "app_builder_llmclient", return_value=self.llmclient):
            opened = contract.AppProjectDetail.model_validate(self.post(Names.detail, project.hashed_id).json())
        self.assertNotEqual(opened.chat.session_key, old_key)
        self.assertEqual(opened.design, "# Plan")

    def test_the_file_tree(self):
        """The page lists every file by path, and reads one at a time."""
        project = self.new_project()
        applied = content_digest("kind: Guardrail")
        files: list[SmarterDictType] = [
            {"path": "src/a.yaml", "content": "kind: Guardrail", "kind": "Guardrail", "applied_digest": applied},
            {"path": "src/b.yaml", "kind": "Guardrail", "applied_digest": applied, "is_deleted": True},
            {"path": "README.md", "content": "# Clinic"},
            {"path": "old.md", "is_deleted": True},
        ]
        for file in files:
            AppFile.objects.create(project=project, written_at=timezone.now(), **file)
        items = [(item.path, item.state) for item in contract.file_items(project)]
        self.assertEqual(items, [("README.md", None), ("src/a.yaml", "applied"), ("src/b.yaml", "deleted")])
        response = self.post(Names.file, project.hashed_id, {"path": "README.md"})
        self.assertEqual(response.json(), {"path": "README.md", "content": "# Clinic"})
        for path, status in (("old.md", HTTPStatus.NOT_FOUND), ("", HTTPStatus.BAD_REQUEST)):
            with self.subTest(path=path):
                self.assertEqual(self.post(Names.file, project.hashed_id, {"path": path}).status_code, status)

    def test_somebody_elses_project_doesnt_exist(self):
        """A superuser of the same account gets the 404 that a project that doesn't exist gets."""
        project = self.new_project()
        self.client.force_login(self.admin_user)
        for name in (
            Names.detail,
            Names.file,
            Names.architecture,
            Names.rename,
            Names.save_secret,
            Names.apply,
            Names.deboard,
            Names.deboard_prepare,
            Names.deboard_download,
            Names.remove,
            Names.forget,
            Names.delete,
        ):
            for project_id in (project.hashed_id, "missing"):
                with self.subTest(view=name, project=project_id):
                    response = self.post(name, project_id, {"name": "Mine"})
                    self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        ids = [item["id"] for item in self.post(Names.project_list).json()["objects"]]
        self.assertNotIn(project.hashed_id, ids)
        self.assertTrue(AppProject.objects.filter(pk=project.pk, name=project.name).exists())

    def test_invalid_names(self):
        project = self.new_project()
        bodies: list[SmarterDictType] = [{"name": "x" * 101}, {"title": "x"}]
        for body in bodies:
            with self.subTest(body=list(body)):
                self.assertEqual(self.post(Names.create, body=body).status_code, HTTPStatus.BAD_REQUEST)
        self.assertEqual(self.post(Names.rename, project.hashed_id).status_code, HTTPStatus.BAD_REQUEST)

    def test_a_platform_without_app_builders_llmclient(self):
        project = self.new_project()
        with patch.object(chats, "app_builder_llmclient", return_value=None):
            response = self.post(Names.detail, project.hashed_id)
        self.assertEqual(response.status_code, HTTPStatus.SERVICE_UNAVAILABLE)

    def test_a_visitor_gets_nothing(self):
        request = RequestFactory().post("/")
        request.user = AnonymousUser()
        response = views.AppProjectListApiView().post(request)
        self.assertEqual(response.status_code, HTTPStatus.UNAUTHORIZED)
        self.assertEqual(self.client.get(reverse(f"{Names.namespace}:{Names.project_list}")).status_code, 405)

    def test_the_base_view_answers_nothing(self):
        view = views.AppBuilderApiView()
        request = RequestFactory().post("/")
        with self.assertRaises(NotImplementedError):
            view.answer(request, self.non_admin_user)
        with self.assertRaises(NotImplementedError):
            view.answer_project(request, AppProject())

    def test_the_pages_and_the_sidebar(self):
        """The console serves both pages, and the sidebar links to the first while App Builder is enabled."""
        home = reverse(f"{AppBuilderReverseNames.namespace}:{AppBuilderReverseNames.projects}")
        self.assertEqual(home, "/app-builder/")
        for path, view in ((home, AppBuilderView), ("/app-builder/rMTAwx/", AppBuilderProjectView)):
            self.assertTrue(issubclass(view, ConsoleAppView))
            self.assertIs(getattr(resolve(path).func, "view_class"), view)  # noqa: B009
        session = self.client.get("/api/web/session/").json()
        self.assertEqual(session["sidebar"]["appBuilder"], home)
        self.assertEqual(sidebar_context()["sidebar"]["app_builder"], home)

    def test_the_committed_schema_is_current(self):
        """Run make app-builder-contract if this fails."""
        self.assertEqual(contract.SCHEMA_PATH.read_text(encoding="utf-8"), contract.contract_schema_json())

    def test_record_kinds(self):
        self.assertEqual(list(contract.AppRecordKind.__args__), AppRecord.Kind.values)  # type: ignore[attr-defined]
