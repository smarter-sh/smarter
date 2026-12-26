"""
Synchronization with a local folder on the user's computer.

The user connects the folder to a project with ``smarter app connect`` (ADR-052, decisions 2 to 6).

- :mod:`~smarter.apps.frontoffice.appbuilder.folder.contract`: the JSON messages that the CLI and the platform exchange.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.channel`: the Redis message queues between a prompt and the CLI.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.sync`: synchronizes the folder with the project's stored files.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.commands`: evaluates a command against the project's permission
  rules.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.git`: runs the project page's Commit, Push and Pull commands.
"""
