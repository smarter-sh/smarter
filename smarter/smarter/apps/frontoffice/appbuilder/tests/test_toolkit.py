"""Test App Builder's tools, what its LLM reads about a project, and which LLMClients receive the tools."""

import datetime
from typing import Optional, Union
from unittest.mock import MagicMock, patch

from django.utils import timezone

from smarter.apps.backoffice.llmtool.toolkit import NeedsToolRounds, ToolWait
from smarter.apps.backoffice.mcpserver.services.acting_user import acting_user
from smarter.apps.backoffice.prompt.models import PromptMessage
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    SmarterThreadMessage,
)
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.frontoffice.appbuilder.assistant import (
    apps,
    history,
    toolkit,
    toolkit_loader,
)
from smarter.apps.frontoffice.appbuilder.assistant import tools as tools_module
from smarter.apps.frontoffice.appbuilder.assistant.context import (
    NO_DESIGN,
    PROJECT_MARKER,
    ProjectContext,
    ProjectFile,
)
from smarter.apps.frontoffice.appbuilder.const import (
    APP_BUILDER_LLMCLIENT_NAME,
    DESIGN_PATH,
    MAXIMUM_FILE_LENGTH,
)
from smarter.apps.frontoffice.appbuilder.models import AppFile, AppRecord
from smarter.apps.frontoffice.appbuilder.projects import create_project
from smarter.common.conf import smarter_settings
from smarter.lib.openai.messages import (
    assistant_message,
    system_message,
    user_message,
)
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS
from smarter.lib.typing import SmarterDictType

from .base_classes import TestAppBuilderQueuedTasksMixin, TestAppProjectBase

PROJECT_ID = 7


def context(design: str = "") -> ProjectContext:
    """A project without records, whose repository isn't generated yet."""
    files = {}
    if design:
        files[DESIGN_PATH] = ProjectFile(content=design, written_at=timezone.now())
    return ProjectContext(
        project_id=PROJECT_ID, prompt_id=11, user_profile=UserProfile(), name="Clinic", description="", files=files
    )


