"""
Test :mod:`smarter.apps.backoffice.orchestrator.supervisor`: a planner's plan, its questions, and cancelling a run.

The provider's handler is replaced with a fake that answers each step, and the test carries out the queued tasks.
"""

from datetime import timedelta
from typing import Optional
from unittest.mock import patch

from django.utils import timezone

from smarter.apps.backoffice.orchestrator import runtime, supervisor
from smarter.apps.backoffice.orchestrator.const import (
    LOST_RUN_MINUTES,
    MAX_STEPS_AT_ONCE,
)
from smarter.apps.backoffice.orchestrator.contract.models import OrchestratorApiRun
from smarter.apps.backoffice.orchestrator.models import (
    OrchestrationRun,
    OrchestrationStep,
    Orchestrator,
    OrchestratorHarness,
)
from smarter.apps.backoffice.orchestrator.models.orchestration_run import (
    OrchestrationRunStatus,
)
from smarter.apps.backoffice.orchestrator.models.orchestrator import (
    OrchestrationStrategy,
)
from smarter.apps.backoffice.orchestrator.plan import PlanStepStatus
from smarter.apps.backoffice.orchestrator.tasks import execute
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.provider.services.text_completion.lib.thread import (
    content_of,
)
from smarter.apps.backoffice.provider.services.text_completion.providers import (
    smarter_compatible_client,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.base_classes import TestAccountQueuedTasksMixin
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.prompting import new_session
from smarter.lib import json
from smarter.lib.openai.messages import content_text
from smarter.lib.typing import SmarterDictType

from .base_classes import TestOrchestratorQueuedTasksMixin
from .test_runtime import lambda_response

STATUS = OrchestrationRunStatus


class TestSupervisor(TestAccountMixin, TestAccountQueuedTasksMixin, TestOrchestratorQueuedTasksMixin):
    """A run whose planner has two assistants."""

    llmclients: dict[str, LLMClient]
    orchestrator: Orchestrator

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.llmclients = {}
        cls.orchestrator = Orchestrator.objects.create(
            name=f"test_supervisor_{cls.hash_suffix}",
            user_profile=cls.user_profile,
            strategy=OrchestrationStrategy.SUPERVISOR,
            max_iterations=10,
        )
        for name, role in (("planner", "planner"), ("writer", "executor"), ("critic", "critic")):
            llmclient = LLMClient.objects.create(
                sharing="shared",
                name=f"test_{name}_{cls.hash_suffix}",
                user_profile=cls.user_profile,
                deployed=False,
            )
            cls.llmclients[name] = llmclient
            OrchestratorHarness.objects.create(orchestrator=cls.orchestrator, llmclient=llmclient, role=role)

    @classmethod
    def tearDownClass(cls):
        cls.orchestrator.delete()
        LLMClient.objects.filter(pk__in=[llmclient.pk for llmclient in cls.llmclients.values()]).delete()
        super().tearDownClass()

    def setUp(self):
        super().setUp()
        self.decisions: list[SmarterDictType] = []
        self.failing: set[str] = set()
        self.calls: list[tuple[Prompt, str, Optional[UserProfile]]] = []
        patcher = patch.object(smarter_compatible_client, "get_smarter_harness", return_value=self.answer)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(OrchestrationRun.objects.filter(orchestrator=self.orchestrator).delete)

    def answer(self, user_profile, prompt, data, plugins=None, prompting_user_profile=None):
        """Answer a step: the planner's next decision, or an assistant's name, as the provider's handler does."""
        message = content_text(content_of(data["messages"][0]))
        self.calls.append((prompt, message, prompting_user_profile))
        if prompt.llmclient == self.llmclients["planner"]:
            return lambda_response(json.dumps(self.decisions.pop(0)))
        if any(text in message for text in self.failing):
            return lambda_response("", status=500)
        return lambda_response(f"done by {prompt.llmclient.name}")

    def step(self, key: str, assistant: str = "writer", after: tuple[str, ...] = ()) -> SmarterDictType:
        """Return a step as a planner writes it."""
        name = self.llmclients[assistant].name
        return {"key": key, "title": f"Step {key}", "assistant": name, "message": f"Do {key}.", "after": list(after)}

    def start(self, *decisions: SmarterDictType, in_conversation: bool = False) -> OrchestrationRun:
        """Start a run whose planner decides these, one after another, and carry out only its first turn."""
        self.decisions = list(decisions)
        prompt = None
        if in_conversation:
            prompt = new_session(self.llmclients["critic"], "https://example.com/", "test")
            self.addCleanup(Prompt.objects.filter(pk=prompt.pk).delete)
        run = OrchestrationRun.objects.create(
            orchestrator=self.orchestrator,
            objective="Build it.",
            started_by=self.non_admin_user_profile,
            prompt=prompt,
        )
        runtime.execute_run(run.pk)
        return run

    def finished(self, run: OrchestrationRun) -> OrchestrationRun:
        """Carry out the rest of a run."""
        self.carry_out_queued_tasks()
        run.refresh_from_db()
        return run

    def statuses(self, run: OrchestrationRun) -> dict[str, str]:
        """Return the status of each step of a run's plan, by its key."""
        run.refresh_from_db()
        return {step.key: step.status.value for step in supervisor.plan_of(run).steps}

    def test_a_plan_is_carried_out_together(self):
        """Independent steps start at once, up to the limit; one that builds on others is given their answers."""
        writes = [self.step(str(number)) for number in range(1, 5)]
        review = self.step("review", "critic", after=("1", "2"))
        run = self.start({"plan": [*writes, review]}, {"done": True, "result": "Built."})
        queued = [call.args for call in self.orchestrator_tasks["carry_out_plan_step"].delay.call_args_list]
        self.assertEqual(queued, [(run.pk, key) for key in ("1", "2", "3")])
        self.assertEqual(len(queued), MAX_STEPS_AT_ONCE)
        self.assertEqual(self.statuses(run)["4"], "planned")

        run = self.finished(run)
        self.assertEqual((run.status, run.result), (STATUS.SUCCEEDED, {"text": "Built."}), run.error_message)
        self.assertEqual(set(self.statuses(run).values()), {"succeeded"})
        self.assertEqual(run.iteration_count, 7)
        review_message = next(message for _, message, _ in self.calls if "Do review." in message)
        self.assertEqual(review_message.count(f"done by {self.llmclients['writer'].name}"), 2)
        news = self.calls[-1][1]
        self.assertIn("Step review, Step review:", news)
        plan = OrchestratorApiRun.from_model(run).plan
        self.assertEqual([step.key for step in plan], ["1", "2", "3", "4", "review"])

    def test_a_step_that_fails(self):
        """The planner is told, with the steps that can't start, and plans again without them."""
        self.failing = {"Do 1."}
        run = self.start(
            {"plan": [self.step("1"), self.step("2"), self.step("3", after=("1",))]},
            {"plan": [self.step("2"), self.step("4")]},
            {"done": True, "result": "Half of it."},
        )
        run = self.finished(run)
        self.assertEqual(run.status, STATUS.SUCCEEDED, run.error_message)
        self.assertEqual(self.statuses(run), {"1": "failed", "2": "succeeded", "4": "succeeded"})
        told = [message for prompt, message, _ in self.calls if prompt.llmclient == self.llmclients["planner"]]
        self.assertIn("could not answer", told[1])
        self.assertIn("These steps can't start", told[1])
        self.assertNotIn("Step 1,", told[2])

    def test_plans_that_cannot_be_carried_out(self):
        """The planner is told what is wrong, and answers again."""
        stranger = {**self.step("1"), "assistant": "nobody"}
        broken: list[tuple[SmarterDictType, str]] = [
            ({"plan": ["write it"]}, "not an object"),
            ({"plan": [{**self.step("1"), "message": ""}]}, "no valid"),
            ({"plan": [stranger]}, "named no assistant"),
            ({"plan": [self.step("1"), self.step("1")]}, "the same key"),
            ({"plan": [self.step("1", after=("2",)), self.step("2", after=("1",))]}, "for each other: 1, 2"),
            ({}, "didn't finish"),
        ]
        run = self.start(*[plan for plan, _ in broken], {"done": True})
        run = self.finished(run)
        self.assertEqual(run.status, STATUS.SUCCEEDED)
        for (_, problem), (_, message, _) in zip(broken, self.calls[1:]):
            self.assertIn(problem, message)

    def test_a_question(self):
        """A run waits for the person, holds no worker, and goes on with their answer, which they pay for."""
        run = self.start({"question": "Which price?"}, {"done": True, "result": "Built."}, in_conversation=True)
        run.refresh_from_db()
        self.assertEqual((run.status, run.question), (STATUS.WAITING, "Which price?"))
        self.assertEqual(OrchestratorApiRun.from_model(run).question, "Which price?")
        self.orchestrator_tasks["continue_orchestration_run"].delay.assert_not_called()

        supervisor.answer_run(run.pk, "Ten dollars.")
        run = self.finished(run)
        self.assertEqual((run.status, run.question), (STATUS.SUCCEEDED, ""))
        self.assertIn("The person answered:\nTen dollars.", self.calls[-1][1])
        self.assertEqual({call[0].pk for call in self.calls}, {self.calls[0][0].pk})
        for _, _, payer in self.calls:
            self.assertEqual(payer, self.non_admin_user_profile)
        with self.assertRaises(supervisor.RunNotWaitingError):
            supervisor.answer_run(run.pk, "Again.")

    def test_a_question_that_nobody_can_answer(self):
        """A run that no conversation started has nobody to ask, and is charged to its LLMClients' owners."""
        run = self.finished(self.start({"question": "Which price?"}, {"done": True, "result": "Built."}))
        self.assertEqual(run.status, STATUS.SUCCEEDED)
        self.assertNotIn('"question"', self.calls[0][1])
        self.assertIsNone(self.calls[0][2])

    def test_cancel(self):
        """A cancelled run starts no other step, and drops the answer of one that is under way."""
        run = self.start({"plan": [self.step("1"), self.step("2", after=("1",))]})
        self.assertTrue(supervisor.cancel_run(run.pk))
        supervisor.finish_step(run.pk, "1", "late", failed=False)
        calls = len(self.calls)
        run = self.finished(run)
        self.assertEqual(run.status, STATUS.CANCELLED)
        self.assertIsNotNone(run.completed_at)
        self.assertEqual(set(self.statuses(run).values()), {"cancelled"})
        self.assertEqual(len(self.calls), calls)
        self.assertFalse(supervisor.cancel_run(run.pk))
        runtime.finish(run, STATUS.SUCCEEDED, result="late")
        run.refresh_from_db()
        self.assertEqual(run.status, STATUS.CANCELLED)

    def test_a_task_that_is_delivered_twice(self):
        """A step that was carried out isn't carried out again."""
        run = self.start({"plan": [self.step("1")]}, {"done": True})
        execute.carry_out_plan_step(run.pk, "1")
        calls = len(self.calls)
        execute.carry_out_plan_step(run.pk, "1")
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(self.finished(run).status, STATUS.SUCCEEDED)
        execute.continue_orchestration_run(run.pk)
        execute.carry_out_plan_step(run.pk, "1")

    def test_an_assistant_that_left(self):
        """A step whose assistant isn't in the Orchestrator any more fails, and the planner is told."""
        run = self.start({"plan": [self.step("1")]}, {"done": True})
        harness = OrchestratorHarness.objects.filter(
            orchestrator=self.orchestrator, llmclient=self.llmclients["writer"]
        )
        harness.update(is_active=False)
        self.addCleanup(harness.update, is_active=True)
        self.assertEqual(self.finished(run).status, STATUS.SUCCEEDED)
        self.assertEqual(self.statuses(run), {"1": PlanStepStatus.FAILED.value})

    def test_too_many_steps(self):
        """The run ends when it has taken maxIterations steps, and what hadn't started is cancelled."""
        Orchestrator.objects.filter(pk=self.orchestrator.pk).update(max_iterations=2)
        self.addCleanup(Orchestrator.objects.filter(pk=self.orchestrator.pk).update, max_iterations=10)
        run = self.finished(self.start({"plan": [self.step("1"), self.step("2"), self.step("3")]}))
        self.assertEqual(run.status, STATUS.MAX_ITERATIONS_EXCEEDED)
        self.assertEqual(self.statuses(run), {"1": "succeeded", "2": "cancelled", "3": "cancelled"})

    def test_a_lost_run(self):
        """A run that nothing has changed for longer than a task may take is given up."""
        run = self.start({"plan": [self.step("1")]})
        first = OrchestrationStep.objects.get(run=run)
        OrchestrationStep.objects.filter(pk=first.pk).update(status=OrchestrationStep.StepStatus.RUNNING)
        self.assertNotIn(run.pk, execute.fail_lost_orchestration_runs())
        long_ago = timezone.now() - timedelta(minutes=LOST_RUN_MINUTES + 1)
        OrchestrationRun.objects.filter(pk=run.pk).update(updated_at=long_ago)
        self.assertIn(run.pk, execute.fail_lost_orchestration_runs())
        run.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((run.status, first.status), (STATUS.FAILED, OrchestrationStep.StepStatus.FAILED))
