"""
Load App Builder's tools, for a prompt of one of its projects.

:mod:`smarter.apps.backoffice.llmtool.toolkit_loaders` lists this loader (ADR-050).
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.toolkit import ToolkitHost
from smarter.apps.backoffice.mcpserver.services.acting_user import current_acting_user
from smarter.apps.frontoffice.appbuilder.const import APP_BUILDER_LLMCLIENT_NAME
from smarter.apps.frontoffice.appbuilder.models import AppProject
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches
from smarter.lib.openai.model_quirks import TOOLS_UNSUPPORTED_MODELS

from .context import PROJECT_MARKER, ProjectContext
from .toolkit import AppBuilderToolkit

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.PROMPT_LOGGING])


def load_toolkit(host: ToolkitHost) -> Optional[AppBuilderToolkit]:
    """
    Load App Builder's tools, and tell the LLM about the project, for a prompt that its owner sent.

    :param host: The prompt's harness.
    :returns: The toolkit, or None for any other LLMClient, for a session that belongs to no project, for a person whose
        project it isn't, and for a model that can't call tools.
    """
    prompt = host.prompt
    if prompt is None or prompt.llmclient is None or prompt.llmclient.name != APP_BUILDER_LLMCLIENT_NAME:
        return None
    if str(host.model) in TOOLS_UNSUPPORTED_MODELS:
        logger.warning("App Builder's model %s can't call tools", host.model)
        return None
    project = AppProject.objects.select_related("user_profile").filter(prompt_id=prompt.pk).first()
    if project is None:
        return None
    acting_user = current_acting_user()
    if acting_user is None or acting_user.pk != project.user_profile.user_id:
        logger.warning("project %s: a prompt of somebody else's got no tools", project.pk)
        return None
    context = ProjectContext.from_project(project, prompt.pk)
    host.replace_system_instructions(PROJECT_MARKER, context.instructions())
    return AppBuilderToolkit(context)


__all__ = ["load_toolkit"]
