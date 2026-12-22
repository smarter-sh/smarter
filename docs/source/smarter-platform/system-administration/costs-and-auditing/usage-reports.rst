Usage Reports
=============

Every resource that does work on a user's behalf reports its usage over time: how often it was used, by whom, with
which API key, how many LLM calls and tokens that took, and what it cost. Proxies and Providers have reports of their
own, with month-end emails: see :doc:`/smarter-resources/smarter-proxy` and :doc:`/smarter-resources/smarter-provider`.
The other resources' reports are read on demand, in the web console, and are not part of any scheduled
distribution:

- :doc:`LLMClients </smarter-resources/smarter-llmclient>`: the prompts that it answered, the LLM calls that they
  took, its guardrails' checks included, and the tools that it called;
- :doc:`Smarter API keys </smarter-resources/smarter-authtoken>`: every request sent with the key, whatever its
  command, and the LLM calls of its prompts;
- :doc:`Custom Domains </smarter-resources/smarter-custom-domain>`: the usage of the LLMClients and Proxies that
  are served on the domain, added up;
- :doc:`LLM tools </smarter-resources/smarter-llmtool>` (plugins), Extensions and
  :doc:`MCP Clients </smarter-resources/smarter-mcpclient>`: the tool's calls, the prompts that made them, and the
  LLMClient that sent them;
- :doc:`Vectorsearches </smarter-resources/smarter-vectorsearch>`, which an LLM calls as a tool too, and
  :doc:`Vectorstores </smarter-resources/smarter-vectorstore>`: the calls of the Vectorsearches that search the store.

Each resource's reports are on its **Reports** tab. All of them, the Providers', the Proxies' and the Smarter cli's
included, are also in one place: the web console's **Reports** page (``/dashboard/reports/``), the last item of the
sidebar's Workbench section. It shows every report as a card, with the question that it answers, in five sections:
Costs, Security, Applications and tools, People, and Health. Its search finds a report by what you want to know, e.g.
*slow* finds Latency. A chosen report has links to the others of its section. A kind of resource, e.g. LLMClients,
shows its summary first: every resource of the kind that you may read, with its usage. Choose a resource, by its name
in the summary or from the menu, to see its reports, the same as its tab. Providers and Proxies have no summary, and
show their names to choose from. The page's address names the choice, e.g. ``/dashboard/reports/?kind=llmclient&id=12``, so a report can be
linked to.

What they count
---------------

Nothing is recorded for the reports alone: they read what Smarter keeps anyway.

- **Requests** are the journal's entries (:doc:`smarter-journal`): one for each api request, which records who sent
  it, with which API key, to which resource, with which command, and its HTTP status. A request **fails** when its
  status is 400 or more. A tool's requests are the prompts that called it.
- **Calls**, their **tokens** and their **cost** are charges (:doc:`cost-accounting`): one for each LLM call, for each
  resource that the call used, or for a tool, one for each of its calls, with the tokens of the LLM call that called
  it. A guardrail's check, e.g. an LLM judge's, is an LLM call of its own, charged to the LLMClient that it guarded,
  and journaled as a request of the guardrail's. A call whose cost isn't known, e.g. an unpriced model, counts its
  tokens but no cost, and the reports count those calls as **unpriced**.

A request's charges carry the key of its journal entry, so a report can say who made each call, from which account,
with which key, through which Provider and model, and from which LLMClient, Proxy or guardrail.

A cli command that is sent to one resource, ``apply``, ``describe``, ``delete``, ``deploy``, ``undeploy`` or ``logs``,
names that resource in its entry too, so a resource's report also counts the commands that changed or read it, e.g.
an LLMClient's ``apply`` beside its ``prompt``, and a Custom Domain's report counts its own commands besides those of
its LLMClients and Proxies. Entries recorded before resources were named this way count only toward the reports that
read charges. A ``smarter prompt`` from the cli counts once, as the LLMClient's prompt, although it journals a request
of its own.

The reports
-----------

Each kind of resource has three reports:

