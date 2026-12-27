"""
The Smarter Journal: the audit log of the platform, which records what was asked of it, by whom, and what it answered.

An organization that lets people and programs work with AI has to be able to answer for it afterwards. Who deleted the
help desk's LLMClient on Tuesday? What exactly did the LLM tell this customer? Which requests caused last month's costs?
The journal has one entry for each request to the Smarter API, with the whole request and the whole response, from which
these questions can be answered.

The journal is different from the platform's log. The log is for the operators, and describes how the software runs. The
journal is for the organization, and describes what people did with it.

**What it provides**

- **Recording**: :mod:`~smarter.apps.core.journal.http` has the JSON responses that record themselves, which the
  commands of the CLI and the LLMClients return. Start there.
- **The record**: :class:`~smarter.apps.core.journal.models.SAMJournal` is an entry, and its docstring explains each
  column. :mod:`~smarter.apps.core.journal.enum` has the words that an entry uses, such as ``apply`` and ``Guardrail``.
- **The connection to costs**: :mod:`~smarter.apps.core.journal.context` gives an entry and the charges of its request
  the same key, and :mod:`~smarter.apps.core.journal.middleware` measures how long the request takes.
- **Saving and deleting**: :mod:`~smarter.apps.core.journal.tasks` saves the entries in a Celery worker, and
  :mod:`~smarter.apps.core.journal.retention` deletes them after 12 months, or another time that the operator chooses.
- **Reading**: :mod:`~smarter.apps.core.journal.admin` is for staff, and :mod:`~smarter.apps.core.journal.api` for
  programs. :mod:`~smarter.apps.core.journal.messages` finds the sentence in an entry that tells a person how the
  request ended.
- **The promise to clients**: :mod:`~smarter.apps.core.journal.contract` defines the JSON of a journaled response, and
  publishes its schema.
- **Watching the journal itself**: :mod:`~smarter.apps.core.journal.signals` and
  :mod:`~smarter.apps.core.journal.receivers` report who read an entry, and when one could not be saved.

**How it works**

For example, a customer asks a company's LLMClient a question:

1. The request arrives, and the middleware records the time.
2. The view opens a journal context, which chooses the key of the entry. The LLM answers, and the charges for its tokens
   are stored with that key.
3. The view returns a :class:`~smarter.apps.core.journal.http.SmarterJournaledJsonResponse`. The customer receives the
   answer, and the key in the response's ``metadata``. The entry is queued.
4. A worker saves the entry a moment later.
5. The customer complains about the answer. A member of the company's staff finds the entry in the Django admin, and
   reads the question and the answer. A usage report shows what they cost.

**Rules**

- Requests are recorded while the ``ENABLE_JOURNAL`` waffle switch is on, which is the default.
- Credentials are redacted before an entry is saved. What people wrote is kept, so an entry is private data. Never copy
  its documents to a log.
- A request doesn't fail because its entry can't be saved. The gap is logged as an error.

**Where the rest is**

- The usage reports, which read the journal together with the charges, are in :mod:`smarter.apps.core.account.reports`.
- The conversations of a chat, which a user can continue, are in :mod:`smarter.apps.backoffice.prompt`. The journal
  records each request on its own.
- The log of the servers is written with :mod:`smarter.lib.logging`.
"""
