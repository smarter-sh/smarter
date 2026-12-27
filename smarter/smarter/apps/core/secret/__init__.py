"""
Secrets: the passwords, API keys and access tokens that an organization's AI applications need.

An application that answers questions about sales has to sign in to the sales database. One that uses an LLM must
present the API key for which the provider sends the bill. Whoever obtains such a credential can read the data, or
spend the money. It therefore must not appear in a prompt, a manifest that colleagues share, a Git repository or a
log. This app keeps each credential in one place, encrypted, under a name, and everything else on Smarter refers to it
by that name.

**What it provides**

- **The model**: :class:`~smarter.apps.core.secret.models.Secret` is one credential, with its owner and its expiration
  date. Its queryset decides who may read it. See :mod:`~smarter.apps.core.secret.models`.
- **Finding a Secret by name**: :mod:`~smarter.apps.core.secret.utils` finds the Secret that a manifest names, and
  refuses one that the user must not use.
- **The manifest**: :mod:`~smarter.apps.core.secret.manifest` defines the kind ``Secret``, and carries out commands
  such as ``smarter apply``.
- **OAuth**: :mod:`~smarter.apps.core.secret.oauth` keeps the token pairs of the systems to which a user has granted
  access.
- **For people**: :mod:`~smarter.apps.core.secret.views` has the pages of the web console, and
  :mod:`~smarter.apps.core.secret.api` the APIs for the console and for programs.
  :mod:`~smarter.apps.core.secret.admin` and :mod:`~smarter.apps.core.secret.management.commands` are for operators.
- **Events**: :mod:`~smarter.apps.core.secret.signals` announces that a credential was created, changed or read, and
  :mod:`~smarter.apps.core.secret.receivers` writes it to the log.

**How it works**

For example, a user wants an LLMClient to answer questions about the organization's sales:

1. The user writes a Secret manifest with the name ``sales_db_password`` and the password of a read-only database
   user, and runs ``smarter apply``. Smarter encrypts the password, and saves it.
2. The user applies a SqlConnection manifest, which contains the address of the database and the name
   ``sales_db_password``, and a SqlPlugin that uses it. Both can be kept in a Git repository, because the password
   isn't in it.
3. A customer asks the LLMClient a question. The plugin's connection decrypts the password, signs in to the database,
   and runs the query. The LLM never receives the password.
4. Three months later the password is replaced. The user applies the Secret again with the new one, and the connection
   uses it.

**Who may use a Secret**

A Secret is private to its owner unless the owner shares it. Sharing it lets the administrators of the account manage
it, and nobody else. For any other resource, sharing means that colleagues can use it. Anyone who can use a credential
in a resource of their own can also send it to their own server, so a Secret has the stricter rule.

**Where the rest is**

- The credentials with which people and programs sign in to Smarter itself are not Secrets. Smarter API keys are in
  :mod:`smarter.apps.core.drf`, and users in :mod:`smarter.apps.core.account`.
- The settings of the platform, such as its encryption key, come from the environment. See :mod:`smarter.common.conf`.
"""