- **Usage**: one resource's requests, errors, calls, tokens and cost per day, week, month or year, with the range's
  totals and its breakdowns. Which breakdowns a resource has depends on its kind: its users, API keys, accounts,
  models, Providers, sources (the LLMClient, Proxy or guardrail that made the call), tools, commands (e.g. ``prompt``
  or ``apply``) and failed requests by HTTP status. An API key's report has no breakdown by user, key or account,
  since a key has one owner, and a tool's has no breakdown by tool or command.
- **History**: one resource's requests one by one, newest first: when, who, with which API key, the command, the
  status, what it was sent to, and the model, calls, tokens and cost of its charges. It is read 50 at a time, up to
  200, and each page names the next one, so a resource with many thousands of requests opens as fast as one with
  ten. It can list only the requests that failed.
- **Summary**: every resource of the kind that the user may read, unused ones too, with each one's usage over the
  range and when it was last used.

Every table of a report has a totals row, so that its reader can check that it foots, and downloads with it as CSV.
A column's total is the report's own, e.g. the range's requests that the api counted, and the web console adds up the
column's rows beside it: a column whose rows add up to anything else is named under the table, with both figures,
rather than hidden. A table without totals of its own, e.g. a Top 10, totals its rows. A column of distinct counts
isn't added up, since its rows share what it counts: a user who sent requests on two days counts once in the range,
and a request that called two models, or that an LLMClient and its guardrail both made, appears in both rows of the
breakdown by model or by source. Their calls, tokens and cost foot; their requests and errors are the range's own.

Who sees what follows the account. A superuser sees everyone's usage, and the breakdown by account. An account's
administrators see every user and key of their own account. Other users see only their own requests. No account sees
another account's users or keys, and a resource that the user may not read is not found.

A request sent with a Smarter API key belongs to the key's account: the account it was created in, which is charged for
it. That matters for a user of several accounts, e.g. a company's IT staff who belong to each of its departments. The
breakdown by account counts each of their requests in its key's account, and an administrator of one department doesn't
see the requests that they sent with another department's key. A request without a key, or with a key that was deleted
since, counts in the user's first account, and is seen in each of their accounts.

Periods are UTC days, and weeks start on Monday. Without a ``start`` and an ``end``, a report's range is the last 30
days, 12 weeks, 12 months or 5 years, up to today, by its granularity; a summary's is the last 12 months.

The reports reach as far back as the journal does: its entries, and the charges of their requests, are kept for
``SMARTER_PLATFORM_JOURNAL_RETENTION_MONTHS`` months, 12 by default, then deleted together. A superuser's usage report,
without a user or API key filter, still counts the calls, tokens and cost of every charge that the resource ever had,
from the hourly aggregated charges that budgets read. Those older calls, and the calls made while the journal was off
(the ``ENABLE_JOURNAL`` switch), name no user, API key, account, Provider or source. Each breakdown lists them, with
the requests that it can't name for its own reasons (anonymous requests, requests without a key), as one row,
*(not attributed)*, so that every breakdown foots to the report's totals. A breakdown that a filter narrows, e.g. the
users of a report of one user, isn't meant to foot, and lists only what it found.

The web console api
-------------------

Each kind's reports are under its app's path in the web console api:

.. list-table::
   :header-rows: 1

   * - Kind
     - Summary
     - Usage and history
   * - LLMClient
     - ``/api/web/llmclient/reports/summary/``
     - ``/api/web/llmclient/reports/usage/<id>/``, ``.../history/<id>/``
   * - API key
     - ``/api/web/authtoken/reports/summary/``
     - ``/api/web/authtoken/reports/usage/<key id>/``, ``.../history/<key id>/``
   * - Custom Domain
     - ``/api/web/customdomain/reports/summary/``
     - ``/api/web/customdomain/reports/usage/<id>/``, ``.../history/<id>/``
   * - LLM tool (plugin)
     - ``/api/web/llmtool/reports/summary/``
     - ``/api/web/llmtool/reports/usage/<id>/``, ``.../history/<id>/``
   * - Extension
     - ``/api/web/llmtool/reports/extensions/summary/``
     - ``/api/web/llmtool/reports/extensions/usage/<slug>/``, ``.../history/<slug>/``
   * - MCP Client
     - ``/api/web/mcpclient/reports/summary/``
     - ``/api/web/mcpclient/reports/usage/<id>/``, ``.../history/<id>/``
   * - Vectorsearch
     - ``/api/web/vectorsearch/reports/summary/``
     - ``/api/web/vectorsearch/reports/usage/<id>/``, ``.../history/<id>/``
   * - Vectorstore
     - ``/api/web/vectorstore/reports/summary/``
     - ``/api/web/vectorstore/reports/usage/<id>/``, ``.../history/<id>/``

