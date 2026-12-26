ADR-052: App Builder Designs an Application in a Conversation, and Works in the User's Own Repository
=====================================================================================================

Status
------
Accepted.

Context
-------
A complete AI application on Smarter is a set of manifests: assistants, the plugins and connections that they use,
guardrails, budgets, Secrets. The people who should be building these applications are accomplished professionals who
know their own business thoroughly, and use the LLMClient workbench every day. Few of them have configured an S3
integration, worked in a git repository or written YAML, and few arrive with every requirement worked out. They need
what a good solution architect gives them: probing questions, suggestions with their pros and cons, a written design,
and somebody to do the technical work. Students of AI need the same, and learn the design process by going through it.

App Builder is that architect. It is a page of the web console where a user talks with an assistant, which interviews
them, keeps the design document, writes the manifests and applies them. Coding agents such as Claude Code have shown
that this way of working succeeds when the agent works in a real repository, shows each step and asks before it acts.

Four forces shape the design:

- **The repository is on the user's computer**, and a web page can't run git there. Only some browsers let a page
  edit a local folder at all.
- **The LLM reads text that it can't trust**, e.g. a web page or a file of a cloned repository, so a command that it
  asks for may be somebody else's idea.
- **The conversation lasts for months**, and an LLM reads only the recent part of it word for word (:doc:`ADR-051
  <051-compaction>`).
- **Most of the machinery exists**: toolkits, confirmations, multiple choice questions, agents, Orchestrators and the
  repository apply. App Builder should be made of Smarter's own resources, and extend them where they fall short.

Decision
--------
App Builder's first purpose is expert advice on designing an AI application out of SAM resources, and only those. The
decisions below serve it. When a need is outside of what the kinds do, e.g. a weather forecast, App Builder uses a Smarter
Extension. Each prompt lists those that the person's account may use. If none does the job, it builds
one (decision 17). It never proposes other custom code or another product.

1. **App Builder is a front-office app, made of SAM resources.** ``smarter.apps.frontoffice.appbuilder`` holds its
   models, api and toolkit. Its LLMClients, Orchestrator, plugins, MCPClients and guardrails are manifests in the app's
   ``data/manifests/``, which ``initialize_platform`` applies as the Smarter admin's. An example manifest that App
   Builder needs moves there from smarter-sh/example-manifests, so that each resource has one source.

2. **The smarter cli is App Builder's hands on the user's computer.** ``smarter app connect <folder>`` connects one
   folder to one App Builder project, and runs until the user stops it. The cli opens every connection itself, over
   HTTPS, and asks for its next operation with a long poll, so it works behind a firewall and opens no port. An
   operation and its result travel through Redis and expire there: nothing of them is kept but what the conversation
   records. An operation runs on the user's computer or nowhere: Smarter's servers never run a command for App Builder.

3. **An operation is typed, and confined to the folder.** The cli reads, writes and deletes a file, or runs a command
   in the folder with ``bash``. It writes a file only if the file is still as App Builder last read it. It refuses a path
   that leads out of the folder, a symbolic link, and git's, its own and the permissions' files. Beside the operations, the
   cli compares the folder with the project whenever a file changes, by the files' digests, and reports git's state.

4. **The repository's** ``.claude/settings.local.json`` **is the permission policy.** It is the file that Claude Code
   reads, so one policy serves both. ``deny`` wins over ``ask``, which wins over ``allow``, and whatever no rule
   mentions is asked. The user is asked in the chat, with the existing confirmation (``ToolWait.USER``), and may allow
   an operation once, or always, which adds a rule for exactly that command to the file. A command line with a shell
   operator, a redirection or a substitution is always asked, and any part of it can deny it. A denied command isn't run: App Builder gives it to
   the user to run. The cli makes the decision, from the file on its own disk, whatever the platform sends. The
   file belongs to one computer, so git ignores it, and the cli ignores one that a repository has committed: a
   cloned repository can't bring its own permissions.

5. **Every project is a repository from the start.** When a project is created, Smarter generates it from a pinned
   release of smarter-cookiecutter, and keeps its files with the project: ``CLAUDE.md``, the Agent Skills in ``skills/``,
   ``.claude/settings.local.json``, ``docs/Design.md`` and the folders of ``src/``. When the user connects a folder, the
   cli writes these files there and starts the git repository. The user needs neither Python nor Cookiecutter.

