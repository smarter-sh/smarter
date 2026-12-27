Smarter App Builder
===================

**Smarter App Builder** designs an AI application with you, in a conversation, and then creates it. It is a page of the web
console, and it needs no knowledge of programming or of Smarter.

- **What you give it**: a description of what you need, in your own words, and any files that explain it, such as a price
  list, a screenshot or a spreadsheet.
- **What you get**: a design document in plain language, the app's
  :doc:`manifests </smarter-framework/smarter-manifests>`, which Smarter checks as they are saved, and, once you agree, a
  working assistant with a link to try it.
- **What it remembers**: your requirements, each decision with its reason, and the questions that are still open.

Nothing is created on the platform until you agree to it.

Overview
--------

**Smarter App Builder** is an assistant in the web console that designs an AI application with you. You say what you
need in your own words, as you would to a consultant, and it asks about the things that decide whether the app will
work: who will use it, what they will ask, which information it needs and where that is kept, and what it must never
do. It explains each choice with its advantages and drawbacks, recommends one, and leaves the decision to you.

.. image:: /_static/resources/app-builder.svg
   :alt: The person: Our clinic misses calls at night. The assistant: An assistant can answer them. Which ones need a
         person? The person: Only the emergencies. The assistant: Then I recommend that it sends those to your vet on
         call. What comes of the conversation: A design that you can read: What the app does, for whom, and why
         (Design.md); The manifests, written for you: Checked by Smarter as they are saved (LLMClient  Guardrail); An
         assistant that works: Created when you agree, and ready to try (Apply). App Builder asks, advises and
         writes. You decide.
   :width: 100%
   :class: img-bottom-margin

It is written for people who know their own field very well and have never needed to know Smarter's. A veterinarian
can design an assistant that answers pet owners after hours, and a registrar one that explains the admission rules,
without having read a page about :doc:`manifests </smarter-framework/smarter-manifests>`. App Builder has read them: it
searches this documentation and the manifests' JSON Schemas while it works, so what it proposes is what Smarter can do.

Designing an App
----------------

Open **App Builder**, at the top of the web console's sidebar. It opens the app that you worked on last, and the first
time a short tour explains how it works, which the **Tour** button brings back. The page is arranged like a code editor,
because an app is a folder of files:

- **The conversation**, on the right, is where the work happens. Each of App Builder's steps is listed with what went
  into it and what came out. The microphone writes down what you say, for you to correct before you send it. The plus
  attaches files, and so do pasting and dropping them on the conversation: a price list, a contract, a screenshot of the
  tool that you use today, a spreadsheet, a database script or some code. App Builder works out what each one tells it
  about your app, so an example often explains more than a description.
- **The files**, on the left, are everything that the app consists of. You never have to open them, but nothing is hidden.
- **The file that you are reading** is in the middle. ``Design.md``, the app's design document, opens there as soon as
  App Builder has written it. It says in plain language what the app is for, who uses it, how it works, what information
  it uses, its limits, and the questions that are still open, and App Builder changes it as you decide things.

The icons at the left edge switch between the files, your **requirements and decisions**, each with its reason, and, once
the app needs any, its **passwords and keys**. When you change your mind about a decision, the old one is withdrawn.
Below them are App Builder's own notes: ideas that aren't settled, questions to come back to, options that it rejected and
why, and what it learned from your files. It reads them before each answer, so it doesn't work the same thing out twice, nor ask
you again. They are private to you, and aren't part of the app's repository. Drag
the gaps between the windows to resize them.

When the design is agreed, App Builder writes the app's manifests, and Smarter checks each one as it is saved. With your
permission it then applies them to the platform, and gives you the link of the assistant to try. **Apply**, the green
button at the top of the page, does the same whenever you want it: it lists what will be created or changed, applies it once you
agree, and says what became of each part. The number on it says how many parts wait to be applied.

App Builder searches the web when that makes its advice better, e.g. to read your organization's website, or the documentation
of a service that the app will use, and links to what it read. It also draws: the design has a picture of how the app's
parts connect, and you can ask for a drawing of anything else, such as a conversation's steps or a database's tables.

