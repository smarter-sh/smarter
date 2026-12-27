"""
App Builder's assistant: how App Builder's LLM learns about Smarter, designs an app with the user, and builds the app.

App Builder is an LLMClient that plans and builds an app in a conversation with the user. Assume that the LLM knows nothing about
Smarter or about the user's project. The ``assistant`` package gives App Builder's LLM two things:

1. **Knowledge**: what Smarter offers, how to design an app well, and the current state of the user's project.
2. **Tools**: Python functions that the LLM uses to write the app's design and manifests, to apply the manifests to the platform, and
   more.

**How it works**

For example, a user writes to App Builder: "My clinic misses calls at night. I want an assistant to answer them."

1. **Smarter loads the user's project.** :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit_loader` verifies that the user
   owns the project, and loads the project from the database.

2. **Smarter writes the system prompt**, the instructions that the LLM gets with every message.
   :mod:`~smarter.apps.frontoffice.appbuilder.assistant.context` combines the state of the project with:

   - the project's rules and skills, from :mod:`~smarter.apps.frontoffice.appbuilder.assistant.guidance`;
   - the list of SAMKinds and their documentation, from :mod:`~smarter.apps.frontoffice.appbuilder.assistant.references`;
   - the Extensions that the platform's operator has installed, from
     :mod:`~smarter.apps.frontoffice.appbuilder.assistant.extensions`.

3. **The LLM uses tools.** :mod:`~smarter.apps.frontoffice.appbuilder.assistant.tools` describes the tools to the LLM.
   :mod:`~smarter.apps.frontoffice.appbuilder.assistant.toolkit` checks each request from the LLM to use a tool, and passes the request
   to the module that does the work:

   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.references` searches and reads Smarter's documentation and source code.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.files` writes the app's manifests, and asks the user for passwords and API
     keys.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.applying` applies the manifests to the platform, which creates the app.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.databases` runs SQL scripts in the app's databases.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.history` searches the conversation.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.apps` lists the user's other apps.
   - :mod:`~smarter.apps.frontoffice.appbuilder.assistant.teamwork` delegates work to a team of LLMClients.

4. **The LLM answers the user**, after it has used as many tools as it needs.

The tools also depend on three other modules:

- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.permissions` determines which of the app's files App Builder may read and change.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.folder` reads and writes the app's files on the user's own computer.
- :mod:`~smarter.apps.frontoffice.appbuilder.assistant.base` defines what every tool has in common.
"""
