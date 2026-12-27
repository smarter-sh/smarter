Smarter LLMTool
===============

Overview
--------

An LLM by itself can only write text. What it can do beyond that, such as look up an order, read a web page or draw a
picture, it does by calling a tool: a function that the application offers it, with a description of what the function is
for. The LLM decides when to call it, and the application runs it and returns the answer. See
:doc:`llmtool/how-tools-work`.

LLMTool is the Django app, ``smarter.apps.backoffice.llmtool``, that gives Smarter's LLMs their tools, and more kinds of
resource meet here than anywhere else on the platform. A query of your database, a skill written in markdown, the tools of
an MCP server and a question for another LLMClient have little in common, and each has a manifest of its own. The LLM sees
them all in the same way, as functions that it can call. So Smarter can treat them all in the same way too: each call is
checked against its budget, and can be made to wait until a person agrees to it.

.. figure:: /_static/llmtool-kinds.svg
   :alt: The LLM of an LLMClient calls a function, and LLMTool answers it. Below are the kinds of resource that give the
         LLM a tool, in three groups. The LLMTool app's own are Plugin, SqlPlugin, ApiPlugin, SkillPlugin,
         WebsearchPlugin, ImageSearchPlugin and FileLibraryPlugin, and the Extensions, which are installed rather than
         declared. The kinds of other apps that become tools are MCPClient, Vectorsearch, LLMClient, and Interview with
         its Catalog. The kinds that the tools use are SqlConnection, ApiConnection, Vectorstore and Secret.
   :width: 100%
   :class: img-bottom-margin

The Kinds of Tool
-----------------

The app's own seven kinds are the **plugins**. Each is a manifest, and the kind says where the answer comes from:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Kind
     - What the LLM gets
   * - :doc:`StaticPlugin <llmtool/plugin/static>`
     - Facts that you write in the manifest itself
   * - :doc:`SqlPlugin <llmtool/plugin/sql>`
     - The result of a query of your database, through a :doc:`SqlConnection <connection/resources/sql>`
   * - :doc:`ApiPlugin <llmtool/plugin/api>`
     - The response of a web API, through an :doc:`ApiConnection <connection/resources/api>`
   * - :doc:`SkillPlugin <llmtool/plugin/skill>`
     - Instructions for a task, in Anthropic's Skills format, which it reads when it needs them
   * - :doc:`WebsearchPlugin <llmtool/plugin/websearch>`
     - Web pages, with their sources
   * - :doc:`ImageSearchPlugin <llmtool/plugin/image-search>`
     - Images from the web
   * - :doc:`FileLibraryPlugin <llmtool/plugin/file-library>`
     - Images, slides and documents from your own storage

When no plugin fits, an :doc:`Extension </smarter-framework/smarter-extensions>` is a tool written in Python. You install it
from the extension registry, so it has no manifest and isn't a SAM kind.

Four kinds of tool come from resources that belong to other apps:

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Kind
     - What the LLM gets
   * - :doc:`MCPClient <smarter-mcpclient>`
     - The tools of an MCP server
   * - :doc:`Vectorsearch <smarter-vectorsearch>`
     - Passages from the documents of a :doc:`Vectorstore <smarter-vectorstore>`
   * - :doc:`LLMClient <smarter-llmclient>`
     - The answer of another LLMClient, asked as an :doc:`agent <llmtool/agents>`
   * - :doc:`Interview <smarter-interview>`
     - The cart of an order, with the items and prices of a :doc:`Catalog <smarter-catalog>`

An LLMClient's manifest can also turn on tools that Smarter answers itself: :doc:`actions <llmtool/actions>`, which send an
email or post to Slack, and :doc:`media <llmtool/media>`, which draws images and reads text aloud.

Behind all of them is one interface, the :doc:`toolkit <llmtool/toolkit>`. A new kind of tool is a new toolkit, and the code
that runs a prompt stays as it is.

Plugins
-------