App Builder names the app once it knows what the app is for, and you can rename it at any time.

The App's Architecture
~~~~~~~~~~~~~~~~~~~~~~

Beside ``Design.md``, in the ``docs`` folder, ``ARCHITECTURE.svg`` draws what the app is built from. Each resource is
beneath the one that uses it: an LLMClient, then its Provider, its Guardrails, its tools, and the Secrets and Connections
that those need. Smarter draws the picture again whenever a manifest changes, so it always agrees with them, and anyone
who reads the app's repository on GitHub sees it there.

Opened in App Builder, the same file is a live diagram, with what the platform has of each resource now:

- **Planned**: its manifest is written, and hasn't been applied.
- **Applied**: the platform has it as its manifest says.
- **Changed**: its manifest changed since it was applied. Apply it again to bring the platform up to date.
- **Left over**: its manifest was deleted, and the resource is still on the platform.
- **Not found**: something in the app names it, and the platform has no such resource that you can use.

The diagram also shows what Smarter makes for the app. Beneath a deployed LLMClient are its DNS record, its TLS
certificate and its Kubernetes ingress, so you can follow a deployment, which takes a few minutes. Beneath a
:doc:`Database </smarter-resources/smarter-database>` or a :doc:`FileStore </smarter-resources/smarter-file-store>` is the
storage that holds its data, and how full it is. Choose a resource to open its manifest page.

App Builder's Team
~~~~~~~~~~~~~~~~~~

App Builder makes a small change itself, while you watch. For a large job, such as writing every manifest of a new app, it calls
in a team that works in the background: a planner, who divides the work into steps, a writer for the manifests, a researcher who
reads documentation, and a reviewer who checks the result against the design. The plan is shown above the message box, with who
does each step, how far it is, and what they are doing at the moment.

The conversation says who begins what, e.g. *App Builder Researcher is reading the weather api's documentation*.
You can go on talking to App Builder meanwhile, or close the page and come back. When the team needs an answer that only you
have, App Builder asks you in the conversation. When it has finished, App Builder tells you what was made, what wasn't, and why.
**Stop the team** ends the work at any time, and what it has written so far stays.

The team only writes the app's files. Applying them to the platform, and running a command in your folder, need your agreement,
so App Builder does those itself, with you.

Git and GitHub
~~~~~~~~~~~~~~

An app is a git repository. Git remembers every version of its files, and GitHub keeps a copy online, where colleagues can
work on it with you. Creating a repository on GitHub and setting it up is part of making an app, and you do it yourself:
the git icon at the left edge of the page opens a guide of four steps. If you have made no other app in the last 90 days,
the guide opens by itself, and App Builder explains git in the conversation too. Otherwise it leaves the subject alone
until you ask.

A Folder on Your Computer
~~~~~~~~~~~~~~~~~~~~~~~~~

An app is safe on the platform without any copy of it. Connect a folder when you want its files on your own computer too, to
open them in your own programs, keep them in git, or have App Builder run the app's checks. **Connect a folder**, the blue
button at the top of the page, opens a guide for macOS and Windows that assumes no experience with a terminal. It takes you
through six steps, each with a command to copy and what you see when it worked:

1. Open a terminal: Terminal on a Mac, PowerShell on Windows.
2. Install Homebrew or Chocolatey, the program that installs the others, unless you have it.
3. Install the :doc:`smarter cli </smarter-framework/smarter-cli>`, and git with it.
4. Create an :doc:`API key </smarter-platform/system-administration/accounts-and-access/api-keys>` in the guide itself, and save it
   with the command that appears with it.
5. Check it, with ``smarter whoami``.
6. Connect the folder:

   .. code-block:: console

      smarter app connect vaccine-assistant --project rMTAwx

The first five are needed once on each computer. The last command creates the folder with the app's files and a git repository, and
runs until you press Ctrl-C or close its window. Until then the two stay the same: what App Builder writes appears in the folder,
and what you change there reaches App Builder. If a file changed on both sides while the folder wasn't connected, both versions are
kept, and App Builder asks you which one to use.

