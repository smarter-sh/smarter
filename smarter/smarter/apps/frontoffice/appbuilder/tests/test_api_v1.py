"""Test App Builder's public API with an API key, and its responses against the OpenAPI document."""

from http import HTTPStatus
from typing import Any
from unittest.mock import patch

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.api.v1.contract.tests.mixins import OpenApiResponseMixin
from smarter.apps.backoffice.guardrail.models import Guardrail
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.appbuilder import chats
from smarter.apps.frontoffice.appbuilder.api.v1 import views
from smarter.apps.frontoffice.appbuilder.api.v1.urls import (
    AppBuilderApiV1ReverseNames as Names,
)
from smarter.apps.frontoffice.appbuilder.api.v1.urls import urlpatterns
from smarter.apps.frontoffice.appbuilder.const import DESIGN_PATH
from smarter.apps.frontoffice.appbuilder.folder import channel
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject, AppSecret
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.lib import json
from smarter.lib.django.http import event_stream

from .base_classes import GUARDRAIL, TestAppBuilderTeamBase, TestAppProjectBase

MANIFEST_PATH = "src/backoffice/guardrails/clinic.yaml"


class ApiKeyMixin(OpenApiResponseMixin, TestAppProjectBase):
    """
    Send requests with API keys, and check each response against the OpenAPI document.

    ``setUpClass`` creates two keys: one of the ordinary user, who owns the projects, and one of the account's
    superuser. :meth:`request` sends a request with the first key, unless a test passes another one. :meth:`answer` also
    checks the status, and validates the JSON against the schema that the document has for the endpoint, so a response
    that the document doesn't describe fails the test.

    The test's own LLMClient stands in for App Builder's.
    """

    token: str
    admin_token: str

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.token = cls.new_key("own", cls.non_admin_user, cls.non_admin_user_profile)
        cls.admin_token = cls.new_key("admin", cls.admin_user, cls.user_profile)

    @classmethod
    def tearDownClass(cls):
        try:
            SmarterAuthToken.objects.filter(name__startswith=f"test_v1_{cls.hash_suffix}").delete()
        finally:
            super().tearDownClass()

    @classmethod
    def new_key(cls, name: str, user: Any, user_profile: Any, **fields: Any) -> str:
        """Create an API key, and return its text."""
        _, token = SmarterAuthToken.objects.create(  # type: ignore[misc]
            name=f"test_v1_{cls.hash_suffix}_{name}", user=user, user_profile=user_profile, **fields
        )
        return token

    def setUp(self):
        super().setUp()
        patcher = patch.object(chats, "app_builder_llmclient", return_value=self.llmclient)
        patcher.start()
        self.addCleanup(patcher.stop)

    def request(self, method: str, name: str, project_id: str = "", token: str = "", **kwargs: Any) -> Any:
        """Send a request to one of the API's urls."""
        arguments = {"hashed_id": project_id} if project_id else None
        url = reverse(f"{Names.namespace}:{name}", kwargs=arguments)
        headers = {"Authorization": f"Token {token or self.token}", **kwargs.pop("headers", {})}
        return getattr(Client(), method)(url, headers=headers, **kwargs)

    def answer(
        self,
        method: str,
        name: str,
        route: str,
        status: HTTPStatus = HTTPStatus.OK,
        project_id: str = "",
        **kwargs: Any,
    ) -> Any:
        """Send a request, check the response's status and its schema, and return its JSON."""
        if "body" in kwargs:
            kwargs["data"] = json.dumps(kwargs.pop("body"))
            kwargs["content_type"] = "application/json"
        response = self.request(method, name, project_id, **kwargs)
        self.assertEqual(response.status_code, status, response.content[:500])
        answer = response.json()
        self.assertValidResponse(f"/app-builder/{route}", method, answer, status)
        return answer


