"""Test a project's connected folder: the CLI's API, the synchronization, and the tools that work in the folder."""

import threading
from http import HTTPStatus
from pathlib import Path
from typing import Optional
from unittest.mock import patch

from django.test import Client
from django.urls import reverse
from django.utils import timezone

from smarter.apps.backoffice.llmtool.toolkit import ToolWait
from smarter.apps.core.drf.cli_commands import API_KEY_PLACEHOLDER
from smarter.apps.core.drf.models import SmarterAuthToken
from smarter.apps.frontoffice.appbuilder import chats
from smarter.apps.frontoffice.appbuilder.api.cli.urls import AppBuilderCliReverseNames
from smarter.apps.frontoffice.appbuilder.assistant import tools
from smarter.apps.frontoffice.appbuilder.assistant.context import ProjectContext
from smarter.apps.frontoffice.appbuilder.assistant.folder import ConnectedFolder
from smarter.apps.frontoffice.appbuilder.assistant.permissions import PermissionRules
from smarter.apps.frontoffice.appbuilder.assistant.toolkit import AppBuilderToolkit
from smarter.apps.frontoffice.appbuilder.const import (
    ARCHITECTURE_PATH,
    DESIGN_PATH,
    GUIDANCE_PATH,
    PERMISSIONS_PATH,
)
from smarter.apps.frontoffice.appbuilder.folder import channel
from smarter.apps.frontoffice.appbuilder.folder.commands import decide_command
from smarter.apps.frontoffice.appbuilder.folder.contract import (
    CONTRACT_VERSION,
    GitChange,
    GitState,
    Operation,
    OperationResult,
)
from smarter.apps.frontoffice.appbuilder.folder.git import run_git
from smarter.apps.frontoffice.appbuilder.folder.sync import (
    ProjectSide,
    difference_of,
    is_safe_path,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppProject
from smarter.apps.frontoffice.appbuilder.models.app_file import content_digest
from smarter.apps.frontoffice.appbuilder.tasks.projects import save_app_folder_files
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .base_classes import GUARDRAIL, TestAppProjectBase

COMMANDS_PATH = Path(__file__).parent.parent / "data" / "command-permissions.json"
FOLDER_ID = "a" * 32
MANIFEST_PATH = "src/backoffice/guardrails/clinic-secrets.yaml"
RULES = {
    "allow": ["Read(./**)", "Edit(./**)", "Bash(git status*)"],
    "ask": ["Bash(git push*)"],
    "deny": ["Bash(sudo *)"],
}


class TestCommands(TestAppProjectBase):
    """
    Test how the permission rules decide on a command: allow it, ask the user, or deny it.

    The platform and the CLI decide separately, each with its own implementation of the same algorithm. Both test suites
    read the cases in ``data/command-permissions.json``, so a change to one implementation alone fails a test. A rule
    that allows every command still asks the user about a line that chains two commands.
    """

    def test_every_case(self):
        """The cases that the cli's own tests read too."""
        document = json.loads(COMMANDS_PATH.read_text(encoding="utf-8"))
        rules = PermissionRules.model_validate(document["rules"])
        for case in document["cases"]:
            with self.subTest(command=case["command"]):
                self.assertEqual(decide_command(rules, case["command"]), case["decision"])
        everything = PermissionRules(allow=["Bash"])
        self.assertEqual(decide_command(everything, "whoami"), "allow")
        self.assertEqual(decide_command(everything, "whoami; ls"), "ask")


class TestFolder(TestAppProjectBase):
    """
    Test a connected folder: its connection, its synchronization, and the operations of App Builder's tools.

    The user's own files are at stake. The tests prove that a change on one side is copied to the other, that a file
    that changed on both sides is a conflict that leaves both versions as they are, and that a newly connected empty
    folder receives every file. Paths outside the folder and private files such as ``.env`` are ignored, and a command
    that the user's rules deny is rejected before it is sent. Only the project's owner can connect a folder, and a later
    connection replaces an earlier one.

    The class plays the part of the CLI. :meth:`post` sends its requests with a real API key, :meth:`connect` connects a
    folder, and :meth:`sync` reports the folder's files and runs the Celery task that saves them. The connection and its
    operations are in the stack's Redis. :meth:`toolkit` loads App Builder's tools for a connected folder, and
    :meth:`answering` supplies the results that the CLI would return.
    """

    api_key: SmarterAuthToken
    token: str
    client: Client

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.api_key, cls.token = SmarterAuthToken.objects.create(  # type: ignore[misc]
            name=f"test_folder_{cls.hash_suffix}", user=cls.non_admin_user, user_profile=cls.non_admin_user_profile
        )

    @classmethod
    def tearDownClass(cls):
        try:
            cls.api_key.delete()
        finally:
            super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.client = Client()
        self.project = self.new_project()
        self.addCleanup(channel.redis().delete, channel.connection_key(self.project.pk))
        self.connection_id = ""

    def post(self, name: str, body: SmarterDictType, status: int = HTTPStatus.OK, token: Optional[str] = None):
        """Send a request as the cli does, and return its JSON."""
        body = {"projectId": self.project.hashed_id, **body}
        if self.connection_id:
            body["connectionId"] = self.connection_id
        response = self.client.post(
            reverse(f"{AppBuilderCliReverseNames.namespace}:{name}"),
            data=json.dumps(body),
            content_type="application/json",
            headers={"Authorization": f"Token {token or self.token}"},
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def connect(self, folder_id: str = FOLDER_ID, status: int = HTTPStatus.OK, version: int = CONTRACT_VERSION):
        """Connect a folder."""
        self.connection_id = ""
        body = {
            "contractVersion": version,
            "clientVersion": "1.0.0",
            "folderId": folder_id,
            "folderName": "clinic",
            "computer": "desk",
        }
        answer = self.post(AppBuilderCliReverseNames.connect, body, status)
        self.connection_id = answer.get("connectionId", "")
        return answer

    def file(self, path: str, content: str, **fields) -> AppFile:
        """Save a file of the project."""
        return AppFile.objects.create(
            project=self.project, path=path, content=content, written_at=timezone.now(), **fields
        )

    def sync(self, folder: dict[str, str], send: Optional[dict[str, str]] = None, git: Optional[GitState] = None):
        """Tell the platform what the folder has, and run the task that it queues."""
        self.app_builder_tasks["save_app_folder_files"].reset_mock()
        contents = [{"path": path, "content": content} for path, content in (send or {}).items()]
        body = {
            "files": {path: content_digest(content) for path, content in folder.items()},
            "contents": contents,
            "rules": RULES,
            "git": (git or GitState()).to_json(),
        }
        answer = self.post(AppBuilderCliReverseNames.sync, body)
        for call in self.app_builder_tasks["save_app_folder_files"].delay.call_args_list:
            self.assertTrue(save_app_folder_files(*call.args))
        return answer

    def test_connecting(self):
        """The project remembers the folder, and one that connects later takes its place."""
        self.file(DESIGN_PATH, "# Goals", synced_digest="x")
        answer = self.connect()
        self.assertEqual((answer["files"], answer["isNewFolder"]), (1, True))
        self.project.refresh_from_db()
        self.assertEqual((self.project.folder_id, self.project.folder_name), (FOLDER_ID, "clinic"))
        self.assertEqual(AppFile.objects.get(project=self.project).synced_digest, "")
        first = self.connection_id
        self.assertFalse(self.connect()["isNewFolder"])
        self.connection_id = first
        self.assertEqual(self.post(AppBuilderCliReverseNames.next, {}, HTTPStatus.CONFLICT)["code"], "replaced")

    def test_who_may_connect(self):
        """Only the person whose project it is, with a cli that knows this contract."""
        self.assertEqual(self.connect(status=HTTPStatus.UPGRADE_REQUIRED, version=99)["code"], "update_cli")
        answer = self.post(AppBuilderCliReverseNames.connect, {"folderId": "../x"}, HTTPStatus.BAD_REQUEST)
        self.assertEqual(answer["code"], "invalid")
        self.assertIn("folderId", answer["error"])
        self.post(AppBuilderCliReverseNames.next, {}, HTTPStatus.UNAUTHORIZED, token="0" * 64)
        AppProject.objects.filter(pk=self.project.pk).update(user_profile=self.user_profile)
        self.assertEqual(self.connect(status=HTTPStatus.NOT_FOUND)["code"], "not_found")

    def test_a_new_folder_gets_every_file(self):
        """An empty folder isn't one whose files were all deleted."""
        self.connect()
        self.file(DESIGN_PATH, "# Goals", synced_digest="")
        answer = self.sync({})
        self.assertEqual([file["path"] for file in answer["write"]], [DESIGN_PATH])
        self.assertEqual(answer["write"][0]["expectedDigest"], "")
        self.assertIsNone(ConnectedFolder.of_project(self.project.pk))
        answer = self.sync({DESIGN_PATH: "# Goals"})
        self.assertEqual((answer["write"], answer["send"], answer["conflicts"]), ([], [], []))
        self.assertEqual(AppFile.objects.get(project=self.project).synced_digest, content_digest("# Goals"))
        self.assertIsNotNone(ConnectedFolder.of_project(self.project.pk))

    def test_the_persons_changes_reach_the_project(self):
        """A changed, a new and a deleted file, and a manifest's kind and name."""
        self.connect()
        for path in (DESIGN_PATH, "README.md"):
            self.file(path, "old", synced_digest=content_digest("old"))
        manifest = GUARDRAIL.format(name="clinic_secrets", description="x")
        folder = {DESIGN_PATH: "new", MANIFEST_PATH: manifest}
        self.assertEqual(self.sync(folder)["send"], [DESIGN_PATH, MANIFEST_PATH])
        self.assertEqual(self.sync(folder, send=folder)["send"], [])
        rows = {file.path: file for file in AppFile.objects.filter(project=self.project)}
        self.assertEqual(rows[DESIGN_PATH].content, "new")
        self.assertTrue(rows["README.md"].is_deleted)
        self.assertEqual((rows[MANIFEST_PATH].kind, rows[MANIFEST_PATH].name), ("Guardrail", "clinic_secrets"))
        broken = {**folder, MANIFEST_PATH: "kind: ["}
        self.sync(broken, send={MANIFEST_PATH: "kind: ["})
        self.assertEqual(AppFile.objects.get(project=self.project, path=MANIFEST_PATH).name, "clinic_secrets")
        answer = self.sync(broken)
        # the picture that Smarter drew from the manifest is the one file that the folder doesn't have yet.
        self.assertEqual([file["path"] for file in answer["write"]], [ARCHITECTURE_PATH])
        self.assertEqual((answer["delete"], answer["send"], answer["conflicts"]), ([], [], []))

    def test_files_that_do_not_belong_to_the_project(self):
        """Neither a path that leaves the folder nor a private file is kept."""
        paths = (
            "../x",
            "/etc/passwd",
            "a/../../b",
            ".git/config",
            "a\\b",
            ".env",
            "src/.env",
            "a.private.yaml",
            "a//b",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertFalse(is_safe_path(path))
        self.connect()
        self.assertEqual(self.sync({path: "x" for path in paths})["send"], [])

    def test_where_a_file_goes(self):
        """The side that changed wins, and two changes are a conflict."""
        cases = [
            ("a.md", ProjectSide("1", "1"), "2", "to_project"),
            ("a.md", ProjectSide("2", "1"), "1", "to_folder"),
            ("a.md", ProjectSide("2", "1"), "3", "conflict"),
            ("a.md", ProjectSide("2", "1"), "", "conflict"),
            ("a.md", ProjectSide("", "1"), "1", "to_folder"),
            ("a.md", ProjectSide("1", "1"), "", "to_project"),
            ("a.md", ProjectSide("1", ""), "", "to_folder"),
            ("a.md", ProjectSide("1", "", is_as_generated=True), "2", "to_project"),
            ("a.md", ProjectSide("1", ""), "2", "conflict"),
            ("a.md", ProjectSide("1", ""), "1", "none"),
            (PERMISSIONS_PATH, ProjectSide("2", "1"), "1", "to_project"),
            (PERMISSIONS_PATH, ProjectSide("1", ""), "", "to_folder"),
            (ARCHITECTURE_PATH, ProjectSide("1", "1"), "2", "to_folder"),
            (ARCHITECTURE_PATH, ProjectSide("1", "1"), "", "to_folder"),
            (ARCHITECTURE_PATH, ProjectSide("", ""), "2", "to_project"),
        ]
        for path, side, folder_digest, expected in cases:
            with self.subTest(path=path, side=side, folder=folder_digest):
                self.assertEqual(difference_of(path, side, folder_digest), expected)

    def test_a_folder_with_its_own_claude_md(self):
        """The project gets the person's text, and App Builder keeps the template's."""
        self.file(GUIDANCE_PATH, "Read the ADRs.", generated_digest=content_digest("Read the ADRs."))
        self.connect()
        folder = {GUIDANCE_PATH: "Mine."}
        self.sync(folder, send=folder)
        context = ProjectContext.from_project(self.project, 1)
        self.assertEqual(context.files[GUIDANCE_PATH].content, "Mine.")
        self.assertEqual(context.guidance.claude_md, "Read the ADRs.")

    def test_files_that_the_cli_leaves_alone(self):
        """A file that is too long, or that the person's rules deny, is neither deleted nor written."""
        self.connect()
        self.file("README.md", "ours", synced_digest=content_digest("ours"))
        body = {"files": {}, "skipped": ["README.md"]}
        answer = self.post(AppBuilderCliReverseNames.sync, body)
        self.assertEqual((answer["write"], answer["delete"], answer["send"]), ([], [], []))
        self.assertFalse(AppFile.objects.get(project=self.project).is_deleted)

    def test_a_task_of_another_folder_saves_nothing(self):
        self.connect()
        now = timezone.now().isoformat()
        self.assertFalse(save_app_folder_files(self.project.pk, "b" * 32, {"a.md": "x"}, {}, now))
        self.assertFalse(AppFile.objects.filter(project=self.project).exists())

    def test_an_operation_travels(self):
        """A prompt's operation reaches the cli, and the cli's result the prompt."""
        self.connect()
        operation = Operation(id=channel.new_id(), kind="bash", command="git status", timeout_seconds=5)
        results = []
        prompt = threading.Thread(target=lambda: results.append(channel.run_operation(self.project.pk, operation)))
        prompt.start()
        received = self.post(AppBuilderCliReverseNames.next, {})["operation"]
        self.assertEqual((received["id"], received["command"]), (operation.id, "git status"))
        result = {"status": "done", "output": "clean", "exitCode": 0}
        self.post(AppBuilderCliReverseNames.result, {"operationId": operation.id, "result": result})
        prompt.join(timeout=10)
        self.assertEqual((results[0].status, results[0].output), ("done", "clean"))

    def test_when_the_cli_does_not_answer(self):
        """The prompt learns whether the operation never started, or may have."""
        with self.assertRaises(channel.FolderNotConnectedError):
            channel.run_operation(self.project.pk, Operation(id=channel.new_id(), kind="read", path="a"))
        self.connect()
        operation = Operation(id=channel.new_id(), kind="read", path="a", timeout_seconds=1)
        with patch.object(channel, "ANSWER_SECONDS", 0):
            self.assertIn("nothing was done", channel.run_operation(self.project.pk, operation).message)
            taker = threading.Timer(0.2, lambda: channel.next_operation(self.project.pk, self.connection_id, 2))
            taker.start()
            self.assertIn("Check the folder", channel.run_operation(self.project.pk, operation).message)
            taker.join()
        with patch("smarter.apps.frontoffice.appbuilder.api.cli.views.next_operation", return_value=None):
            self.assertIsNone(self.post(AppBuilderCliReverseNames.next, {})["operation"])
        self.post(AppBuilderCliReverseNames.disconnect, {})
        self.assertIsNone(channel.connection_of(self.project.pk))
        self.assertEqual(self.post(AppBuilderCliReverseNames.next, {}, HTTPStatus.CONFLICT)["code"], "expired")
        channel.redis().set(channel.connection_key(self.project.pk), "{}")
        self.assertIsNone(channel.connection_of(self.project.pk))

    def toolkit(self, conflicts: Optional[list[str]] = None) -> AppBuilderToolkit:
        """The toolkit of a prompt whose person's folder is connected."""
        for path, content in (
            (GUIDANCE_PATH, "Read the ADRs."),
            (PERMISSIONS_PATH, json.dumps({"permissions": RULES})),
        ):
            digest = content_digest(content)
            self.file(path, content, generated_digest=digest, synced_digest=digest)
        self.connect()
        connection = channel.connection_of(self.project.pk)
        assert connection is not None
        connection.is_synced = True
        connection.rules = PermissionRules.model_validate(RULES)
        connection.conflicts = conflicts or []
        connection.git = GitState(branch="main", changes=[GitChange(path="a", code="M")])
        channel.save_connection(self.project.pk, connection)
        return AppBuilderToolkit(ProjectContext.from_project(self.project, 1))

    def answering(self, *results: OperationResult):
        """Answer the prompt's operations in place of a cli."""
        path = "smarter.apps.frontoffice.appbuilder.assistant.folder.run_operation"
        return patch(path, side_effect=list(results))

    def test_what_the_llm_knows_and_may_do(self):
        """The folder's tools are offered only while a folder is connected."""
        without = AppBuilderToolkit(ProjectContext.from_project(self.project, 1))
        self.assertNotIn(tools.RUN_COMMAND, json.dumps(without.tools))
        self.assertIn("No folder is connected, and you don't need one to work.", without.context.instructions())
        self.assertIn("no longer", without.call(tools.RUN_COMMAND, {"command": "ls", "purpose": "x"}).message)
        toolkit = self.toolkit([DESIGN_PATH])
        self.assertIn(tools.RUN_COMMAND, json.dumps(toolkit.tools))
        instructions = toolkit.context.instructions()
        for text in (
            "clinic is connected",
            "branch main, 1 files",
            "Nothing was committed",
            f"neither was touched: {DESIGN_PATH}",
        ):
            self.assertIn(text, instructions)

    def test_commands(self):
        """The rules say when the person is asked, and a denied command never reaches their computer."""
        toolkit = self.toolkit()
        waits: dict[str, ToolWait] = {
            "git status": ToolWait.NONE,
            "sudo ls": ToolWait.NONE,
            "git push": ToolWait.USER,
            "ls": ToolWait.USER,
        }
        for command, wait in waits.items():
            with self.subTest(command=command):
                self.assertEqual(toolkit.waits_for(tools.RUN_COMMAND, {"command": command}), wait)
        self.assertEqual(toolkit.waits_for(tools.RUN_COMMAND), ToolWait.USER)
        done = OperationResult(status="done", output="clean", exit_code=0)
        with self.answering(done, done, done) as run:
            result = toolkit.call(tools.RUN_COMMAND, {"command": "git status", "purpose": "x"})
            self.assertEqual((result.status, result.content, result.exit_code), ("ran", "clean", 0))
            toolkit.allow_always(tools.RUN_COMMAND)
            toolkit.call(tools.RUN_COMMAND, {"command": "git push", "purpose": "x"})
            toolkit.call(tools.RUN_COMMAND, {"command": "git push", "purpose": "x"})
            sent = [(call.args[1].is_approved, call.args[1].is_always) for call in run.call_args_list]
            self.assertEqual(sent, [(False, False), (True, True), (True, False)])
            denied = toolkit.call(tools.RUN_COMMAND, {"command": "git status; sudo ls", "purpose": "x"})
            self.assertEqual((denied.status, run.call_count), ("invalid", 3))
        for status, expected in (("denied", "deny"), ("ask", "rules changed"), ("timeout", "slow")):
            with self.answering(OperationResult.model_validate({"status": status, "message": "slow"})):
                message = toolkit.call(tools.RUN_COMMAND, {"command": "ls", "purpose": "x"}).message
                self.assertIn(expected, message)

    def test_writing_goes_to_the_folder_first(self):
        """The file must be as App Builder last read it, or the LLM reads what the person wrote."""
        toolkit = self.toolkit()
        save = self.app_builder_tasks["save_app_file"].delay
        write = {"path": MANIFEST_PATH, "content": GUARDRAIL.format(name="clinic_secrets", description="x")}
        with self.answering(OperationResult(status="done")) as run:
            self.assertEqual(toolkit.call(tools.WRITE_MANIFEST, write).status, "saved")
            self.assertEqual(run.call_args.args[1].expected_digest, "")
        self.assertTrue(save.call_args.args[6])
        with self.answering(OperationResult(status="changed", content="theirs")):
            result = toolkit.call(tools.WRITE_MANIFEST, write)
            self.assertEqual((result.status, result.content), ("invalid", "theirs"))
        self.assertEqual(save.call_count, 1)
        with self.answering(
            OperationResult(status="refused", message="outside"), OperationResult(status="done")
        ) as run:
            self.assertIn("outside", toolkit.call(tools.DELETE_MANIFEST, {"path": MANIFEST_PATH}).message)
            self.assertEqual(toolkit.call(tools.DELETE_MANIFEST, {"path": MANIFEST_PATH}).status, "saved")
            self.assertEqual(run.call_args.args[1].expected_digest, content_digest("theirs"))
        self.assertTrue(self.app_builder_tasks["delete_app_file"].delay.call_args.args[3])

    def test_a_file_that_changed_on_both_sides(self):
        """The LLM reads both versions, and keeps the one that the person chose."""
        self.file(DESIGN_PATH, "ours")
        toolkit = self.toolkit([DESIGN_PATH])
        theirs = OperationResult(status="done", content="theirs")
        with self.answering(theirs):
            content = str(toolkit.call(tools.READ_FILE, {"path": DESIGN_PATH}).content)
            self.assertIn("<folder>\ntheirs", content)
            self.assertIn("<platform>\nours", content)
        with self.answering(theirs, OperationResult(status="done")) as run:
            toolkit.call(tools.KEEP_VERSION, {"path": DESIGN_PATH, "keep": "platform"})
            operation = run.call_args.args[1]
            self.assertEqual((operation.content, operation.expected_digest), ("ours", content_digest("theirs")))
        again = toolkit.call(tools.KEEP_VERSION, {"path": DESIGN_PATH, "keep": "folder"})
        self.assertIn("doesn't differ", again.message)
        assert toolkit.context.folder is not None
        toolkit.context.folder.connection.conflicts.append(DESIGN_PATH)
        with self.answering(theirs):
            self.assertEqual(toolkit.call(tools.KEEP_VERSION, {"path": DESIGN_PATH, "keep": "folder"}).status, "saved")
        self.assertEqual(toolkit.context.design, "theirs")
        toolkit.context.folder.connection.conflicts.append(DESIGN_PATH)
        with self.answering(OperationResult(status="done")):
            toolkit.call(tools.KEEP_VERSION, {"path": DESIGN_PATH, "keep": "folder"})
        self.assertNotIn(DESIGN_PATH, toolkit.context.files)

    def test_git(self):
        """The page's commands, and why each can't run."""
        self.toolkit()
        folder = ConnectedFolder.of_project(self.project.pk)
        assert folder is not None
        done = OperationResult(status="done", output="ok", exit_code=0)
        with self.answering(done, done) as run:
            self.assertTrue(run_git(folder, "commit", "it's; $(rm x)").succeeded)
            self.assertEqual(run.call_args.args[1].command, "git commit --message 'it'\"'\"'s; $(rm x)'")
        self.assertIn("GitHub", run_git(folder, "push", "").message)
        folder.connection.git = GitState(remote="https://github.com/a/b")
        self.assertIn("Commit your changes", run_git(folder, "push", "").message)
        self.assertIn("Nothing changed", run_git(folder, "commit", "x").message)
        folder.connection.git.has_commits = True
        for result, expected in (
            (OperationResult(status="denied"), "rules"),
            (OperationResult(status="timeout"), "too long"),
            (OperationResult(status="failed"), "couldn't"),
            (OperationResult(status="done", exit_code=1, output="rejected"), "reported"),
        ):
            with self.subTest(status=result.status), self.answering(result):
                self.assertIn(expected, run_git(folder, "push", "").message)
        with self.answering(done):
            self.assertTrue(run_git(folder, "pull", "").succeeded)

    def test_the_pages_api(self):
        """The page shows the folder, and runs git only while it is connected."""
        self.client.force_login(self.non_admin_user)
        self.addCleanup(self.client.logout)
        # the test's own LLMClient answers for App Builder's, which a new database doesn't have.
        llmclient_patcher = patch.object(chats, "app_builder_llmclient", return_value=self.llmclient)
        llmclient_patcher.start()
        self.addCleanup(llmclient_patcher.stop)
        base = f"/api/web/appbuilder/projects/{self.project.hashed_id}"

        def post(path: str, body: SmarterDictType):
            return self.client.post(f"{base}/{path}", data=json.dumps(body), content_type="application/json")

        folder = post("", {}).json()["folder"]
        self.assertFalse(folder["isConnected"])
        self.assertIn(f"--project {self.project.hashed_id}", folder["connectCommand"])
        self.assertIn(self.account.account_number, folder["configureCommand"])
        self.assertTrue(folder["configureCommand"].endswith(f"--api_key {API_KEY_PLACEHOLDER}"))
        self.assertTrue(folder["checkCommand"].startswith("smarter whoami"))
        self.assertEqual(post("git/", {"command": "push"}).status_code, HTTPStatus.CONFLICT)
        self.assertEqual(post("git/", {"command": "commit"}).status_code, HTTPStatus.BAD_REQUEST)
        self.toolkit()
        folder = post("", {}).json()["folder"]
        self.assertEqual((folder["isConnected"], folder["name"], folder["branch"]), (True, "clinic", "main"))
        done = OperationResult(status="done", output="ok", exit_code=0)
        with self.answering(done, done):
            self.assertTrue(post("git/", {"command": "commit", "message": "First"}).json()["succeeded"])
