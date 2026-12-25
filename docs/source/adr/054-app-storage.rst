ADR-054: An App Has a Database and Files of Its Own, With Limits and an End Date
================================================================================

Status
------
Accepted.

Context
-------
Many of the applications that people design in App Builder (:doc:`ADR-052 <052-app-builder>`) have something to
remember: appointments, orders, signed forms, photographs. Until now an LLMClient could only reach a database or a
bucket that somebody else had set up, which the people App Builder is for can't be expected to do.

Four forces shape the design:

- **One server holds everybody's data**, and Smarter's own. A mistake in one app, or in Smarter, must not reach another.
- **The LLM reads text that it can't trust**, so it may be steered into asking for a statement that destroys data.
- **Data outlives the interest in it.** Storage that nobody decided to keep is still paid for, and still has to be
  protected, years after the last person used it.
- **The data belongs to the person.** They must be able to open it with other tools, and to leave with it.

Decision
--------
1. **Two SAM kinds, Database and FileStore.** Applying the manifest creates the storage. They are resources like any
   other, with an owner, so an app's repository describes its storage beside its LLMClients.

2. **Each app has a MariaDB database of its own, on Smarter's server by default.** An operator may name another server.
   The database has two logins. The person's may do anything in that one database, and the console shows them its
   password. The app's may read and change rows, and can't create, alter or drop a table. Both passwords are SAM Secrets that belong to the person, and Smarter's own
   password for the server is one of the Smarter admin's. Only its owner can read a Secret, and the LLM sees none of them.

3. **Smarter manages these databases through five stored procedures.** ``manage.py initialize_app_storage`` installs
   them as the server's administrator. Smarter's own account there may call them, and do nothing else. They accept only names that
   begin with ``app_``, so no fault in a worker can touch the platform's database.

4. **A database changes by numbered SQL scripts.** App Builder writes them, and they are kept in the app's repository
   and in Smarter. The person reads and approves each one. A worker then backs the database up, runs the script as
   the person's login, and records the result. A script that has run is never edited: a later change is a new script.

5. **The tools say what they do.** An SqlPlugin declares whether it reads or writes, and reports how many rows it
   changed. A file library can save, replace and delete files in a FileStore. Any of these may require an approver
   (:doc:`ADR-046 <046-tool-call-approvals>`).

6. **Storage has a limit.** The operator sets a default and a maximum for each app, and a manifest asks for its own within
   them. A file that doesn't fit is refused when it is uploaded. MariaDB has no limit for a database, so a task measures each one:
   the owner is warned at 80%, and at 100% the logins lose the right to add data. They can still read it, and
   delete some to make room.

7. **Storage has a lifecycle, which the manifest must state.** It is deleted after a period without use, or on a date,
   or kept forever. There is no default, so keeping data forever is somebody's decision. The owner is told 30
   days and 7 days before a deletion, and a final backup is kept for 30 days after it. Deleting an app asks what to do with its data.

8. **The person can take everything with them.** The nightly backup includes the apps' databases. App Builder's
   Deboard command compares the app's repository with what is applied, and lists the differences. It then gives the person the
   repository's files, a complete SQL dump and the stored files. Removing the app from Smarter is a separate step, which
   is offered once they have been downloaded. Secrets are listed by name only.

:doc:`ADR-040 <040-file-libraries>` stands: a FileLibraryPlugin that reads an organization's bucket copies nothing. A
FileStore is for the files that an app itself makes or receives, which have no other home. Smarter does answer for those, hence
their limits and their lifecycle.

Alternatives Considered
-----------------------
- **One database for all apps, with a column that says whose row it is.** Rejected: one forgotten condition shows a
  person somebody else's data, and nobody could be given a login.
- **The administrator's password in the workers.** Rejected: a fault in one worker would put every database on the server at
  risk, the platform's included.
- **The right to create users, without the administrator's password.** Rejected: in MariaDB it includes changing the
  administrator's password.
- **A database server for each app.** Rejected as the default, for its cost. The separate server that an operator may
  name is shared as well.
- **Letting the LLM run any statement that it writes.** Rejected: text that it read somewhere could make it drop a table.
- **A default lifecycle of forever, or of 90 days.** Rejected: the first keeps data that nobody chose to keep, and the
  second deletes data that nobody chose to delete.

Consequences
------------
**Positive:**

- A person without a database administrator gets a designed, backed up and limited database, and can open it with any
  MariaDB client.
- An app that is steered into misbehaving can harm the rows of its own database, and no others.

**Negative:**

- The apps share the server's memory and disk with Smarter. The logins' limits on connections and time soften this, and
  a busy platform needs the separate server.
- A database can pass its limit between two measurements.
- Smarter now holds data whose loss would matter to somebody, so its backups have to be tested by restoring them.
- Every deployment changes the storage account's password, so a call made in that moment fails and has to be tried again.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`
- :doc:`ADR-040: File Libraries <040-file-libraries>`
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`
- :doc:`ADR-052: App Builder Designs an Application in a Conversation <052-app-builder>`
