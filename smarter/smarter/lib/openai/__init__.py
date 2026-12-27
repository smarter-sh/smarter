"""
The messages, tools and models of OpenAI's chat completions api.

Smarter sends prompts to many providers, almost all of which support this api. The package builds on the types of the
``openai`` package, and adds what that package doesn't provide:

- :mod:`~smarter.lib.openai.enum`: the names of the keys and roles in messages, including those that Smarter adds
- :mod:`~smarter.lib.openai.messages`: functions that create and read messages
- :mod:`~smarter.lib.openai.tools`: the definitions of function tools, and their arguments
- :mod:`~smarter.lib.openai.model_capabilities`: which parameters each model supports
- :mod:`~smarter.lib.openai.model_quirks`: recognition of the errors that a model returns for a parameter that it
  doesn't support

The clients that send the requests are in :mod:`smarter.apps.backoffice.provider`.
"""