LLMTool Plugins ("plugins") provide a `declarative <https://en.wikipedia.org/wiki/Declarative_programming>`__
`yaml <https://en.wikipedia.org/wiki/YAML>`__
`manifest <https://kubernetes.io/docs/concepts/overview/working-with-objects/>`__
alternative to programming in Python in order to
extend :doc:`LLM tool functionality <llmtool/how-tools-work>`. Every kind of Smarter plugin extends the LLM
tool specification, so in these docs "plugin" always means a Smarter LLMTool Plugin. Plugins are
implemented in the ``smarter.apps.backoffice.llmtool`` Django app.

.. important::

   Smarter's plugins protect your AI application from bad actors in several ways: they run their calls
   in a special, isolated sandbox that can't reach Smarter's internal resources on its private network;
   they receive only the credentials that each
   call needs for its own information retrieval; and they run only verified code, from the platform's
   own dependencies to every extension (see **Plugin Execution Sandbox**, below).

:doc:`Smarter Application Manifests (SAM) <../smarter-framework/developer-reference/smarter-drf/manifest>`
are used to :doc:`define LLMTool Plugins <llmtool/how-it-works>`, which can be used to provide several powerful kinds of
enterprise data integrations, two of which require a ``Connection`` resource as well as a ``Secret``
resource to store authentication credentials:

**Plugin Types**

 - :doc:`llmtool/plugin/skill`: These plugins provide Anthropic standard Skills definitions in markdown format. See `The Complete Guide To Building Skills For Claude <https://resources.anthropic.com/hubfs/The-Complete-Guide-to-Building-Skill-for-Claude.pdf>`__
 - :doc:`llmtool/plugin/websearch`: Experimental. These plugins search the open web, and read web pages, with citations.
 - :doc:`llmtool/plugin/image-search`: Experimental. These plugins search for images with the Brave Image Search API, and return a list of image urls.
 - :doc:`llmtool/plugin/file-library`: These plugins show files from your own storage, such as an S3 bucket in your AWS account: images, slides, handouts and documents.
 - :doc:`llmtool/plugin/static`: These plugins provide structured data that is part of the SAM itself.
 - :doc:`llmtool/plugin/sql`: These plugins allow you to run SQL queries against a connected database.
 - :doc:`llmtool/plugin/api`: These plugins allow you to connect to external APIs.

**Connection Types**

 - :doc:`connection/resources/api`: Connect to REST APIs.
 - :doc:`connection/resources/sql`: Connect to SQL databases.

**Plugin Execution Sandbox**