Their query strings, each field optional:

- usage: ``granularity`` (``day``, ``week``, ``month`` or ``year``), ``start`` and ``end`` (``YYYY-MM-DD``), ``user``
  (a user profile id) and ``apiKey`` (a key id, or ``none`` for requests sent without one);
- history: ``before`` (the previous page's ``nextCursor``), ``limit``, ``user``, ``apiKey`` and ``errorsOnly``;
- summary: ``granularity``, ``start`` and ``end``.

An invalid query is a 400, with the reason, and a resource that the user may not read is a 404. The answers' JSON
Schema is ``resource-usage.schema.json``, which ``make resource-usage-contract`` writes, and from which the web console
generates its types. How the reports are built is in :doc:`/smarter-framework/developer-reference/lib/reports`.

CLI activity
------------

The cli's own reports describe how the Smarter api is used, across every kind of resource, rather than one
resource's usage. They are read on demand too, on the web console's **CLI Activity** page (``/dashboard/cli-activity/``,
in the sidebar's Governance section), which every signed-in user may open:

- **Usage**: the cli requests per day, week, month or year, with each period's errors, users, new users and
  commands, the range's totals (requests, errors, users, API keys, accounts and anonymous requests), and its
  breakdowns: commands with their users, kinds of resource with their commands, users with when each first and last
  used the cli, API keys, accounts (for a superuser), failed requests by HTTP status, the commands that failed most,
  and the resources that the commands were sent to, with how many of their requests changed them. A user is new in
  the period of their first cli request ever, not of the range.
- **History**: the cli requests one by one, newest first, read like a resource's history, each with what it was sent
  to (the resource's kind, name and record locator) and its message, e.g. the error that it answered.

A cli request is a journal entry whose command is one of the cli's: ``apply``, ``delete``, ``deploy``, ``describe``,
``get``, ``logs``, ``undeploy``, ``whoami`` and the others that :doc:`/smarter-framework/smarter-cli` sends. A
``smarter prompt`` counts once. The web console reaches the same api, so its requests are counted as well. A deleted
resource keeps its record locator in the reports, but has no name.

.. list-table::
   :header-rows: 1

   * - Report
     - Path
     - Query string, each field optional
   * - Usage
     - ``/api/web/cli/reports/usage/``
     - ``granularity``, ``start``, ``end``, ``user``, ``apiKey``, ``command`` and ``thing`` (a kind, e.g. ``Secret``)
   * - History
     - ``/api/web/cli/reports/history/``
     - ``before``, ``limit``, ``user``, ``apiKey``, ``command``, ``thing``, ``resource`` (a record locator),
       ``errorsOnly`` and ``changesOnly`` (only ``apply``, ``delete``, ``deploy`` and ``undeploy``)

Who sees what follows the account, as for the resources' reports. Their JSON Schema is ``cli-usage.schema.json``,
which ``make cli-usage-contract`` writes. How they are built is in :doc:`/smarter-framework/smarter-api/code/reports`.

Guardrails
----------

The guardrail reports show what :doc:`Guardrails </smarter-resources/smarter-guardrail>` caught, where, and what still
needs a person's review. In the web console, they are the Guardrails subject of the Reports page, and the Reports tab of
each Guardrail in the Guardrails list. They read the events that Guardrails record:

- **Summary**: every Guardrail that the user may read, those that never triggered too, with its findings, errors,
  blocked, redacted and monitored events over a range of days, how many of its events await review, and when it last
  triggered. A deleted Guardrail keeps its row, by name.
- **Detail**: one Guardrail's events per day or week, and by outcome, stage, severity, and the LLMClient or Proxy that
  it screened. Each breakdown adds up to the totals.
- **Events**: the events one by one, newest first, read a page at a time and filtered by Guardrail, LLMClient, Proxy,
  category, outcome and review, each with its excerpt, and who reviewed it and when.
- **Review**: marks events as reviewed.

They count **findings**, not prompts: a Guardrail that finds two things in one prompt records two events. An
**error** is a time that a Guardrail failed to run, and it also counts as **blocked** if the Guardrail is
``failClosed``. Nothing is recorded of a prompt that passes, so the reports have no rate of prompts that triggered.

Events are kept for 90 days, so a range that starts earlier starts there instead. Flagged and escalated events are
kept until they are reviewed, and the number that await review counts all of them, whatever the range.

An event excerpts a prompt, so who sees it follows the LLMClient or Proxy whose prompt it was, not the Guardrail. A
superuser sees every event. An account's administrators see those of their account's LLMClients and Proxies, and of
the requests that their account sent to any Proxy. Other users see those of their own LLMClients and Proxies.
Only a superuser, or an administrator of the event's account, may mark it as reviewed: the owner of an LLMClient, e.g.
a student, sees its events but can't dismiss them. The excerpts appear on the page only, never in a printed report or a
CSV file.

.. list-table::
   :header-rows: 1

   * - Report
     - Path
     - Query string, each field optional
   * - Summary
     - ``/api/web/guardrail/reports/summary/``
     - ``start`` and ``end`` (``YYYY-MM-DD``), the last 30 days by default
   * - Detail
     - ``/api/web/guardrail/reports/detail/<id>/``
     - ``granularity`` (``day`` or ``week``), ``start`` and ``end``
   * - Events
     - ``/api/web/guardrail/reports/events/``
     - ``guardrail``, ``deletedGuardrail`` (a name), ``llmclient``, ``proxy``, ``category``, ``disposition``, ``review``
       (``awaiting`` or ``reviewed``), ``before`` (the previous page's ``nextCursor``) and ``limit``
   * - Review
     - ``POST /api/web/guardrail/reports/events/review/``
     - none; its JSON body is ``{"eventIds": [1, 2]}``, at most 200

Their JSON Schema is ``guardrail-reports.schema.json``, which ``make guardrail-reports-contract`` writes. How they are
built is in :doc:`/smarter-resources/guardrail/reports`.

Accounts and users
------------------

The Reports page also reports on people rather than resources, which is how an organization, or an instructor with a
class, sees who uses the platform and what it costs. Choose **Accounts** or **Users** in its People section:

- **Accounts**: one row per account, by company name, with when it was created, when it was last active, its number
  of users, and its requests, tokens and cost in one month, this month by default. Its last activity is the later of
  its last LLM call, at any time, and its users' last sign-in. The rows add up to the month's totals. Choose a company
  name to open that account's detail (``/dashboard/reports/?kind=accounts&id=<account id>``): its attributes (number,
  status, parent account, address, language, timezone and currency), its users, its LLMClients that aren't deployed,
  and its lifetime usage, as the dashboard shows them for one user; its usage by month over a range, the last 12
  months by default, as a chart and a table; how many of each kind of resource its users own; and their latest ten
  commands that change something or use tokens, as the dashboard's *Recent Activity* lists them. The activity comes
  from the journal, so it is empty while the journal isn't written.
- **Users**: the users, banded by account. Each band lists an account's users by username, with each one's name,
  whether they may sign in, when they last signed in, and their lifetime requests, tokens and cost, then the account's
  subtotals; the bands' subtotals add up to the totals at the bottom. Its CSV is one flat table, with each user's
  account, email, role and the day they joined. Choose a username to open that user's detail
  (``/dashboard/reports/?kind=users&id=<user profile id>``): who they are, their lifetime usage, their usage by month
  over a range, the last 12 months by default, as a chart and a table, and the resources that they own, of every
  kind, each with its own lifetime usage. A resource's usage is every call that used it, whoever made it, so the
  resources aren't added up.

Both have an **Account** filter, a text box that keeps the accounts whose company name contains what you type, and
suggests them as you type. A user's usage is their profile's charges, and an account's its own: every LLM call that
they made, from any LLMClient, Proxy or guardrail, journaled or not, the same figures that their budgets read. A user
with profiles in two accounts, e.g. a student enrolled in two courses, appears in both accounts' bands, with each
profile's own usage.

A superuser sees every account and user. An account's administrators see their own account and its users. Anyone else
sees only themselves in the user list, and no account in the summary or its detail, since an account's usage is
every one of its users'.

.. list-table::
   :header-rows: 1

   * - Report
     - Path
     - Query string, each field optional
   * - Account summary
     - ``/api/web/account/reports/account-summary/``
     - ``month`` (``YYYY-MM``) and ``account`` (a part of a company name)
   * - An account's detail
     - ``/api/web/account/reports/account/<account id>/``
     - ``start`` and ``end`` (``YYYY-MM-DD``); its first month is reported whole
   * - User list
     - ``/api/web/account/reports/users/``
     - ``account``
   * - A user's detail
     - ``/api/web/account/reports/user/<user profile id>/``
     - ``start`` and ``end`` (``YYYY-MM-DD``); its first month is reported whole
   * - The Account filter's suggestions
     - ``/api/web/account/reports/accounts/``
     - ``q``, the text typed so far

Their JSON Schema is ``account-reports.schema.json``, which ``make account-reports-contract`` writes. They are built
by :mod:`smarter.apps.core.account.reports.users` and :mod:`smarter.apps.backoffice.dashboard.reports.accounts`.

Class progress
--------------

An instructor needs to know what each student did, and above all who hasn't started. The class progress report reads
an account as a class, as :doc:`/smarter-instructor` suggests, with one row per student:

- **Class**: each student's status, when they last signed in, first sent a prompt and were last active, and, over a
  range of days, the days they were active, their prompts, the manifests that they applied, their failed requests and
  their cost, with the LLMClients that they own and have deployed. Students who haven't started come first. Its totals
  say how many students have started, sent a prompt, and built and deployed an LLMClient, and it counts the class's
  activity by day or week.
- **Student**: one student's milestones, from joining the account to deploying an LLMClient, with when each was
  reached; their activity by day or week; their failed requests by kind of resource, command and HTTP status; and the
  resources that they own. It never shows what they, or an LLM, wrote.

A student is **active** if they sent a request in the last 7 days, **inactive** if their last one was earlier, and
**not started** if they have done nothing, even if they signed in. Students are the account's users who may sign in and
don't administer it; its administrators can be included too. Failed requests are of two kinds: those **rejected** for
what they asked, e.g. an invalid manifest (an HTTP status of 400 to 499), and **platform errors**, which aren't the
student's mistake: a status of 500 or more, a spent budget (402), or too many requests (429).

The report reads the journal, the resources that students own now, and their charges, so:

- while the journal isn't written (the ``ENABLE_JOURNAL`` switch), nothing new is counted, and a student of whom nothing
  is recorded is **unknown** rather than not started. A range starts no earlier than the journal's retention allows;
- a request that nobody signed in for, e.g. a prompt to a deployed LLMClient, is nobody's;
- the journal records the user, not the account, so a student of two classes has the same requests in both. Their row
  says that they are in other accounts;
- an LLMClient that was deleted isn't counted, and one that was deployed from the web console has no known time of
  deployment.

A superuser sees every account, and can include the accounts under one, e.g. when each student or team has an account
of its own under the course's. An account's administrators see their own account only. A student sees only themselves.

.. list-table::
   :header-rows: 1

   * - Report
     - Path
     - Query string, each field optional
   * - Class
     - ``/api/web/account/reports/class-progress/``
     - ``account`` (an account id, the user's own by default), ``includeChildren``, ``includeAdministrators``,
       ``granularity`` (``day`` or ``week``), ``start`` and ``end`` (``YYYY-MM-DD``)
   * - Student
     - ``/api/web/account/reports/student-progress/<user profile id>/``
     - ``granularity``, ``start`` and ``end``

Their JSON Schema is part of ``account-reports.schema.json``. They are built by
:mod:`smarter.apps.backoffice.dashboard.reports.progress`.

Model costs
-----------

The **Model costs** subject compares the models of every Provider, the costliest first, and lists those that have no
LLM price, whose calls neither the reports nor a budget that limits cost can count in dollars. See
:doc:`/smarter-resources/provider/reports`.

Budgets
-------

The **Budgets** subject shows which :doc:`budgets </smarter-resources/smarter-budget>` were overrun, and how often. It
has one row per resource that a budget is attached to, with its spending against its limits now, whether it is
locked, when a limit was last reached, and its last 12 billing periods, each with its spending and whether that reached
the limit. Those that are over a limit now come first, then those that were overrun most often.

Smarter keeps no record of a budget's past limits or locks, so the history is worked out from the resource's charges:

- each past period is compared with the budget's limit as it is now. If the limit was raised since, a period that was
  over at the time may not be shown as such;
- an hourly budget's periods are this month's, since older charges are kept by day;
- spending from before the budget was attached to the resource isn't counted.

A superuser sees every budget. Anyone else sees the budgets that the console's **Budgets** page shows them: their own,
those of the resources that they own, and for an administrator, their account's, its users' and their resources'.

``GET /api/web/account/reports/budget-history/`` answers the report. It has no query string, and its JSON Schema is
part of ``account-reports.schema.json``. It is built by :mod:`smarter.apps.core.account.reports.budgets`.

Credentials
-----------

The **Credentials** subject lists every :doc:`Secret </smarter-resources/smarter-secret>` and
:doc:`Smarter API key </smarter-resources/smarter-authtoken>`, with its owner, when it was last used and when it expires,
so that an expired key is found before a user finds it, and one that nobody needs can be deleted. It never has a
credential's value, nor any part of it. A credential's status is the first of these that applies:

- **expired**, or **expiring** within 30 days;
- **inactive**: an API key that was turned off;
- **never used**, or **idle**: not used for 90 days;
- **OK**.

A Secret that a resource is attached to, e.g. a Provider or a Connection, is neither never used nor idle: the report
says how many resources use it instead. Some uses of a Secret aren't recorded, e.g. a Proxy's, which reads its
provider's key on every request, so a Secret's last use may be earlier than its latest one.

A superuser sees every user's credentials, an account's administrator their account's, and anyone else only their own.
``GET /api/web/account/reports/credentials/`` answers the report. It has no query string, and its JSON Schema is part of
``account-reports.schema.json``. It is built by :mod:`smarter.apps.core.drf.reports.credentials`.

Latency
-------

The **Latency** subject shows how long requests to Smarter took over a range of days, 30 by default: the typical
request, which is the **median**, and the slow end, the **95th** and **99th percentiles**. A 95th percentile of 8 seconds
means that 95 of every 100 requests took 8 seconds or less. Choose what to report on:

- **Prompts**: the prompts sent to LLMClients and the requests sent through Proxies, which wait for an LLM, by period,
  by resource and by model;
- **Commands**: every other request, e.g. ``apply`` or ``get``, by period, by command and by resource.

They are never mixed, because a prompt takes seconds and a command milliseconds. Each report also lists the 20 slowest
requests, with when each was made, by whom, its resource, its model and its HTTP status.

A request's time is measured on the server, until its response was ready, and recorded in its
:doc:`journal entry <smarter-journal>`. For a Proxy's request, it runs until the provider's response ended, so a streamed
answer's time is that of the whole stream. The network between Smarter and its client isn't included. So:

- while the journal isn't written (the ``ENABLE_JOURNAL`` switch), nothing new is counted, and a range starts no earlier
  than the journal's retention allows;
- a request from before its time was recorded is counted as **untimed**, and is in no percentile;
- the percentiles are of the requests that succeeded. A refused request is answered at once, so counting it would make a
  failing service look fast. Failed requests are counted as errors, and the slowest are listed, e.g. one that ended in a
  provider's timeout;
- a prompt that called several models counts as the first one's.

A superuser sees every request, an account's administrator those of their account's users, and anyone else only their
own. ``GET /api/web/account/reports/latency/`` answers the report, with the query string's ``kind`` (``prompts`` or
``commands``), ``granularity``, ``start`` and ``end``, each optional. Its JSON Schema is part of
``account-reports.schema.json``. It is built by :mod:`smarter.apps.backoffice.dashboard.reports.latency`.

Errors
------

The **Errors** subject shows which requests to Smarter failed over a range of days, 30 by default, and what share of all
requests they are, so that a failure that spreads is noticed before a user reports it. Choose every request, only the
prompts, or only the commands, as for `Latency`_. A request failed if it was answered with an HTTP status of 400 or more.
The errors are sorted by reason:

.. list-table::
   :header-rows: 1
   :widths: 25 20 55

   * - Reason
     - HTTP status
     - What it usually means
   * - Sign-in
     - 401, 403
     - An invalid or missing API key, or something that the user may not do
   * - Limits
     - 402, 429
     - A :doc:`budget </smarter-resources/smarter-budget>` that is spent, or too many requests
   * - Rejected
     - any other 4xx
     - A mistake in the request, e.g. an invalid manifest, or a resource that doesn't exist
   * - Server
     - 500 or more
     - Smarter failed, or an LLM provider did

The report counts them by period, by command and kind of resource, by user, and for a superuser by account. Below, the
failed requests are listed one by one, the newest first, with who sent each, its resource, its HTTP status, the type of
the error, and the message that the caller was given. Choose a reason to list only its requests.

- The errors are read from the :doc:`journal <smarter-journal>`, so while it isn't written (the ``ENABLE_JOURNAL``
  switch), nothing new is counted, and a range starts no earlier than the journal's retention allows.
- A background task or an email that failed isn't a request, and isn't counted.
- A prompt that the cli sends is journaled twice, as the cli's and as the LLMClient's, and counts once.
- Some errors have no message: the list shows their type and status alone. It never has a stack trace, which is in the
  request's journal entry.
- A message may quote what the caller sent, so it is shown only to those who may see the caller's requests.

A superuser sees every request, and those that nobody signed in for, e.g. with an invalid API key, as **Not signed in or
unknown**. An account's administrator sees those of their account's users, and anyone else only their own.
``GET /api/web/account/reports/errors/`` answers the counts, with the query string's ``kind`` (``all``, ``prompts`` or
``commands``), ``granularity``, ``start`` and ``end``, each optional. ``GET /api/web/account/reports/failed-requests/``
answers a page of the requests, with ``kind``, ``group`` (``sign_in``, ``limits``, ``rejected`` or ``server``),
``start``, ``end``, ``limit`` and ``before``, the previous page's ``nextCursor``. Their JSON Schema is part of
``account-reports.schema.json``. They are built by :mod:`smarter.apps.backoffice.dashboard.reports.errors`.

LLMHosts
--------

The **LLMHosts** subject shows which :doc:`LLMHosts </smarter-resources/smarter-llmhost>` are running, what they did over
a range of days, and what their nodes cost:

- **LLMHosts**: each one's status, model, engine, compute, GPUs, uptime and cost per hour now, and over the range, its
  launches, its errors, and how many hours it was deployed, and serving. Those in error come first;
- **Computes**: each LLMHostCompute's nodes, its price, the hours of the range that it was charged for, and what they
  cost, also as a chart by day, week or month;
- **Events**: the range's latest 50 events, e.g. a launch, a change of status or an error.

Smarter charges for nodes, to the owner of their compute, at the compute's price per hour. An LLMHost's own cost is an
estimate since its last launch, from its share of a node. The hours come from its events, so they are only as exact as
the status checks that record them.

A superuser sees every user's LLMHosts and computes, and the events of deleted LLMHosts. An account's administrator sees
their account's, and anyone else only their own. ``GET /api/web/llmhost/reports/summary/`` answers the report, with the
query string's ``granularity``, ``start`` and ``end``, each optional. Its JSON Schema is
``llmhost-reports.schema.json``, which ``make llmhost-reports-contract`` writes. How it is built is in
:doc:`/smarter-resources/llmhost/reports`.
