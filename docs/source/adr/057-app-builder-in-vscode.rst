ADR-057: App Builder Works in VS Code Through a Versioned API
=============================================================

Status
------
Proposed.

Context
-------
An App Builder project (:doc:`ADR-052 <052-app-builder>`) is a repository of manifests, and people who write code already
have it open in an editor. They talk with App Builder in a browser, keep ``smarter app connect`` running in a terminal, and
read the result in VS Code. Coding agents such as GitHub Copilot and Claude Code have moved that conversation into the
editor's right sidebar, beside the files that it changes. The Smarter extension for VS Code can do the same for App Builder
(`#1342 <https://github.com/smarter-sh/smarter/issues/1342>`__).

Most of what it needs exists:

- A project's conversation is a chat session of App Builder's LLMClient. The chat api accepts an API key, and gives App
  Builder its tools when the key's user owns the project.
- The cli connects the folder, and enforces the permission rules on the user's computer.
- The project's events are streamed (:doc:`ADR-055 <055-live-events>`).

The projects themselves are the gap. Their endpoints are under ``/api/web/appbuilder/``, the web console's own api, which
:doc:`ADR-034 <034-web-console-api>` keeps internal and unversioned so that it can change with the console. The platform's
token middleware lets an API key through to them, but nothing promises that they stay as they are. An installed extension is
updated on its user's schedule and talks to platforms of several versions, so it needs an api that keeps its promises.

Decision
--------
1. **App Builder gets a public api at** ``/api/v1/app-builder/``. It authenticates with an API key, acts as the key's user,
   and is part of the OpenAPI document and its compatibility promise. A project stays private to its owner: anybody else, a
   superuser included, receives a ``404``. A key that is restricted to one resource is refused, as elsewhere.

2. **It has what a conversation in an editor needs, and no more.** The first version can:

   - list, create, rename and read projects, with the state of the chat, the team, the Secrets and the folder;
   - read a file of a project that has no connected folder;
   - save a Secret, apply manifests, and cancel the team's run;
   - stream the project's events.

   The architecture, Deboard, and deleting a project or its conversation stay in the web console, to which the extension links.

3. **Both apis call the same functions.** A view authenticates, validates and answers. Creating, applying and everything
   else is done by App Builder's own modules, as :doc:`ADR-033 <033-dry>` requires. The public api has response models of
   its own where the console's are shaped by its page.

4. **The conversation uses the chat api as it is.** The public api returns the chat's url and session key. Prompts,
   confirmations and attachments then work as they do in the console, and the key's user pays for them.

5. **The chat is a webview in the right sidebar, made with Smarter Chat.** The extension bundles the published
   ``@smarter.sh/ui-chat`` package, and contributes the view with VS Code's ``secondarySidebar`` contribution point. Files
   open in VS Code's editor, and git and differences are shown by VS Code's own views.

6. **The webview never holds the API key, and makes no requests.** It passes each request to the extension, which adds the
   key from VS Code's SecretStorage. The extension accepts requests only for the chat of the open project, on the selected
   platform, so that text from an LLM that somehow ran as a script couldn't use the key for anything else. A content security
   policy forbids the webview to load or call anything on the network. For this, Smarter Chat gets a property that replaces
   the function with which it sends requests.

7. **The cli remains the only program that works in the folder.** The extension starts ``smarter app connect`` for the
   folder that the user chose, and stops it when the project is closed. It passes the key in an environment variable, since a
   command line is visible to other programs. The cli gets an output of one JSON object per line, from which the extension
   shows the connection's state. Without the cli, the sidebar explains how to install it, and the conversation works
   without a folder.

8. **Nothing runs in a workspace that the user hasn't trusted.** In VS Code's Restricted Mode the user can chat, but the
   extension connects no folder.

9. **It is the same extension, for VS Code 1.106 and later.** 1.106 is the first version with the contribution point. The
   extension keeps its Marketplace identifier, so its users receive App Builder as an update, and its display name becomes
   *Smarter*, because it no longer only edits manifests.

Alternatives Considered
-----------------------
- **Calling** ``/api/web/`` **from the extension.** It would work today. Rejected: a change to the console's page could
  break every installed extension, or the console would have to stop changing.
- **Showing the web console's page in the webview.** Rejected: it depends on a browser session inside VS Code, and it
  repeats a file tree and an editor in a narrow panel.
- **A participant in VS Code's own Chat view.** Rejected: that view can't show App Builder's questions, its team or its form
  for a Secret, and the conversation would share a tab with other agents.
- **The folder's connection written again in TypeScript.** It would spare the user the cli. Rejected: the code that decides
  what may run on a user's computer would exist twice, and the copies would come to disagree.
- **An API key in the webview.** Simpler, since Smarter Chat accepts one. Rejected: the webview shows text that an LLM wrote.
- **The Activity Bar for older versions of VS Code.** Rejected: a second placement to build and test, for versions that are
  more than a year old. They keep the extension's last release that supports them.
- **A second extension for App Builder.** Rejected: both would need the platform, the API key and the manifests' schemas.

Consequences
------------
**Positive:**

- Users design an app beside its files, and move between VS Code and the web console within one conversation.
- Other programs can use App Builder: the cli and the SDKs receive the same api.
- The rules for what App Builder may do on a computer stay in one program.

**Negative:**

- App Builder has a second client. A new feature must be added to it, or deliberately left to the web console.
- The public api can't change as freely as the console's, and similar endpoints exist in both.
- The work spans four repositories: smarter, smarter-console (Smarter Chat), smarter-cli and smarter-vscode-yaml.
- An editor that is built on an older VS Code can't install the new version.
- Each open project holds one more stream, and counts toward the limit in :doc:`ADR-055 <055-live-events>`.
- Voice input isn't offered at first, because a webview can't be relied on to reach the microphone.

Related ADRs
------------
- :doc:`ADR-023: API Versioning <023-api-versioning>`
- :doc:`ADR-033: DRY <033-dry>`
- :doc:`ADR-034: The Web Console API <034-web-console-api>`
- :doc:`ADR-052: App Builder Designs an Application in a Conversation <052-app-builder>`
- :doc:`ADR-055: App Builder's Page Follows an App Through Streamed Events <055-live-events>`
