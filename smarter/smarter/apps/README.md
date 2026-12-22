# Django apps

This directory contains the Django 'apps' for the project. In Django, an 'app'
is a modular component that encapsulates a specific set of related
functionality, such as models, views, templates, and static files. Apps
are designed to be reusable and self-contained, making it easier to organize
and maintain code. By placing all apps in this folder, we keep the project
structure clean and ensure that each app's logic is separated, which improves
scalability and maintainability. This approach also makes it straightforward
to add, remove, or update individual apps as the project evolves.

The apps are in three groups:

- `core/`: what every other app depends on, and the platform's own resources: the shared plumbing (`platform`: the
  console's page view, the admin site, the api's signals and namespaces, the SAM kinds), accounts, authentication
  (`drf`), annotations, the journal, infrastructure, Secrets, custom domains and the docs pages.
- `backoffice/`: the machinery behind an LLMClient: its tools (`llmtool`, `mcpclient`, `mcpserver`), data
  (`connection`, `vectorstore`, `vectorsearch`), models (`provider`, `proxy`, `llmhost`), prompts, guardrails,
  orchestrators and visitor records; and the api and the dashboard, which serve and show all of it.
- `frontoffice/`: the LLMClients that people use, and what they do with them: catalogs, interviews, doodles; and
  `platform_admin`, which sets up the whole platform (`initialize_platform`, `load_from_github`, the Apply page, the
  LLM Price Checker), and so may import every other app.

An app's label is its own name, e.g. `llmclient`, whatever its group, so moving an app between groups changes none of
its tables or migrations.
