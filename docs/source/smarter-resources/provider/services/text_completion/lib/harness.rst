Harness
========

.. image:: /_static/harness.svg
   :alt: SmarterHarness.harness() takes one prompt, sent from Smarter Chat, the web console's workbench or the chat
         api, through five steps: begin, prepare, ask the LLM, the tool rounds, and finish. A cached answer, an
         Interview step, a blocked guardrail or a used-up budget answers the prompt without the LLM and goes straight
         to finish, as any other error does. A tool call may wait for the person in the chat, or for an approver,
         whose decision a worker finishes. The Provider's ProviderApi sends each request in the OpenAI Chat
         Completions or Anthropic Messages api. The toolkits of the LLMClient's resources and Smarter's built-in
         tools are offered in prepare and answered in the tool rounds. The class is built from one mixin per step,
         in lifecycle, on one mixin per rule, in base.
   :width: 100%

.. automodule:: smarter.apps.backoffice.provider.services.text_completion.lib.harness
    :members: SmarterHarness
    :show-inheritance:

.. toctree::
   :maxdepth: 1

   harness/lifecycle
   harness/base
   harness/openai
   harness/anthropic
