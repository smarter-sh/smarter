"""
API keys: how programs, rather than people, get access to Smarter, and how their owners stay in control of it.

A person signs in to the web console with a password. The ``smarter`` command line, a company's website, a nightly
script and a student's notebook can't, so each of them sends an API key with every request instead. A key acts as its
owner. This app issues the keys, recognizes them, limits what they may do, and shows what they were used for.

The name ``drf`` stands for Django REST Framework, on whose token authentication the app is built. People see the name
API Keys, and the kind of the manifest is ``SmarterAuthToken``.

**What it provides**

- **The key**: :class:`~smarter.apps.core.drf.models.SmarterAuthToken`, whose docstring explains the concept. Start
  there.
- **Recognizing a key**: :mod:`~smarter.apps.core.drf.middleware` finds the key in a request, and makes its owner the
  user of the request.
- **Managing keys**: :mod:`~smarter.apps.core.drf.api.web.keys` is the web console's API key manager,
  :mod:`~smarter.apps.core.drf.manifest` serves the ``smarter`` command line,
  :mod:`~smarter.apps.core.drf.management.commands` the operator of the platform, and
  :mod:`~smarter.apps.core.drf.admin` the Django admin.
- **Keys for a course**: :mod:`~smarter.apps.core.drf.student_keys` creates a key for each student, and emails it.
- **Reports**: :mod:`~smarter.apps.core.drf.reports` shows what each key was used for, and which credentials need
  attention.
- **The pages**: :mod:`~smarter.apps.core.drf.views` has the pages of the web console, and
  :mod:`~smarter.apps.core.drf.serializers` the rows of their list.
- **Consistency**: :mod:`~smarter.apps.core.drf.receivers` and :mod:`~smarter.apps.core.drf.caching` discard the cached
  copies of a key when it changes.

**How it works**

For example, Maria wants the chat window of her company's website to call an LLMClient:

1. She issues a key named ``website_chat`` in the web console, and limits it to the network of the company's servers.
   The console shows the key's token, the secret text, this once. Smarter stores only a digest of it.
2. The website sends the token in the ``Authorization`` header of each request. The middleware finds the key by the
   digest, checks that it is active, hasn't expired, and comes from an allowed network, and lets the request act as
   Maria.
3. The prompts are charged to the key, as well as to the LLMClient and the others who pay. The key's usage report shows
   Maria how much the website costs. A budget on the key would limit it.
4. The token leaks. Maria revokes the key, and the next request with it is refused. Her other programs have keys of
   their own, and continue to work.

**Rules**

- A key gives no more than its owner's permissions, in one account.
- Only the owner of a key, the administrators of its account, and superusers can see that it exists. A key is never
  shared.
- A clone of a key has a new token, and the same limits and expiry, so cloning never extends access.

**What it doesn't do**

- People sign in with :mod:`smarter.apps.core.account.auth`.
- The class that authenticates a token, which the REST API's views use too, is in
  :mod:`smarter.apps.core.platform.api.token_authentication`. That app can't depend on this one.
- Credentials for services outside Smarter, such as the API key of an LLM provider, are Secrets:
  :mod:`smarter.apps.core.secret`.
"""
