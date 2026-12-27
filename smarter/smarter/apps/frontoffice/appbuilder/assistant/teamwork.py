"""
Delegation: how App Builder has a team build a large app while it continues to talk with the user.

A large app has many manifests, and App Builder's LLM would need a long time to write every manifest itself. App Builder can delegate the
work to its team, which builds the app in the background. The team is an Orchestrator, a kind of SAM resource that coordinates several
LLMClients. Each LLMClient in the team has a role: planner, writer, researcher or reviewer.

**How it works**

1. **App Builder writes the app's design** in ``docs/Design.md``, together with the user. The team builds the app from
   ``docs/Design.md``.
2. **App Builder starts the team** with its ``smarter_app_start_team`` tool, which :meth:`TeamTools.start` runs. If ``docs/Design.md``
   is empty, :meth:`TeamTools.start` tells the LLM to write the design first.
3. **The team writes the app's manifests**, with App Builder's own tools. The Orchestrator's manifest lists the tools that each member of
   the team may use. The web console displays the team's plan and progress beside the chat.
4. **The team can ask a question**, for example "On which days is the clinic closed?" The team then waits. App Builder asks the user, and
   gives the answer to the team with its ``smarter_app_answer_team`` tool, which :meth:`TeamTools.answer` runs.
5. **The team finishes**, and Smarter sends the result to App Builder.

App Builder can stop the team at any time with its ``smarter_app_cancel_team`` tool, which :meth:`TeamTools.cancel` runs. The project keeps
the files that the team has already written.

:mod:`smarter.apps.frontoffice.appbuilder.team` contains the functions that start and stop the Orchestrator.
"""

from smarter.apps.backoffice.orchestrator.supervisor import (
    RunNotWaitingError,
    answer_run,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.frontoffice.appbuilder.signals import (
    app_team_answered,
    app_team_refused,
    app_team_started,
)
from smarter.apps.frontoffice.appbuilder.team import (
    TeamRefusedError,
    cancel_latest_run,
    latest_run,
    start_run,
)

from .base import AppToolResult, invalid
from .context import ProjectContext
from .tools import AnswerTeamArguments, CancelTeamArguments, StartTeamArguments

NO_RUN = "Your team isn't at work on this app."
"""The error message that the LLM receives when there is no active run to cancel."""


class TeamTools:
    """
    The tools with which App Builder directs its team.

    - ``smarter_app_start_team`` starts the team, with :meth:`start`.
    - ``smarter_app_answer_team`` answers the team's question, with :meth:`answer`.
    - ``smarter_app_cancel_team`` stops the team, with :meth:`cancel`.

    The team works on one task at a time for each project. :meth:`answer` and :meth:`cancel` apply to the team's current task.

    :param context: The state of the project.
    """

    def __init__(self, context: ProjectContext):
        self.context = context

    def start(self, request: StartTeamArguments) -> AppToolResult:
        """
        Start a run of the team.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        if not self.context.design:
            return invalid("The team works from docs/Design.md, and nothing is written there yet. Write it first.")
        prompt = Prompt.objects.get(pk=self.context.prompt_id)
        try:
            run = start_run(prompt, self.context.user_profile, request.objective)
        except TeamRefusedError as e:
            app_team_refused.send(sender=self.__class__, project_id=self.context.project_id)
            return invalid(str(e))
        app_team_started.send(sender=self.__class__, project_id=self.context.project_id, run_id=run.pk)
        message = (
            "The team has started. The person sees its plan and its progress beside the chat. Tell them in a sentence "
            "what it does, and that they can go on talking to you. Don't write the files that you gave to it."
        )
        return AppToolResult(status="started", message=message)

    def answer(self, request: AnswerTeamArguments) -> AppToolResult:
        """
        Answer the question that the team's run is waiting on, so that the run resumes.

        :param request: The tool's arguments.
        :returns: The tool result.
        """
        run = latest_run(self.context.prompt_id)
        try:
            if run is None:
                raise RunNotWaitingError()
            answer_run(run.pk, request.answer)
        except RunNotWaitingError:
            return invalid("Your team asks nothing now.")
        app_team_answered.send(sender=self.__class__, project_id=self.context.project_id, run_id=run.pk)
        return AppToolResult(status="started", message="The team goes on.")

    def cancel(self, request: CancelTeamArguments) -> AppToolResult:
        """
        Cancel the team's active run.

        :param request: The tool's arguments, of which there are none.
        :returns: The tool result.
        """
        run = cancel_latest_run(self.context.project_id, self.context.prompt_id)
        if run is None:
            return invalid(NO_RUN)
        return AppToolResult(status="saved", message="The run is cancelled. The files that it wrote are still there.")


__all__ = ["TeamTools"]
