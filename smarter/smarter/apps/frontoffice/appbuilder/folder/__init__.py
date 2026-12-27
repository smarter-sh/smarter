"""
The connected folder: how a project and a folder on the user's computer stay identical (ADR-052, decisions 2 to 6).

Smarter saves an app's files in its database. A user who wants to open the files in an editor, keep them in git, or work
on them with Claude Code runs ``smarter app connect`` in a folder on their own computer. While the command runs, the
Smarter CLI copies each change from the project to the folder, and from the folder to the project.

Smarter cannot open a connection to the user's computer. The CLI therefore sends every request, to the API in
:mod:`smarter.apps.frontoffice.appbuilder.api.cli`, and receives its work in the responses.

**What it provides**

- :mod:`~smarter.apps.frontoffice.appbuilder.folder.contract` defines the JSON messages that the CLI and the platform
  exchange.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.sync` compares the folder with the project, and determines which
  files to copy, and in which direction.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.channel` passes operations from App Builder to the CLI, such as
  writing a file or running a command, and passes the results back.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.commands` determines whether a command requires the user's approval.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.git` implements the page's Commit, Push and Pull commands.

:mod:`smarter.apps.frontoffice.appbuilder.assistant.folder` uses this package on behalf of App Builder's tools.

**Security**

The user's computer makes the final decision. The CLI checks each operation against the permission rules in the folder,
whatever the platform has decided.
"""
