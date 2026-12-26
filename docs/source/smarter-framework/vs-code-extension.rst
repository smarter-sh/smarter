VS Code Extension
=================

The Smarter extension for `Visual Studio Code <https://code.visualstudio.com/>`__ puts
:doc:`App Builder <smarter-app-builder>` in the sidebar, where you design an AI app in a conversation, and is the
editor for :doc:`Smarter manifests <smarter-manifests>`. It checks a manifest as you type, completes
and explains its keys, fixes common mistakes, and validates, applies and deploys it on your Smarter
platform, without leaving the editor. It does for Smarter's YAML what the Kubernetes and Red Hat YAML
extensions do for Kubernetes manifests, and it adds the :doc:`Smarter CLI <smarter-cli>`'s commands.

.. code-block:: console

   code --install-extension Querium.smarter-manifest

Or search the Extensions view for **Smarter**, by Querium. It needs VS Code 1.106 or later. The extension is on the
`Visual Studio Marketplace <https://marketplace.visualstudio.com/items?itemName=Querium.smarter-manifest>`__,
and its source is `github.com/smarter-sh/smarter-vscode-yaml <https://github.com/smarter-sh/smarter-vscode-yaml>`__.

Any YAML file whose ``apiVersion`` is ``smarter.sh/v1`` is a manifest, whatever its name. Other YAML
files are left alone.

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: Secret
   metadata:
     name: openai_api_key
     description: The OpenAI API key of the customer support LLMClient.
     version: 1.0.0
   spec:
     config:
       value: sk-xxxx


The Extension, the CLI or the SDK?
----------------------------------

All three are clients of the same :doc:`Smarter API <smarter-api>`, and apply the same manifests.

.. list-table::
   :header-rows: 1
   :widths: 34 33 33

   * - VS Code Extension
     - :doc:`Smarter CLI <smarter-cli>`
     - :doc:`Smarter Python SDK </smarter-framework/smarter-sdks/smarter-python>`
   * - For **writing** manifests: errors as you type, completion, help.
     - For people at a terminal, and shell scripts.
     - For your own software: applications, services, tests.
   * - **Smarter: Apply Manifest**
     - ``smarter apply -f secret.yaml``
     - ``client.manifests.apply("secret.yaml")``

The extension reads the CLI's configuration file, so if you have run ``smarter configure``, it needs
no other setup.


What It Does
------------

App Builder in the sidebar
~~~~~~~~~~~~~~~~~~~~~~~~~~

Run **Smarter: Open App Builder**, and describe the app that you want. :doc:`App Builder <smarter-app-builder>` designs it
with you and writes its manifests, in the right sidebar, beside your files. Your apps are the same ones as in the web
console, so a conversation that you start in one goes on in the other.

- **Connect a folder** to have the app's files on your computer. The extension runs the :doc:`Smarter CLI <smarter-cli>`,
  which must be installed, in place of the terminal that you would otherwise keep open. App Builder runs a command there
  only if a rule in the folder's ``.claude/settings.local.json`` allows it, or you do in the conversation.
- The sidebar shows the plan of App Builder's team and its progress, the app's design document, and each manifest's state on
  your platform. **Apply** creates or updates the app's resources, after you confirm.
- You enter a Secret that the app needs in an input box of VS Code's. It is saved encrypted on your platform, and App
  Builder never sees it.

In a workspace that you don't trust, in VS Code's Restricted Mode, you can talk with App Builder, but it connects no folder.
The app's architecture, and deleting an app, are in the web console: **Open App Builder in Web Console** takes you there.

Validation as you type
~~~~~~~~~~~~~~~~~~~~~~

Each manifest is checked against the JSON Schema of its kind, which the platform generates from the
same Pydantic models that ``apply`` validates with. Problems are underlined at the exact key or value
they are about, and listed in the Problems panel:

- YAML syntax errors, and values of the wrong type: ``metadata.description: Must be string or null.``
- missing required keys: ``Missing required key 'version' in metadata.``
- values outside their allowed set: ``Must be one of: "hour", "day", "week", "month".``
- unknown kinds and misspelled keys, with a suggestion:
  ``Unknown key 'descripton' in metadata. Did you mean 'description'?``

A misspelled key is worth catching early: the platform ignores keys that a kind doesn't declare, so
the manifest would apply without the setting that you meant. These are warnings, not errors, and the
``smarterYaml.unknownKeys`` setting turns them off.