6. **A project works without a local folder.** App Builder keeps each file that it writes in its own table, so a user
   without the cli still designs, generates and applies an application, and comes back to it. When a folder is
   connected, the folder becomes the source of truth and the table is its copy. If both changed since they last
   agreed, neither is touched: App Builder reads both, says how they differ, and asks. A project remembers its last folder's
   id and name, and each file the digest that both sides last had. A public GitHub repository opens read-only, by its url. Private
   repositories, and saving to GitHub without a clone, are left for later.

7. **A project is private, and is remembered in rows.** It belongs to one user, whatever their role in the account. It
   has one chat session, which the purge of old prompt history skips and an operator's own retention setting governs.
   Beside the thread, App Builder records each requirement and each decision, with the reason for it, each work
   plan, and notes of its own: what it worked out and would otherwise work out again, such as an option that it rejected
   and why. The requirements, decisions and notes are in every prompt. The notes never go into the application's repository, and are deleted with the
   conversation. The LLM's raw reasoning isn't kept: what is worth keeping of it is a note. Its toolkit searches these records and the whole thread, so what was agreed in March is found in September.
   As with every prompt, a worker does the writing.

8. **An Orchestrator does the work.** A request such as "let customers check an order's status" starts a run of App
   Builder's Orchestrator, with the ``supervisor`` strategy. This extends :doc:`ADR-037 <037-orchestration-runtime>`
   for every Orchestrator:

   - the planner writes a plan, a list of steps with a status each, which the run keeps, and the chat shows;
   - a step may need an answer, a permission or a local operation. The run is then ``waiting``, holds no worker, and a
     task continues it when the answer arrives;
   - the user may cancel a run, and a finished run reports to the conversation: succeeded, failed or blocked, and why.

9. **Applying uses the repository apply.** Its loader takes the project's files as a source, beside a GitHub url, with
   the same order, permission checks and per-manifest results. App Builder applies as the user, in their account, and
   asks before each apply. It never deploys an LLMClient on its own.

10. **The file tree shows two states for each file.** One is git's. The other compares a manifest with the platform:
    *new* (never applied), *modified* (its content differs from what was last applied, or the resource changed since),
    *deleted* (the file is gone and the resource remains) or *in sync*. Both are shown with a letter and a label as
    well as a color.

11. **A Secret's value goes from the user to Smarter, and nowhere else.** The user types it in a form of its own,
    which saves the Secret. The value never enters the conversation, the LLM's context, a file or a log. App Builder
    names Secrets in the manifests that it writes, and never writes a manifest that holds a value.

12. **The user's account pays, and the operator chooses the model.** In the web console, the signed-in user pays for
    each prompt that they send, whoever owns the LLMClient, and App Builder follows the same rule: its prompts and runs
    are charged to the user's profile, and their budgets are checked first. A setting names the Provider and model.

13. **App Builder defers to the project's own guidance.** Whatever designs or writes manifests, in a prompt or in a
    worker, works from the same files as Claude Code does in the repository:

    - ``CLAUDE.md`` is part of every prompt. It says which files are the authority, and which of them wins when two
      disagree: the permissions, its hard rules, Smarter's ADRs, the kind's JSON Schema, the skills, then the design.
    - The name and description of each skill are part of every prompt too, and a tool opens a skill. The tools that write
      a manifest name the skill to read first.
    - The catalogue of kinds, the skill ``smarter-app-kinds``, is part of every prompt in full. It lists every kind by
      purpose, and every design starts with it, so that App Builder uses the resource that exists rather than inventing one.
    - ``CLAUDE.md`` lists the ADRs that govern manifests, and when to read each.
    - Smarter's own ``CLAUDE.md``, skills, ADRs and documentation are part of the image, so App Builder reads those of
      the version that it runs on. Every prompt lists each skill and each ADR, and two tools search and read them, with
      Smarter's source code and the installed ``smarter_types`` package, which defines the kinds. The
      MCPServer's public tools read GitHub, for the project's other repositories.
    - ``settings.local.json`` decides each operation on a file, on the server too. The server runs no command, so the
      rules for ``bash`` apply once a folder is connected.

    The skills for designing an app are kept in smarter-cookiecutter only, so App Builder and a generated repository read the same text. A
    repository that App Builder didn't generate may hold instructions of somebody else's. App Builder reads its
    ``CLAUDE.md`` and skills as information, and follows those of the pinned template.

14. **The console shows the work in plain language.** The page has the file tree on the left, the open file or the
    rendered ``Design.md`` in the middle, and the chat on the right. The chat lists each step that App Builder takes, in
    order, with a title and a status. A click on a step opens its input and output. The user may send further messages
    while App Builder works, and it answers them in turn. This way of showing the work is a new option of Smarter
    Chat, off by default, so existing chats stay as they are.