class TestAppBuilderV1Api(ApiKeyMixin):
    """
    Test the public API as the owner of a project, and as other users.

    The tests follow a program that creates, opens and renames a project, reads its files, saves a Secret and applies a
    manifest. They prove these rules:

    - Every response conforms to the OpenAPI document, including the errors.
    - A project of another user is answered like one that doesn't exist, also to a superuser. A browser session, or a
      key that is restricted to one resource, opens nothing.
    - The value of a Secret is in no response, error or log.
    - The API answers ``503`` if App Builder has no LLMClient, or if the server has too many open event streams.

    :meth:`test_apply` applies a real Guardrail, and :meth:`test_a_connected_folder` saves a connection in the stack's
    Redis.
    """

    def test_create_open_and_rename(self):
        """A program creates a project, finds the chat of its conversation, and renames it."""
        created = self.answer("post", Names.projects, "", HTTPStatus.CREATED, body={"name": " Clinic "})
        project_id = AppProject.id_from_hashed_id(created["id"])
        assert project_id is not None
        project = AppProject.objects.get(pk=project_id)
        self.addCleanup(AppProject.objects.filter(pk=project.pk).delete)
        self.assertEqual((project.name, project.user_profile), ("Clinic", self.non_admin_user_profile))
        self.assertEqual((created["status"], created["consolePath"]), ("designing", f"/app-builder/{created['id']}/"))
        self.assertIsNone(project.prompt)

        opened = self.answer("get", Names.project, "{id}/", project_id=created["id"])
        again = self.answer("get", Names.project, "{id}/", project_id=created["id"])
        self.assertEqual(opened["chat"], again["chat"])
        self.assertEqual(opened["chat"]["apiPath"], f"/api/v1/llm-clients/{self.llmclient.hashed_id}/")
        project.refresh_from_db()
        assert project.prompt is not None
        self.addCleanup(project.prompt.delete)
        self.assertEqual(opened["chat"]["sessionKey"], project.prompt.session_key)
        self.assertEqual((opened["folder"]["isConnected"], opened["team"]), (False, None))

        name = {"name": "Vet line"}
        renamed = self.answer("post", Names.rename, "{id}/rename/", project_id=created["id"], body=name)
        self.assertEqual(renamed["name"], "Vet line")
        invalid: tuple[Any, ...] = ({"name": " "}, {"name": "x" * 101}, {"title": "x"}, [])
        for body in invalid:
            with self.subTest(body=body):
                bad = HTTPStatus.BAD_REQUEST
                self.answer("post", Names.rename, "{id}/rename/", bad, project_id=created["id"], body=body)
        listed = self.answer("get", Names.projects, "")
        self.assertEqual([item["name"] for item in listed if item["id"] == created["id"]], ["Vet line"])

    def test_the_files_and_the_manifests(self):
        project = self.new_project()
        now = timezone.now()
        applied = {"kind": "Guardrail", "written_at": now, "applied_digest": content_digest("a")}
        AppFile.objects.create(project=project, path=DESIGN_PATH, content="# Plan", written_at=now)
        AppFile.objects.create(project=project, path="src/a.yaml", content="b", name="a", apply_error="No.", **applied)
        AppFile.objects.create(project=project, path="src/b.yaml", name="b", is_deleted=True, **applied)
        AppFile.objects.create(
            project=project, path="src/c.yaml", name="c", kind="Guardrail", is_deleted=True, written_at=now
        )
        opened = self.answer("get", Names.project, "{id}/", project_id=project.hashed_id)
        manifests = [(item["path"], item["state"], item["error"]) for item in opened["manifests"]]
        self.assertEqual(manifests, [("src/a.yaml", "modified", "No."), ("src/b.yaml", "deleted", "")])
        self.assertEqual([item["path"] for item in opened["files"]], [DESIGN_PATH, "src/a.yaml", "src/b.yaml"])
        self.assertEqual(opened["designPath"], DESIGN_PATH)

        def read(path: str, status: HTTPStatus) -> Any:
            query = {"path": path}
            return self.answer("get", Names.file, "{id}/file/", status, project_id=project.hashed_id, data=query)

        self.assertEqual(read(DESIGN_PATH, HTTPStatus.OK), {"path": DESIGN_PATH, "content": "# Plan"})
        for path in ("src/b.yaml", "../x", ""):
            read(path, HTTPStatus.NOT_FOUND)

    def test_a_connected_folder(self):
        project = self.new_project()
        self.addCleanup(channel.redis().delete, channel.connection_key(project.pk))
        connection = channel.FolderConnection(
            connection_id="a" * 32, folder_id="b" * 32, folder_name="clinic", computer="desk", client_version="1.0.0"
        )
        connection.conflicts = ["README.md"]
        channel.save_connection(project.pk, connection)
        AppProject.objects.filter(pk=project.pk).update(folder_name="clinic")
        folder = self.answer("get", Names.project, "{id}/", project_id=project.hashed_id)["folder"]
        expected = {"isConnected": True, "name": "clinic", "computer": "desk", "conflicts": ["README.md"]}
        self.assertEqual(folder, expected)

    def test_a_secret(self):
        """The value is saved encrypted, and is in no response, error or log."""
        project = self.new_project()
        name = f"clinic_key_{self.hash_suffix}"
        AppSecret.objects.create(project=project, name=name, description="The clinic's key.")
        self.addCleanup(Secret.objects.filter(name=name).delete)
        value = "hunter2-correct-horse"
        cases: list[tuple[Any, HTTPStatus]] = [
            ({"name": name, "secret": value, "extra": value}, HTTPStatus.BAD_REQUEST),
            ({"name": name, "secret": " "}, HTTPStatus.BAD_REQUEST),
            ({"name": "not_requested", "secret": value}, HTTPStatus.NOT_FOUND),
            ({"name": name, "secret": value}, HTTPStatus.OK),
        ]
        with self.assertLogs(level="DEBUG") as logs:
            for body, status in cases:
                with self.subTest(status=status):
                    route = "{id}/secrets/"
                    answer = self.answer("post", Names.secrets, route, status, project_id=project.hashed_id, body=body)
                    self.assertNotIn(value, json.dumps(answer))
        self.assertNotIn(value, "\n".join(logs.output))
        self.assertEqual(Secret.objects.get(name=name, user_profile=self.non_admin_user_profile).get_secret(), value)
        opened = self.answer("get", Names.project, "{id}/", project_id=project.hashed_id)
        self.assertEqual([(item["name"], item["isSaved"]) for item in opened["secrets"]], [(name, True)])

    def test_apply(self):
        project = self.new_project()
        name = f"clinic_v1_{self.hash_suffix}"
        self.addCleanup(Guardrail.objects.filter(name=name).delete)
        content = GUARDRAIL.format(name=name, description="Blocks secrets.")
        now = timezone.now()
        AppFile.objects.create(
            project=project, path=MANIFEST_PATH, kind="Guardrail", name=name, content=content, written_at=now
        )
        body = {"manifests": [MANIFEST_PATH]}
        answer = self.answer("post", Names.apply, "{id}/apply/", project_id=project.hashed_id, body=body)
        self.assertEqual([(item["name"], item["status"]) for item in answer["results"]], [(name, "applied")])
        self.assertEqual(Guardrail.objects.get(name=name).user_profile, self.non_admin_user_profile)
        empty: dict[str, list[str]] = {"manifests": []}
        bad = HTTPStatus.BAD_REQUEST
        self.answer("post", Names.apply, "{id}/apply/", bad, project_id=project.hashed_id, body=empty)

    def test_only_the_owner(self):
        """Nobody else learns that a project exists, and a session of the web console opens nothing here."""
        project = self.new_project()
        self.assertTrue(self.admin_user.is_superuser)
        for pattern in urlpatterns[1:]:
            # as_view() stores the view's class on the function that it returns.
            view_class = getattr(pattern.callback, "view_class")
            method = "post" if "POST" in view_class().allowed_methods else "get"
            for token, project_id in ((self.admin_token, project.hashed_id), (self.token, "missing")):
                with self.subTest(view=pattern.name, project=project_id):
                    response = self.request(method, str(pattern.name), project_id, token=token)
                    self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)
        listed = self.answer("get", Names.projects, "", token=self.admin_token)
        self.assertNotIn(project.hashed_id, [item["id"] for item in listed])
        self.assertEqual(self.request("get", Names.projects, token="0" * 64).status_code, HTTPStatus.UNAUTHORIZED)
        client = Client()
        client.force_login(self.non_admin_user)
        self.assertEqual(client.get("/api/v1/app-builder/").status_code, HTTPStatus.UNAUTHORIZED)

    def test_a_key_for_one_resource(self):
        """A key that is restricted to one resource doesn't open App Builder."""
        token = self.new_key(
            "scoped", self.non_admin_user, self.non_admin_user_profile, resource_scope=self.llmclient.record_locator
        )
        self.assertEqual(self.request("get", Names.projects, token=token).status_code, HTTPStatus.UNAUTHORIZED)

    def test_a_platform_without_app_builders_llmclient(self):
        project = self.new_project()
        with patch.object(chats, "app_builder_llmclient", return_value=None):
            self.answer("get", Names.project, "{id}/", HTTPStatus.SERVICE_UNAVAILABLE, project_id=project.hashed_id)

    def test_the_events(self):
        project = self.new_project()
        accept = {"Accept": "text/event-stream"}
        with patch.object(event_stream, "watch_for_shutdown"):
            response = self.request("get", Names.events, project.hashed_id, headers=accept)
            self.assertEqual((response.status_code, response["Content-Type"]), (HTTPStatus.OK, "text/event-stream"))
            response = self.request("get", Names.events, "missing", headers=accept)
            self.assertEqual((response.status_code, response.json()["detail"]), (404, "App Builder project not found"))
        full = event_stream.HttpResponse(status=HTTPStatus.SERVICE_UNAVAILABLE)
        with patch.object(views.project_events, "response", return_value=full):
            self.answer(
                "get", Names.events, "{id}/events/", HTTPStatus.SERVICE_UNAVAILABLE, project_id=project.hashed_id
            )


class TestAppBuilderV1Team(ApiKeyMixin, TestAppBuilderTeamBase):
    """
    Test the team's run through the public API.

    A client sees the run in the project's detail, and cancels it. A second request to cancel is a conflict, because the
    team no longer has an active run. The run exists only in the database: no worker executes it.
    """

    def test_cancel(self):
        run = self.started()
        opened = self.answer("get", Names.project, "{id}/", project_id=self.project.hashed_id)
        self.assertEqual((opened["team"]["id"], opened["team"]["status"]), (run.pk, "running"))
        cancelled = self.answer("post", Names.team_cancel, "{id}/team/cancel/", project_id=self.project.hashed_id)
        self.assertEqual((cancelled["id"], cancelled["status"]), (run.pk, "cancelled"))
        conflict = HTTPStatus.CONFLICT
        self.answer("post", Names.team_cancel, "{id}/team/cancel/", conflict, project_id=self.project.hashed_id)