The extension reads YAML exactly as the platform does (YAML 1.1, as Python's PyYAML reads it), so a
value such as ``postalCode: 02139`` is the string ``"02139"`` in the editor, as it is on the
platform. A file may hold several manifests, separated by ``---``.

Quick fixes
~~~~~~~~~~~

Press ``Ctrl+.`` (``Cmd+.`` on macOS) on a problem to fix it: rename a misspelled key or kind, choose
one of a value's allowed values, or add a missing required key.

Completion and help
~~~~~~~~~~~~~~~~~~~

- Completion offers the keys that the mapping under the cursor may have, required keys first, laid
  out for their type, and the values of ``kind``, ``apiVersion``, booleans and fields with a fixed
  set of values.
- Hovering over a key shows its type, whether it is required, its description and its default.
  Hovering over the ``kind`` links to the kind's page in these docs, for example
  :doc:`Secrets <../smarter-resources/smarter-secret>`.
- Completing a key also offers whole blocks from the kind's example manifest, such as
  ``apiData (example)`` or ``prompt (example)``, each value a placeholder to fill in. After ``-`` in
  a list of mappings, such as an ApiPlugin's parameters, it offers a new item from the example.
- In an empty YAML file, type ``smarter`` to insert a complete example manifest of any kind, or run
  **Smarter: New Manifest...**.

Outline and folding
~~~~~~~~~~~~~~~~~~~

The Outline view, the breadcrumbs above the editor and **Go to Symbol in Editor**
(``Ctrl+Shift+O``) show each manifest of a file by its name and kind, with its keys below it. Each
manifest of a multi-document file folds on its own, as does every mapping and list.

Links between manifests
~~~~~~~~~~~~~~~~~~~~~~~

Manifests refer to each other by name: an ApiPlugin's ``spec.connection`` names an ApiConnection, an
LLMClient's ``spec.guardrails`` and ``spec.plugins`` name Guardrails and plugins, and many kinds name
the Secret that holds a credential. On such a name, or on a manifest's ``metadata.name``:

- **Go to Definition** (``F12``) opens the manifest in your workspace that defines it, or, if none
  does, the platform's manifest of the resource, read-only.
- **Find All References** (``Shift+F12``) lists every manifest in the workspace that names it.
- **Rename Symbol** (``F2``) renames the resource and every reference to it in the workspace.
  Applying the renamed manifest creates a new resource on the platform: delete the old one yourself.

A name that no manifest in the workspace defines, and that your platform doesn't have, is a warning.
The platform's names are read with your API key; without one, nothing is reported.

AI assistants
~~~~~~~~~~~~~

The extension gives AI assistants in VS Code, such as GitHub Copilot in agent mode, tools to write
correct manifests: ``#smarterValidate`` validates a manifest and reports each problem with its line,
``#smarterKind`` gives a kind's description, example manifest and, if asked, its JSON Schema,
``#smarterResources`` lists the names of a kind's resources on your platform, and
``#smarterDescribe`` reads a resource's manifest, with its secret values masked.

The tools only read: applying, deploying and deleting stay with you. A tool that reads from your
platform asks you first, and what it reads is sent to the assistant's model.

Working with your platform
~~~~~~~~~~~~~~~~~~~~~~~~~~

With an API key, the extension runs the :doc:`manifest API <smarter-api/cli>`'s commands on the
manifest in the editor. They are in the Command Palette, under **Smarter:**, and Validate, Apply and
Compare are also links above each manifest.

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Command
     - What it does
   * - **Validate Manifest on Platform**
     - Validates the manifest exactly as ``apply`` would, without saving it. This finds what a JSON
       Schema can't, such as a field whose value depends on another. Set
       ``smarterYaml.validateOnSave`` to run it on every save.
   * - **Apply Manifest**
     - Creates the resource, or updates it to match the manifest, after you confirm. The
       confirmation says whether the resource is new, or lists the fields that applying changes,
       with **Show Changes** to open a diff.
   * - **Compare with Platform**
     - Opens a diff of the resource as your platform has it, beside the manifest in the editor.
   * - **Deploy Resource** / **Undeploy Resource**
     - Deploys or undeploys the manifest's resource, for the kinds that deploy. Deploying can create
       real, billable infrastructure.
   * - **Delete Resource**
     - Deletes the manifest's resource, after you confirm.
   * - **Show Resource Logs**
     - Opens the logs of the manifest's resource, for the kinds that have them, such as an LLMHost.
   * - **Chat with LLMClient...**
     - Chats with an LLMClient: type each message in an input box, and read the conversation beside
       the editor. An LLMClient manifest also has a Chat link.
   * - **Show Platform Status**
     - Opens your platform's version, infrastructure and compute.
   * - **Show Journal...**
     - Lists your account's 50 newest API requests, and opens one with its request and response.
   * - **Open Resource from Platform...**
     - Opens the manifest of an existing resource in a new editor, to read it or change it.
   * - **Show Account (whoami)**
     - Shows the user and account of your API key.

Every change to a platform goes through the same manifest API as the CLI's, and asks you first,
naming the resource and the platform.

The **Smarter** view in the activity bar lists your platform's resources by kind. Click one to open
its manifest. Its context menu copies its name, shows its logs, chats with an LLMClient, deploys or
undeploys it, for the kinds that deploy, and deletes it, after you confirm.


Getting Started
---------------

1. Install the extension from the Marketplace.

   .. image:: https://cdn.smarter.sh/docs/smarter-vscode-marketplace-extension.png
      :width: 100%
      :alt: The Smarter Manifest extension in the Visual Studio Marketplace

2. Run **Smarter: Get Started**, or open it from **Help > Welcome**, for a walkthrough of the steps
   below.
3. Open a manifest, or create one with **Smarter: New Manifest...**. Validation, completion and help
   work at once, with no API key.
4. To validate on your platform and apply, choose your platform and API key (below).


Connecting to Your Platform
---------------------------

The status bar shows the platform that the extension talks to. Click it, or run **Smarter: Select
Platform...**, to choose production, a local development platform (``http://localhost:9357``), or
any other URL. The choice is the ``smarterYaml.rootUrl`` setting.

Each platform has its own API key, which you create in the web console. Run **Smarter: Set API
Key...** to save it: the extension checks it with the platform first, and keeps it in your operating
system's keychain, never in a settings file.

If you use the :doc:`Smarter CLI <smarter-cli>`, you can skip that step. The extension uses the key
that ``smarter configure`` saved in ``~/.smarter/config.yaml`` for the platform's environment:
``local`` for ``localhost``, ``alpha``, ``beta`` or ``next`` for URLs that start with them, and
``prod`` otherwise.


Settings
--------

.. list-table::
   :header-rows: 1
   :widths: 30 20 50

   * - Setting
     - Default
     - Description
   * - ``smarterYaml.rootUrl``
     - ``https://ubc.smarter.sh``
     - The URL of your Smarter platform.
   * - ``smarterYaml.schemaSource``
     - ``platform``
     - ``platform`` reads each kind's schema from your platform, so that it matches the version you
       apply to, and falls back to the schemas bundled with the extension when the platform can't be
       reached. ``bundled`` works offline.
   * - ``smarterYaml.validateOnSave``
     - ``false``
     - Also validate on the platform when you save a manifest. Needs an API key.
   * - ``smarterYaml.compareBeforeApply``
     - ``true``
     - Before Apply, read the resource from the platform, and list the fields that applying changes
       in the confirmation.
   * - ``smarterYaml.checkReferences``
     - ``true``
     - Warn about a name that refers to a resource that neither your workspace nor your platform
       has. Needs an API key.
   * - ``smarterYaml.unknownKeys``
     - ``warning``
     - How to report a key that the kind doesn't declare: ``warning``, ``information`` or ``off``.
   * - ``smarterYaml.codeLens``
     - ``true``
     - Show the Validate, Apply, Compare and documentation links above each manifest.
   * - ``smarterYaml.cliPath``
     - ``smarter``
     - The path of the Smarter CLI, with which App Builder connects a folder. A workspace can't change it.
   * - ``smarterYaml.requestTimeout``
     - ``10000``
     - How long to wait for the platform, in milliseconds.


How It Stays Current
--------------------

The extension has no schemas of its own. It uses the :doc:`Smarter OpenAPI Contract <smarter-openapi>`:
each kind's JSON Schema, which every platform serves at ``/api/v1/cli/json-schema/<Kind>/``, the
example manifest of each kind, and the OpenAPI document, from which the extension's API client is
typed. A copy of the contract is bundled with the extension, for offline use, and is refreshed from
the platform's repository as the platform changes. A new kind, field or allowed value therefore
reaches the editor without any change to the extension's code.


Troubleshooting
---------------

- **The extension's log** is in the Output panel, under **Smarter**. It says where each schema came
  from, and why a request to the platform failed.
- **The platform was upgraded**, and the editor still uses the old schemas: run **Smarter: Reload
  Schemas**.
- **"Authentication failed"**: the API key isn't valid for this platform. Run **Smarter: Set API
  Key...**, and check the platform in the status bar.
- **App Builder isn't offered**: your platform needs a version of Smarter that has it, and its administrator can turn it off.
- **"The smarter cli isn't installed"**: install it, or set ``smarterYaml.cliPath`` to its path.
- **No errors are shown** in a YAML file: check that its first lines are ``apiVersion: smarter.sh/v1``
  and a ``kind``.

The extension's design decisions are recorded in its
`architecture decision records <https://github.com/smarter-sh/smarter-vscode-yaml/tree/main/docs/adr>`__.