class TestAppBuilderToolkit(TestAppBuilderQueuedTasksMixin):
    """
    Test what each of App Builder's tools changes, which task it queues, and what it rejects.

    The LLM may send invalid arguments. The tests prove that such a call changes nothing, queues nothing, and returns a
    message that says what to correct. They also prove that a tool sees the changes that earlier tools of the same
    prompt made, before a worker has saved them, and that applying manifests and running a database script wait for the
    user's approval.

    The project exists only in memory, created by :func:`context`. The Celery tasks are replaced by stand-ins, and
    :meth:`queued` returns the arguments of each call to one.
    """

    def queued(self, task: str) -> list[tuple]:
        """The arguments of each time a task was queued."""
        return [call.args for call in self.app_builder_tasks[task].delay.call_args_list]

    def test_toolkit_protocol(self):
        """Every tool has a name that people read, costs nothing and is never cached.

        An apply and a database script wait for the person.
        """
        tools = toolkit.AppBuilderToolkit(context())
        names = [tool["function"]["name"] for tool in tools.tools]
        self.assertEqual(names, list(tools_module.TOOLS))
        for name in names:
            with self.subTest(tool=name):
                self.assertTrue(tools.owns(name))
                self.assertNotEqual(tools.display_name(name), name)
                self.assertIsNone(tools.resource_name(name))
                self.assertIsNone(tools.budget_resource(name))
                waits = name in (tools_module.APPLY, tools_module.RUN_DATABASE_SCRIPT)
                expected = ToolWait.USER if waits else ToolWait.NONE
                self.assertEqual(tools.waits_for(name), expected)
                self.assertFalse(tools.cacheable(name, MagicMock()))
        self.assertFalse(tools.owns("smarter_memory_remember"))
        # it writes whole apps, which takes more rounds of tool calls than a chat's question.
        self.assertIsInstance(tools, NeedsToolRounds)
        self.assertGreater(tools.tool_rounds, smarter_settings.max_tool_rounds)

    def test_invalid_calls(self):
        """The LLM learns what to correct, and nothing is queued."""
        tools = toolkit.AppBuilderToolkit(context("a a"))
        calls: list[tuple[str, Union[str, SmarterDictType], str]] = [
            ("smarter_app_unknown", {}, "not one of your tools"),
            (tools_module.DESCRIBE, {"name": ""}, "name"),
            (tools_module.DESCRIBE, "{not json", ""),
            (tools_module.RECORD, {"records": []}, "records"),
            (tools_module.RECORD, {"records": [{"kind": "wish", "text": "x"}]}, "kind"),
            (tools_module.EDIT_DESIGN, {"oldText": "b", "newText": "c"}, "doesn't have"),
            (tools_module.EDIT_DESIGN, {"oldText": "a", "newText": "c"}, "2 times"),
            (tools_module.WITHDRAW, {"key": "missing", "reason": ""}, "missing"),
        ]
        for name, arguments, expected in calls:
            with self.subTest(tool=name, arguments=arguments):
                result = tools.call(name, arguments)
                self.assertEqual(result.status, "invalid")
                self.assertIn(expected, result.message)
        for task in self.app_builder_tasks.values():
            task.delay.assert_not_called()

    def test_a_design_that_would_be_too_long(self):
        tools = toolkit.AppBuilderToolkit(context("ab"))
        result = tools.call(tools_module.EDIT_DESIGN, {"oldText": "a", "newText": "c" * MAXIMUM_FILE_LENGTH})
        self.assertIn("longer than", result.message)
        self.assertEqual(tools.context.design, "ab")

    def test_describe(self):
        tools = toolkit.AppBuilderToolkit(context())
        answer = tools.answer(tools_module.DESCRIBE, {"name": " Vet line ", "description": "Answers owners."})
        message = str(answer.output)
        # the prompt's own guidance still has the earlier name.
        self.assertIn("start with vet_line_", message)
        self.assertIn("vet-line.example/", message)
        self.assertEqual(self.queued("describe_app_project"), [(PROJECT_ID, "Vet line", "Answers owners.")])
        self.assertIn("Name: Vet line", tools.context.instructions())

    def test_describe_an_app_with_manifests(self):
        """Its resources keep their names, because their repository does."""
        tools = toolkit.AppBuilderToolkit(context())
        tools.context.write("src/core/secrets/a.yaml", "kind: Secret", "Secret", "clinic_key")
        result = tools.call(tools_module.DESCRIBE, {"name": "Vet line", "description": "Answers owners."})
        self.assertIn("keep the names", result.message)

    def test_writes_of_one_prompt_are_in_order(self):
        """An edit reads what the write before it wrote, and each is saved with a later time."""
        tools = toolkit.AppBuilderToolkit(context())
        tools.call(tools_module.WRITE_DESIGN, {"content": "# Vet line\n\n  For owners."})
        result = tools.call(tools_module.EDIT_DESIGN, {"oldText": "  For owners.", "newText": "  For pet owners."})
        self.assertEqual(result.status, "saved")
        first, second = self.queued("save_app_file")
        self.assertEqual(second[:3], (PROJECT_ID, DESIGN_PATH, "# Vet line\n\n  For pet owners."))
        self.assertLess(
            datetime.datetime.fromisoformat(first[3]),
            datetime.datetime.fromisoformat(second[3]),
        )

    def test_record_then_withdraw(self):
        """A record can be withdrawn in the prompt that made it, by the key that the LLM was given."""
        tools = toolkit.AppBuilderToolkit(context())
        records = [
            {"kind": "requirement", "text": "Never diagnoses.", "reason": "The regulator."},
            {"kind": "decision", "text": "English first."},
            {"kind": "note", "text": "Rejected a web search: the prices change daily."},
        ]
        result = tools.call(tools_module.RECORD, {"records": records})
        keys = result.message.removeprefix("keys: ").split(", ")
        self.assertEqual(
            self.queued("save_app_record"),
            [
                (PROJECT_ID, keys[0], "requirement", "Never diagnoses.", "The regulator."),
                (PROJECT_ID, keys[1], "decision", "English first.", ""),
                (PROJECT_ID, keys[2], "note", "Rejected a web search: the prices change daily.", ""),
            ],
        )
        instructions = tools.context.instructions()
        self.assertIn(f"- [{keys[0]}] Never diagnoses. Reason: The regulator.", instructions)
        self.assertTrue(instructions.index("Never diagnoses.") < instructions.index("## Decisions"))
        notes = instructions[instructions.index("## Your own notes") :]
        self.assertIn(f"- [{keys[2]}] Rejected a web search", notes)
        tools.call(tools_module.WITHDRAW, {"key": keys[1], "reason": "Both at once."})
        self.assertEqual(self.queued("withdraw_app_record"), [(PROJECT_ID, keys[1], "Both at once.")])
        self.assertNotIn("English first.", tools.context.instructions())

    def test_search_history(self):
        """The best matches come back in the order in which they were written, and only what people read."""
        long_text = "x" * 5000 + " the Google sheet " + "y" * 5000
        thread = [
            system_message("Google sheet"),
            user_message("Our prices are in a Google sheet."),
            assistant_message("Who keeps the sheet?"),
            user_message("Maria."),
            user_message(long_text),
        ]
        with patch.object(history, "load_thread", return_value=thread) as load:
            result = toolkit.AppBuilderToolkit(context()).call(tools_module.SEARCH_HISTORY, {"query": "GOOGLE sheet"})
        load.assert_called_once_with(11)
        self.assertEqual(result.status, "found")
        assert result.matches is not None
        self.assertEqual([match["position"] for match in result.matches], [2, 3, 5])  # type: ignore[index,call-overload]
        excerpt = str(result.matches[2]["text"])  # type: ignore[index,call-overload]
        self.assertIn("Google sheet", excerpt)
        self.assertEqual(len(excerpt), history.EXCERPT_LENGTH)

    def test_search_returns_the_best_only(self):
        thread: list[SmarterThreadMessage] = [user_message("price") for _ in range(history.MAXIMUM_MATCHES)]
        thread.append(user_message("price list"))
        matches = history.search_thread(thread, "price list")
        self.assertEqual(len(matches), history.MAXIMUM_MATCHES)
        self.assertEqual(matches[-1].text, "price list")
        self.assertEqual(history.search_thread(thread, "nothing"), [])


