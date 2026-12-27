"""
Smarter App Builder: an assistant that designs and builds AI applications in a conversation with the user (ADR-052).

A user describes what they want, for example "My clinic misses calls at night. I want an assistant to answer them." App
Builder interviews the user about the requirements, writes the app's design, writes a manifest for each Smarter resource
that the app needs, and applies the manifests to the platform. The user needs no knowledge of Smarter, and writes no
code.

App Builder itself consists of ordinary Smarter resources: LLMClients, an Orchestrator, an MCPClient, a WebsearchPlugin
and Guardrails. The manifests of these resources are in ``data/manifests/``, and ``manage.py initialize_app_builder``
applies them on behalf of the Smarter admin. The ``appbuilder`` Django app provides what those resources cannot do
themselves: it stores each user's projects, and gives App Builder's LLM the tools with which it builds an app.

**What a project is**

A project is one app that a user builds. Each project has:

- **one permanent conversation** between the user and App Builder;
- **a repository**: the app's files, such as ``docs/Design.md`` and the manifests in ``src/``;
- **records**: the requirements and decisions that App Builder learned from the user, and App Builder's own notes;
- **the names of the Secrets** that the app requires. The values are stored separately, encrypted.

A project is private to the user who created it.

**How it works**

The life of an app follows these steps, each of which has a module or a package of its own:

1. **The user creates a project.** :mod:`~smarter.apps.frontoffice.appbuilder.projects` creates the project, and
   :mod:`~smarter.apps.frontoffice.appbuilder.repositories` generates its first files from a template.
2. **The user and App Builder design the app.** :mod:`~smarter.apps.frontoffice.appbuilder.assistant` contains the
   instructions and the tools of App Builder's LLM. :mod:`~smarter.apps.frontoffice.appbuilder.team` starts a team of
   LLMClients, which builds an app in the background.
3. **App Builder writes the manifests.** :mod:`~smarter.apps.frontoffice.appbuilder.manifests` validates each manifest,
   and :mod:`~smarter.apps.frontoffice.appbuilder.architecture` draws a diagram of the resources that the manifests
   declare.
4. **The user applies the app.** :mod:`~smarter.apps.frontoffice.appbuilder.assistant.applying` applies the manifests
   when the user approves the request in the chat, and :mod:`~smarter.apps.frontoffice.appbuilder.applies` when the user
   clicks the Apply button.
5. **The user takes the app elsewhere**, if they want to. :mod:`~smarter.apps.frontoffice.appbuilder.deboard` exports
   the app with its data, and removes the app from Smarter.

The other modules support all of these steps:

- :mod:`~smarter.apps.frontoffice.appbuilder.models` defines the database tables of the projects.
- :mod:`~smarter.apps.frontoffice.appbuilder.tasks` contains the Celery tasks, which save changes and do slow work in
  the background.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder` synchronizes a project with a folder on the user's computer.
- :mod:`~smarter.apps.frontoffice.appbuilder.signals` announces every event in the life of an app, and
  :mod:`~smarter.apps.frontoffice.appbuilder.receivers` logs the events.
- :mod:`~smarter.apps.frontoffice.appbuilder.live` sends the events to the user's browser.
- :mod:`~smarter.apps.frontoffice.appbuilder.api` contains the APIs of the web console, of the Smarter CLI, and of the
  public.
"""