Then **Commit**, **Push** and **Pull** work, with the name and the GitHub account that git has on your computer. The bar at the
bottom shows the branch, and how much is left to commit, push and pull.

If you work in VS Code, the :doc:`Smarter extension </smarter-framework/vs-code-extension>` puts the conversation in its
sidebar and connects the folder for you, without a terminal.

Your computer decides what App Builder may do there. The rules are in the folder's ``.claude/settings.local.json``, the file that
Claude Code reads too, and only you change them:

- A command that a rule **allows** runs at once, such as ``git status``.
- A command that a rule **denies** never runs, even if you agree to it in the conversation.
- App Builder asks you about every other command, and shows it to you first. **Always allow** adds a rule for exactly that command.

.. rubric:: What the cli connects to, and what it sends

A web page can't open the files on your computer, because the browser keeps it away from them. The smarter cli is App Builder's
helper on your side of that wall, as the AWS CLI is for Amazon Web Services: a program that lets your own computer work with your
account. It is also how power users work with Smarter, because what you manage in the web console you can manage with it too.

It calls one address, your Smarter platform's, over HTTPS. It always makes the call itself, so it opens no port, and nothing can connect
to it from outside. While the folder is connected, it sends the folder's text files, git's state there, the names of the folder and the
computer, and the results of the commands that you allow. Smarter keeps the files with the app, and what App Builder reads of
them goes to its LLM's provider, as the conversation does. Files that git ignores aren't sent. It works only while its window is open,
which lists each file that it changes and each command that it runs. Its `source code <https://github.com/smarter-sh/smarter-cli>`__ is open.

Whatever the rules say, App Builder doesn't touch files outside the folder, git's own files, ``.env`` or the rules. A command that you
agree to has the same rights on your computer as you do, so read it before you allow it.

Coming Back to an App
~~~~~~~~~~~~~~~~~~~~~

An app's conversation never ends. Come back next month, say what should change, and App Builder reads the design, the
requirements, the decisions and its notes before it answers, and can search everything that was said before.

**All apps** lists your apps, with how far each one is and when you last worked on it. You can also ask for one in the
conversation, without its name: "the fruit farm one, from last month" is enough for App Builder to offer the apps that
you may mean.

**Forget** deletes the app's conversation for good, with App Builder's notes, and starts a new one. The app's files, design, requirements and decisions
stay. **Delete** removes the app with everything in it. Neither one undoes what was applied to the platform.

Taking an App Out of Smarter
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Your app and its data are yours, and **Deboard** hands them over, in three steps:

1. **Your files on GitHub.** It tells you what GitHub doesn't have yet: files that aren't committed, commits that aren't
   pushed, a folder that isn't linked to a repository. GitHub also has your app's history, which the download doesn't.
2. **One download.** Smarter prepares a zip file with every file of the app's repository, a complete SQL dump of each
   :doc:`Database </smarter-resources/smarter-database>` that the app has, and every file of each
   :doc:`FileStore </smarter-resources/smarter-file-store>`. It compares the app's files with the platform on the way, and
   lists what somebody changed or deleted since the app was applied, e.g. in the web console. A README in the file repeats the
   list, names the Secrets that the app needs, and says how to load the data elsewhere. The values of the Secrets stay in
   Smarter. The link works for an hour, and the file is deleted after a day.
3. **Removing the app.** Once you have downloaded it, you may delete everything that the app made on the platform. Smarter deletes
   each resource after those that use it, as ``smarter delete`` does, and keeps one that something else uses, and tells you what
   uses it. A final backup of the databases and files is kept for 30 days. The Secrets that you entered stay, and so does the
   app's page, from which you can apply it again.

What your app saves after the download was made isn't in it, so stop using the app first, or prepare the download again just
before you remove it.

.. note::

   Never write a password or an API key in the conversation. App Builder's LLMClient has
   :doc:`guardrails </smarter-resources/smarter-guardrail>` that redact the ones they recognize, but the right place for
   one is a :doc:`Secret </smarter-resources/smarter-secret>`.

Who Can See an App
------------------

