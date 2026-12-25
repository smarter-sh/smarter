"""
What Smarter gives App Builder's LLM beyond its manifest: the project, and the tools that write in it.

- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.context`: the project as each prompt starts with it, and as
  the prompt's own tool calls change it.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit`: the tools.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader`: offers them, to the project's owner alone.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.history`: the search of the whole conversation.
"""
