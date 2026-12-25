"""
The tools with which App Builder's LLM starts its team, answers the team's questions, and cancels its run.

The team is an Orchestrator that builds the app in the background (:mod:`smarter.apps.frontoffice.appbuilder.team`).
"""

from smarter.apps.backoffice.orchestrator.supervisor import (
    RunNotWaitingError,
    answer_run,
    cancel_run,
)
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.frontoffice.appbuilder.signals import (
    app_team_answered,
    app_team_cancelled,
    app_team_refused,
    app_team_started,
)
from smarter.apps.frontoffice.appbuilder.team import (
    TeamRefusedError,
    is_unfinished,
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
    The team tools of a prompt.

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
        run = latest_run(self.context.prompt_id)
        if run is None or not is_unfinished(run) or not cancel_run(run.pk):
            return invalid(NO_RUN)
        app_team_cancelled.send(sender=self.__class__, project_id=self.context.project_id, run_id=run.pk)
        return AppToolResult(status="saved", message="The run is cancelled. The files that it wrote are still there.")


__all__ = ["TeamTools"]
