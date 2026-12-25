"""
A project's folder on the person's computer, which ``smarter app connect`` connects (ADR-052, decisions 2 to 6).

- :mod:`~smarter.apps.frontoffice.appbuilder.folder.contract`: the JSON that the cli and the platform exchange.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.channel`: the messages between a prompt and the cli, in Redis.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.sync`: how the folder and the project's own files are kept the same.
- :mod:`~smarter.apps.frontoffice.appbuilder.folder.commands`: what the permissions say of a command.
"""
