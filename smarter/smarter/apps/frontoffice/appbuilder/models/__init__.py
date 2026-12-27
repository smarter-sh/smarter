"""
The database: what Smarter stores about each project.

A conversation about an app can continue for weeks, and an LLM has no memory of its own. Smarter therefore stores the
results of the conversation in four tables:

- :class:`~smarter.apps.frontoffice.appbuilder.models.app_project.AppProject`: an app that a user builds with App
  Builder.
- :class:`~smarter.apps.frontoffice.appbuilder.models.app_file.AppFile`: a file in the app's repository, such as the
  design document or a manifest.
- :class:`~smarter.apps.frontoffice.appbuilder.models.app_record.AppRecord`: a requirement, a decision or a note.
- :class:`~smarter.apps.frontoffice.appbuilder.models.app_secret.AppSecret`: the name of a Secret that the app requires.

Every file, record and Secret name belongs to one project, and is deleted with the project. The conversation itself is a
:class:`~smarter.apps.backoffice.prompt.models.Prompt`, which the prompt app stores.

App Builder's tools save their changes with the Celery tasks in
:mod:`smarter.apps.frontoffice.appbuilder.tasks.projects`.
"""

from .app_file import AppFile
from .app_project import AppProject
from .app_record import AppRecord
from .app_secret import AppSecret

__all__ = ["AppFile", "AppProject", "AppRecord", "AppSecret"]