class TestListApps(TestAppProjectBase):
    """
    Test what the LLM learns about the user's other apps, from which it identifies the one that they mean.

    An app may have no description yet, so the list then contains the beginning of the user's first message. The test
    creates an app with a description, one with only a conversation, an empty one, and one of another user. It checks
    that the list contains the first three, links to the app's page, and marks the app of the current conversation.
    """

    def test_lists_the_persons_apps(self):
        described = self.new_project("Clinic assistant")
        described.description = "Answers parents' questions about vaccines."
        described.save()
        unnamed = self.new_project("Untitled app")
        session = unnamed.prompt
        assert session is not None
        opening = "I run a bakery" + "!" * apps.OPENING_LENGTH
        for sequence, message in enumerate([system_message("You are"), user_message(opening), user_message("More")]):
            role = str(message["role"])
            PromptMessage.objects.create(prompt=session, sequence=sequence, role=role, message=message)
        empty = create_project(self.non_admin_user_profile, "Empty")
        self.addCleanup(empty.delete)
        others = create_project(self.user_profile, "Somebody else's")
        self.addCleanup(others.delete)

        tools = toolkit.AppBuilderToolkit(ProjectContext.from_project(unnamed, session.pk))
        result = tools.call(tools_module.LIST_APPS, {})
        self.assertEqual(result.status, "found")
        self.assertIn(str(timezone.now().year), result.message)
        assert result.matches is not None
        found = {}
        for match in result.matches:
            summary = apps.AppSummary.model_validate(match)
            found[summary.name] = summary
        self.assertEqual(set(found), {"Clinic assistant", "Untitled app", "Empty"})
        self.assertEqual(found["Clinic assistant"].description, described.description)
        self.assertEqual(found["Clinic assistant"].opening, "")
        self.assertEqual(found["Clinic assistant"].url, f"/app-builder/{described.hashed_id}/")
        self.assertEqual(found["Untitled app"].opening, opening[: apps.OPENING_LENGTH])
        self.assertEqual(found["Empty"].opening, "")
        self.assertEqual([app.name for app in found.values() if app.isThisOne], ["Untitled app"])


