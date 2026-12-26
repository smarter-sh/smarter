"""
App Builder's assistant: the project context and the tools that extend its LLMClient's manifest.

- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.context` holds the state of the project, which is included in the
  system prompt and updated by the prompt's own tool calls.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit` implements the toolkit, and dispatches the LLM's tool
  calls to the modules that handle them.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader` loads the toolkit, for prompts that the project's
  owner sends.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.history` searches the project's entire conversation.
"""