As with WordPress, plugins increase an AI application's attack surface. In Smarter, a plugin designed to
access an external resource like a database, an API or to search the web runs its calls inside a
special sandboxed environment: Smarter's
:doc:`tool worker <../smarter-framework/smarter-on-kubernetes/tool-worker>`, a standalone Kubernetes
pod whose capabilities are restricted in several ways.

 - **Credentials.** The sandbox lacks access to sensitive environment data that normal pods have.
   By contrast, it receives exactly one credential at a time: the credential for the external resource that the plugin
   is trying to reach, and only for the duration
   of the call that it is running. Meanwhile, it does **not** have access to Smarter's database password,
   nor its Secrets, its
   encryption key, its LLM provider keys, nor any kind of cloud role nor a Kubernetes token. It is
   effectively unable to interact with the Django framework in any way.
 - **Infrastructure.** The sandbox's root filesystem is completely read-only and it runs as a non-root
   user: it can write only to temporary
   scratch volumes, which are erased with the pod. So malicious code can't modify Smarter's own code
   nor its third-party PyPi Python packages, it can't download nor plant a backdoor that would survive a restart,
   and it can't install tools
   nor gain root access to break out of the container. Anything it does write disappears with the pod.
 - **Network.** The sandbox's pods run in an application group of their own, ``smarter-tools``.
   Other kinds of Smarter pods can communicate with each other. But not these, these are isolated.
   They are also subject to stricter network policies:

   - **Outbound to the internet:** they can reach public addresses, on ports 443, 80 and 3306,
     but not private ones. *(Keep in mind that reaching APIs,
     databases and web sites that a manifest author or the LLM chooses is the sandbox's sole job.)*
   - **Outbound from inside the platform:** these pods can communicate with only three services:

     - Redis, which acts as a broker by delivering tool calls to the sandbox and carrying their results back to the platform.
     - DNS, to look up host names.
     - Smarter's own MariaDB server, though only in isolated cases for Smarter's example plugins for its tutorials. [#mariadb]_

   - **No private addresses:** the sandbox can't reach any private nor link-local address: not
     the app's pods, nor the other pod workers, the cluster's nodes, the Kubernetes API nor the cloud's
     instance metadata service. Likewise, its HTTP client refuses private addresses too, on every request and
     every redirect, so a url that resolves to one fails before the network policy is even needed.
   - **Inbound:** nothing. No pod, inside or outside the cluster, can open a connection to the
     sandbox.
 - **Code execution.** The sandbox runs as a non-root user, with every Linux capability stripped
   away. No file system privilege escalation is possible. A seccomp filter also blocks the dangerous calls
   that a program can make to the Linux kernel, such as loading kernel modules or rebooting the
   machine, which are the usual ways out of a container. It runs only the
   platform's own code, and extensions from the signed extension registry, whose code it checks
   against its sha256 before loading it. Lastly, every call is subject to a short timeout.

See :doc:`../smarter-platform/system-administration/security/application`.

.. [#mariadb] For SQL plugins whose database is hosted on the same server as Smarter's, such as
   Stackademy's. However, the sandbox is strictly **unable** to access Smarter's own application database.

Plugins are fundamentally more feature rich than traditional :doc:`LLM function tools <llmtool/how-tools-work>`. An LLMTool Plugin manifest
defines not only what proprietary data is being made available to the LLM, but also the LLM prompt specification itself
(which provider, model, temperature, etc.), and most importantly, the criteria which
the tool should be presented to the LLM.

.. important::

  Imagine a use case in which you have hundreds or
  thousands of tools. It would be impractical (and exceedlingly expensive) to present all of those tools
  to the LLM for every prompt. Instead, LLMTool Plugins allow you to define:

  - **Selector**: CSS-like logic that defines when the tool should be made available to the LLM. That is, when it
    should be included in the prompt as an available tool. Remember that LLM APIs charge by token, and including
    tools in a prompt request increases the token count. Therefore, it behooves one to be judicious about which tools
    are made available to the LLM for any given prompt.
  - **Prompt**: The prompt specification that defines which LLM provider, the model, temperature, and other
    parameters to use when invoking the tool. You can even modify, or completely redefine the system prompt used
    when invoking the tool.
  - **Data**: The structured data that is made available to the LLM when the tool is invoked. This
    is further defined by the plugin type (static data, SQL, or API). In the example below of a Static Plugin, the first level
    of data keys defines the enumerations list that is presented to the tool. In the example below, the keys translate to: 'platform provider', 'about', and 'links'.


**Live Demo**

.. raw:: html

   <div style="text-align: center;">
     <video src="https://cdn.smarter.sh/videos/read-the-docs2.mp4"
            autoplay loop muted playsinline
            style="width: 100%; height: auto; display: block; margin: 0; border-radius: 0;">
       Sorry, your browser doesn't support embedded videos.
     </video>
     <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;">
       <em>Smarter Prompt Engineering Workbench Demo</em>
     </div>
   </div>
   <br/>

.. seealso::

    - :doc:`Smarter API Manifest (SAM) <../smarter-framework/smarter-api>`
    - :doc:`Smarter LLMClient <../smarter-resources/smarter-llmclient>`
    - :doc:`Smarter CLI <../smarter-framework/smarter-cli>`
    - :doc:`Smarter Chat <../smarter-framework/smarter-chat>`

Usage
-----

.. code-block:: yaml

  apiVersion: smarter.sh/v1
  kind: LLMClient
  metadata:
    name: stackademy_sql
    description: Stackademy University course catalogue inquiries using the Stackademy SQL plugin.
    version: 1.0.0
  spec:
    config:
      prompt:
        provider: openai
        defaultModel: gpt-4-turbo
        defaultSystemRole: You are a helpful assistant.
    plugins:
      - stackademy_sql

Example Manifest
-----------------------

.. code-block:: yaml
   :caption: Example SQL Plugin Manifest

   apiVersion: smarter.sh/v1
   kind: SqlPlugin
   metadata:
     description: Online course catalogue inquiries for fictional Stackademy University that only offers computer science degrees programs.
     name: stackademy_sql
     pluginClass: sql
     version: 0.1.0
     tags:
       - db
       - sql
       - database
     annotations:
       - smarter.sh/stackademy-sql/display-name: Stackademy SQL
       - smarter.sh/stackademy-sql/icon: https://example.com/stackademy-sql-icon.png
       - smarter.sh/stackademy-sql/documentation-url: https://docs.stackademy.com/sql
       - smarter.sh/stackademy-sql/contact-email: no-reply@example.com
   spec:
     selector:
       directive: always
     prompt:
       provider: openai
       systemRole: >
         You are a helpful student advisor at the fictional Stackademy University that only offers computer science
         degrees programs. Whenever possible you should defer to the tool calls provided for additional information
         about the courses offered by Stackademy University. Questions unrelated to the courses or Stackademy University
         should be answered with "I am sorry, but I can only provide information about the courses offered by Stackademy University."
       model: gpt-6-luna
       temperature: 1.0
       maxTokens: 2048
     connection: stackademy_catalog_db
     sqlData:
       limit: 10
       sqlQuery: SELECT c.course_code, c.course_name, c.description, c.cost, prerequisite.course_code AS prerequisite_course_code, prerequisite.course_name AS prerequisite_course_name
         FROM courses c
         LEFT JOIN courses prerequisite ON c.prerequisite_id = prerequisite.course_id
         WHERE ((c.description LIKE CONCAT('%', {description}, '%')) OR ({description} IS NULL))
           AND (c.cost <= {max_cost} OR {max_cost} IS NULL)
         ORDER BY c.prerequisite_id;
       parameters:
       - description: the maximum cost that a student is willing to pay for a course.
         enum: null
         name: max_cost
         required: false
         type: number
       - description: areas of specialization for courses in the catalogue.
         enum:
         - AI
         - mobile
         - web
         - database
         - network
         - neural networks
         name: description
         required: false
         type: string
       testValues:
       - name: description
         value: AI
       - name: max_cost
         value: 500

From `src/frontoffice/plugins/sql/stackademy-sql.yaml <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/plugins/sql/stackademy-sql.yaml>`__ in the :doc:`Stackademy example project </smarter-framework/smarter-manifests/stackademy>`.

Usage Reports
-------------

A plugin, and an Extension, report their calls over time: how often an LLM called the tool, in which prompts, by
whom, with which API key, from which LLMClient, and the tokens and cost of the LLM calls that called it. Its history
lists the prompts that called it, newest first, and the summary lists every plugin, or every Extension, that the user
may read, unused ones too. See :doc:`/smarter-platform/system-administration/costs-and-auditing/usage-reports`.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   llmtool/api
   llmtool/actions
   llmtool/agents
   llmtool/media
   llmtool/approvals
   llmtool/caching
   llmtool/const
   llmtool/end-user
   llmtool/how-it-works
   llmtool/how-tools-work
   llmtool/resource-types
   llmtool/management
   llmtool/models
   llmtool/manifests
   llmtool/serializers
   llmtool/nlp
   llmtool/signals
   llmtool/receivers
   llmtool/reports
   llmtool/runner
   llmtool/tasks
   llmtool/toolkit
   llmtool/views
