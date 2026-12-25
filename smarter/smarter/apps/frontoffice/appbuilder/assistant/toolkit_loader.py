"""
Load App Builder's tools, for a prompt of one of its projects, or of a member of the team that works on one.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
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
    Return the step of the team's run that a member's prompt carries out.

    :param prompt: The member's chat session.
    :returns: The step, or None for a prompt that no run of App Builder's team sent, e.g. one from the workbench.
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
    Return the tools that a member of the team has, which the Orchestrator's manifest lists.

    :param step: The member's step.
    :returns: The tools' function names, from ``tools`` in the harness's ``config``.
    """
    config = step.harness.config or {}
    names = config.get("tools") or []
    return frozenset(str(name) for name in names)


def load_toolkit(host: ToolkitHost) -> Optional[AppBuilderToolkit]:
    """
    Load App Builder's tools, and tell the LLM about the project, for a prompt that its owner sent.

    :param host: The prompt's harness.
    :returns: The toolkit, or None for any other LLMClient, for a session that belongs to no project, for a person whose
        project it isn't, and for a model that can't call tools.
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
        # a member works in the project of the conversation that started the run.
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
