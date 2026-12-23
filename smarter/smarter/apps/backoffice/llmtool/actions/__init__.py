"""
The LLM's actions: built-in tools with which it does something outside the chat, e.g. send an email or post to Slack.

- :mod:`~smarter.apps.backoffice.llmtool.actions.toolkit`: the tools that the harness offers, and their answers.
- :mod:`~smarter.apps.backoffice.llmtool.actions.email`: send an action's email, which the worker does.
- :mod:`~smarter.apps.backoffice.llmtool.actions.slack`: post an action's Slack message, which the worker does.

An LLMClient's ``spec.config.actions`` sets them up, and says where each one goes
(:mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.actions`).
"""
