Technical Reference
===================

These are the Python modules that serve :doc:`Smarter Chat </smarter-framework/smarter-chat>`, the React chat component. A
chat makes two kinds of request. It first asks for its configuration, and then sends each prompt.

- :doc:`Contract <technical-reference/contract>`: the Pydantic models of every request and response, the source of the chat's
  TypeScript types.
- :doc:`Configuration View <technical-reference/config-view>`: answers the first request, with everything that the chat
  needs to draw itself.
- :doc:`Prompt API View <technical-reference/prompt-api-view>`: runs a prompt and returns the LLM's answer.
- :doc:`Prompt Progress <technical-reference/progress>`: the events that report what a prompt is doing while it runs.
- :doc:`Per-LLMClient CORS Origins <technical-reference/cors>`: which websites may host an LLMClient's chat.
- :doc:`Workbench Page <technical-reference/workbench-view>`: the web console's page for trying out an LLMClient.

To call these endpoints from your own software, read :doc:`The Chat API Contract <api-contract>`. For the console's use of
them, read :doc:`How the Web Console Hosts It <web-console-hosting>`.

.. toctree::
   :maxdepth: 1

   technical-reference/contract
   technical-reference/config-view
   technical-reference/prompt-api-view
   technical-reference/progress
   technical-reference/cors
   technical-reference/workbench-view