class TestToolkitLoader(TestAppProjectBase):
    """
    Test which prompts receive App Builder's tools, and what the LLM is told about the project.

    The tools change a user's project, so only its owner receives them, in that project's own session. Another user, a
    superuser included, an anonymous visitor, a model without support for tools, and a prompt of any other LLMClient
    receive none. The instructions contain the project's design and its active records.

    :meth:`load` loads the toolkit as a given user, with a mock harness, and with the test's LLMClient in place of App
    Builder's.
    """

    def load(
        self, user: Optional[User], prompt, model: str = "gpt-test"
    ) -> tuple[MagicMock, Optional[toolkit.AppBuilderToolkit]]:
        """Load the toolkit for a prompt that a user sent.

        Return the harness's stand-in too.
        """
        host = MagicMock(prompt=prompt, model=model)
        with acting_user(user), patch.object(toolkit_loader, "APP_BUILDER_LLMCLIENT_NAME", self.llmclient.name):
            loaded = toolkit_loader.load_toolkit(host)
        return host, loaded

    def test_the_owner_gets_the_tools_and_the_project(self):
        project = self.new_project()
        AppFile.objects.create(project=project, path=DESIGN_PATH, content="# Plan", written_at=timezone.now())
        AppRecord.objects.create(project=project, key="1", kind="requirement", text="Is polite.")
        AppRecord.objects.create(project=project, key="2", kind="decision", text="Old.", status="withdrawn")
        host, loaded = self.load(self.non_admin_user, project.prompt)
        self.assertIsNotNone(loaded)
        marker, instructions = host.replace_system_instructions.call_args.args
        self.assertEqual(marker, PROJECT_MARKER)
        self.assertTrue(instructions.startswith(PROJECT_MARKER))
        self.assertIn("# Plan", instructions)
        self.assertIn("[1] Is polite.", instructions)
        self.assertNotIn("Old.", instructions)

    def test_a_new_project_has_no_design(self):
        project = self.new_project()
        host, _ = self.load(self.non_admin_user, project.prompt)
        self.assertIn(NO_DESIGN, host.replace_system_instructions.call_args.args[1])

    def test_nobody_else_gets_them(self):
        """Neither a superuser, nor an anonymous person, nor a model without tools."""
        project = self.new_project()
        cases = [
            (self.admin_user, "gpt-test"),
            (None, "gpt-test"),
            (self.non_admin_user, sorted(TOOLS_UNSUPPORTED_MODELS)[0]),
        ]
        for user, model in cases:
            with self.subTest(user=getattr(user, "pk", None), model=model):
                host, loaded = self.load(user, project.prompt, model)
                self.assertIsNone(loaded)
                host.replace_system_instructions.assert_not_called()

    def test_other_prompts_dont_get_them(self):
        """Neither a prompt of another LLMClient, nor a session of App Builder's that belongs to no project."""
        project = self.new_project()
        prompt = project.prompt
        host = MagicMock(prompt=prompt, model="gpt-test")
        self.assertNotEqual(self.llmclient.name, APP_BUILDER_LLMCLIENT_NAME)
        with acting_user(self.non_admin_user):
            self.assertIsNone(toolkit_loader.load_toolkit(host))
        project.prompt = None
        project.save()
        _, loaded = self.load(self.non_admin_user, prompt)
        self.assertIsNone(loaded)