An app and its conversation are private: they are shown to you, and to nobody else who uses the web console, the
administrators of your account included. The platform's operator, who runs its database and its
:doc:`journal </smarter-platform/system-administration/costs-and-auditing>`, can read what the platform stores, as with any other service.
Forgetting a conversation, or deleting its app, removes it from the web console for good. The journal's
entries of its prompts stay for as long as the operator keeps the journal.

Each message is a prompt to an LLM, and like every other prompt in the web console it is charged to the signed-in user,
under the same :doc:`budgets </smarter-resources/smarter-budget>`. So is each step of App Builder's team.

Settings
--------

The platform's operator turns App Builder on or off, and chooses its LLM. A more capable model asks better questions and
writes better designs, and costs the people who use it more. The title of the conversation shows which one answers: the Provider,
its owner in parentheses, and the model. Click it to change them. Somebody who may change App Builder's LLMClient, i.e. its owner, a staff
user of the owner's account or a superuser, is walked through it. Everybody else, such as a student, is told whom to ask:
``SMARTER_PLATFORM_BRANDING_PRIMARY_CONTACT``, ``SMARTER_PLATFORM_BRANDING_SUPPORT_EMAIL`` and ``SMARTER_PLATFORM_BRANDING_CONTACT_URL``.

.. list-table::
   :header-rows: 1

   * - Environment variable
     - Default
     - Meaning
   * - ``SMARTER_APP_APPBUILDER_ENABLE``
     - ``true``
     - Whether the web console has App Builder.
   * - ``SMARTER_APP_APPBUILDER_PROVIDER``
     - ``openai``
     - The name of the :doc:`Provider </smarter-resources/smarter-provider>` of its LLM.
   * - ``SMARTER_APP_APPBUILDER_MODEL``
     - ``gpt-6-luna``
     - The provider's model.
   * - ``SMARTER_APP_APPBUILDER_PROJECT_MAX_AGE``
     - ``0``
     - Days to keep an app that nobody works on. ``0`` keeps every app.

App Builder is itself a Smarter application: an :doc:`LLMClient </smarter-resources/smarter-llmclient>` named
``smarter_app_builder``, an :doc:`MCPClient </smarter-resources/smarter-mcpclient>` for the documentation, a
:doc:`WebsearchPlugin </smarter-resources/smarter-llmtool>` and three Guardrails. Its team is an
:doc:`Orchestrator </smarter-resources/smarter-orchestrator>` named ``app_builder_team``, with an LLMClient for each member. ``manage.py initialize_platform`` applies their manifests. After you change the provider or the model,
apply them again:

.. code-block:: console

   python manage.py initialize_app_builder

App Builder searches the web with the Brave Search API, whose key is the Secret ``brave_search_api_key``. Until that Secret
exists, App Builder reads the web pages that you link to, and the same command adds the search once it does.

While an app is open, the page shows each change as it happens: a file that App Builder has just written lights up in the
list, and **Apply** marks each part as soon as it is on the platform. The server streams these events to the browser with
Server-Sent Events. If a proxy in front of the platform holds the stream back, the page reads the app every few seconds instead.

Programs work with App Builder through its API, ``/api/v1/app-builder/``, with an API key. It lists and creates apps, reads
their files and their progress, saves the Secrets that they need, applies their manifests, and streams their events. The
conversation itself uses the :doc:`chat API </smarter-framework/smarter-api/chat>`. As in the web console, an app is private to
the person who made it. The :doc:`API contract </smarter-framework/smarter-api/api-contract>` describes every operation.

See :doc:`ADR-052: App Builder </adr/052-app-builder>` for the reasons behind its design, and
:doc:`ADR-055: Live Events </adr/055-live-events>` for how the page follows an app.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   smarter-app-builder/models
   smarter-app-builder/architecture
   smarter-app-builder/assistant
   smarter-app-builder/public-api
   smarter-app-builder/api
   smarter-app-builder/folder
   smarter-app-builder/tasks
   smarter-app-builder/signals
   smarter-app-builder/deboard
   smarter-app-builder/management