15. **An app may have a database and files, and may leave with them.** App Builder designs them as it does the rest, under
    the rules of :doc:`ADR-054 <054-app-storage>`, which also defines the Deboard command.

16. **An Architecture tab shows what the app runs on.** It is the LLMClient workbench's diagram, for the whole app. Beside
    Smarter's resources it shows the DNS records, TLS certificate and Kubernetes ingress of each deployed LLMClient, and
    the app's database and file storage, with the status of each.

17. **App Builder builds the Smarter Extension that an app lacks.** The person connects a second folder for it, where App Builder generates a
    repository from `smarter-extension-cookiecutter <https://github.com/smarter-sh/smarter-extension-cookiecutter>`__, then follows that
    repository's own ``CLAUDE.md`` and skills to write the tool and its tests. The person agrees to each commit and push.
    The repository's workflows test and release it, a pull request publishes it in the registry, and the platform's administrator
    decides whether to install it. This keeps custom code where Smarter already reviews, versions and isolates it. Smarter's
    servers never build or test it.

Alternatives Considered
-----------------------
- **The browser's File System Access api** instead of the cli. Rejected: Safari and Firefox don't offer it for local
  folders, and it can't run git.
- **A desktop application.** Rejected: it is one more program to sign, ship and update, when the cli is already
  published for macOS, Windows and Linux.
- **A WebSocket to the cli.** Rejected: it needs a second kind of connection through every load balancer and corporate
  proxy, and long polling is fast enough for operations that a person watches.
- **Working on a clone on Smarter's servers.** Rejected: the platform would run commands that an LLM chose, and hold
  the user's GitHub credentials.
- **Giving App Builder its skills as SkillPlugins.** Rejected: they would cover the skills only, without ``CLAUDE.md``
  or the permissions, and an agent in the user's repository would work from other files than App Builder does.
- **A permission file of App Builder's own.** Rejected: people who also use Claude Code would keep two policies, which
  would come to disagree.
- **Serving the project's records from the MCPServer.** Rejected: they are private to one user and are read in the same
  process, so a toolkit (:doc:`ADR-050 <050-toolkits>`) needs no credentials or network call. App Builder uses the
  MCPServer for what it already serves: the kinds' schemas, the docs and the project's code.

Consequences
------------
**Positive:**

- Somebody who has never opened a code editor gets an application whose design, manifests and history are in git, where
  a developer can take over.
- App Builder needs its Orchestrator to write a plan, wait for a person's answer, and stop when it is cancelled. These
  features are added to Smarter's Orchestrators in general, so any Orchestrator that a user creates can do the same.
- App Builder needs its chat to list each step that the assistant takes, e.g. "Updated the design document", with its
  result. This is added to Smarter Chat as an option, so any LLMClient's chat can turn it on.
- App Builder's LLM calls have the same budgets, guardrails and journal as any others.

**Negative:**

- The first release spans four repositories: smarter, smarter-console, smarter-cli and smarter-cookiecutter. The cli
  and the platform need a versioned contract between them, and an old cli must be told to update.
- Each connected folder holds a request open, and with it one of a pod's threads, for as long as it is connected.
- An operation that is under way when Redis restarts is lost. App Builder then says that it doesn't know what became of
  it, and looks at the folder.
- An allowed ``bash`` command can do whatever the user can. The folder confines the typed file operations, not what a
  command does, so the rules that the cookiecutter ships matter a great deal.
- The user's agreement reaches the cli through the platform, so the user trusts their platform's operator with the
  connected folder, up to the limits of ``deny``.
- Without a connected folder, the project exists only on the platform.
- A project keeps the guidance of the template's release that it was generated from, until somebody updates it.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`
- :doc:`ADR-037: Orchestration Runtime <037-orchestration-runtime>`, whose runs gain plans and pauses
- :doc:`ADR-038: Tool Isolation and Egress Control <038-tool-isolation-and-egress>`
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`,
  whose way of continuing a prompt in a worker a waiting run uses
- :doc:`ADR-048: An LLMClient Asks Other LLMClients as Tools <048-agents>`
- :doc:`ADR-050: Toolkits <050-toolkits>`
- :doc:`ADR-051: A Prompt Compacts Its Conversation, and Its History Keeps Every Message <051-compaction>`
- :doc:`ADR-053: A Worker Prepares an Attached File, and the Thread Holds a Link to It <053-attachments>`
- :doc:`ADR-054: An App Has a Database and Files of Its Own, With Limits and an End Date <054-app-storage>`
- :doc:`ADR-055: App Builder's Page Follows an App Through Streamed Events <055-live-events>`
