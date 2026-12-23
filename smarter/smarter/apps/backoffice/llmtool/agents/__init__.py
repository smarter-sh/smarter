"""
The LLM's agents: other LLMClients that it may ask a question, each as a built-in tool, during a chat.

- :mod:`~smarter.apps.backoffice.llmtool.agents.toolkit`: the tools that the harness offers, and their answers.
- :mod:`~smarter.apps.backoffice.llmtool.agents.chain`: the LLMClients that a prompt passed through, which keep a
  question from going round in a circle or deeper than the platform allows.

An LLMClient's ``spec.config.agents`` lists its agents
(:mod:`smarter.apps.frontoffice.llmclient.manifest.models.llmclient.spec.config.agents`), and
:class:`~smarter.apps.frontoffice.llmclient.models.LLMClientAgent` links them.
"""
