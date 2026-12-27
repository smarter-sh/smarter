"""
The entry point: how a prompt to an LLMClient becomes a prompt to App Builder.

App Builder is an LLMClient. The harness, the part of Smarter that manages the conversation between a user and an LLM, treats App Builder
like every other LLMClient. :func:`load_toolkit` gives App Builder two things that other LLMClients lack: knowledge of the user's
project, and the tools with which App Builder builds an app.

**How it works**

The harness calls :func:`load_toolkit` for every message that a user sends to an LLMClient.
:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` contains the list of functions that the harness calls (ADR-050).
:func:`load_toolkit` then takes the following steps:

1. **Identify the LLMClient.** :func:`load_toolkit` continues only for App Builder and for the members of App Builder's team, and only if
   the LLM is able to use tools.
2. **Find the project.** Each project has one conversation between the user and App Builder, which identifies the project. A member of the
   team has a conversation of its own, so :func:`member_step` finds the conversation in which App Builder started the team.
3. **Verify the owner.** :func:`load_toolkit` continues only if the user owns the project, which keeps each project private to its owner.
4. **Load the project** from the database, as a :class:`~smarter.apps.frontoffice.appbuilder.assistant.context.ProjectContext`, and
   inject the project's state into the system prompt.
5. **Return the tools**, as an :class:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit.AppBuilderToolkit`. A member of the team
   gets only the tools that the Orchestrator's manifest lists for the member, which :func:`allowed_tools` reads.

In every other case, :func:`load_toolkit` returns None, and the conversation continues without App Builder's tools.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.apps.backoffice.mcpserver.services.acting_user import current_acting_user
from smarter.apps.backoffice.orchestrator.models import OrchestrationStep
from smarter.apps.backoffice.prompt.models import Prompt
from smarter.apps.backoffice.prompt.turns import current_source
from smarter.apps.frontoffice.appbuilder.const import (
    APP_BUILDER_LLMCLIENT_NAME,
    APP_BUILDER_TEAM_NAME,
    TEAM_MEMBER_PREFIX,
)
from smarter.apps.frontoffice.appbuilder.models import AppProject
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS
from smarter.lib.typing import required

from .context import PROJECT_MARKER, ProjectContext
from .toolkit import AppBuilderToolkit

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def member_step(prompt: Prompt) -> Optional[OrchestrationStep]:
    """
    Return the step of a team run that a member's prompt is carrying out.

    :param prompt: The member's chat session.
    :returns: The step, or None if the prompt does not belong to a run of App Builder's team, for example because it was
        sent from the workbench.
    """
    steps = OrchestrationStep.objects.select_related("run__orchestrator", "harness")
    step = steps.filter(prompt=prompt, status=OrchestrationStep.StepStatus.RUNNING).order_by("-sequence").first()
    if step is None or step.run.prompt_id is None:  # type: ignore[attr-defined]
        return None
    orchestrator = step.run.orchestrator
    if orchestrator.name != APP_BUILDER_TEAM_NAME:
        return None
    return step


def allowed_tools(step: OrchestrationStep) -> frozenset[str]:
    """
    Return the tools that a member of the team may use, as configured in the Orchestrator's manifest.

    :param step: The member's step.
    :returns: The function names listed under ``tools`` in the harness's ``config``.
    """
    config = step.harness.config or {}
    names = config.get("tools") or []
    return frozenset(str(name) for name in names)


def load_toolkit(host: ToolkitHost) -> Optional[AppBuilderToolkit]:
    """
    Load App Builder's toolkit, and add the project's section to the system prompt.

    :param host: The prompt's harness.
    :returns: The toolkit, or None if it does not apply: the LLMClient is neither App Builder nor a member of its team,
        the session does not belong to a project, the user is not the project's owner, or the model does not support
        tool calls.
    """
    prompt = host.prompt
    if prompt is None or prompt.llmclient is None:
        return None
    name = prompt.llmclient.name or ""
    is_member = name.startswith(TEAM_MEMBER_PREFIX)
    if name != APP_BUILDER_LLMCLIENT_NAME and not is_member:
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        logger.warning("App Builder's model %s can't call tools", host.model)
        return None
    session_id = prompt.pk
    allowed = None
    if is_member:
        step = member_step(prompt)
        if step is None:
            return None
        # a member has its own chat session, so find the project through the conversation that started the run.
        session_id = required(step.run.prompt_id, "prompt_id")  # type: ignore[attr-defined]
        allowed = allowed_tools(step)
    project = AppProject.objects.select_related("user_profile").filter(prompt_id=session_id).first()
    if project is None:
        return None
    acting_user = current_acting_user()
    if acting_user is None or acting_user.pk != project.user_profile.user_id:
        logger.warning("project %s: a prompt of somebody else's got no tools", project.pk)
        return None
    context = ProjectContext.from_project(project, session_id)
    host.replace_system_instructions(PROJECT_MARKER, context.instructions(is_member))
    is_alone = is_member or bool(current_source())
    return AppBuilderToolkit(context, allowed, is_alone)


__all__ = ["load_toolkit"]
