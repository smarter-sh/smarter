"""
The account app's endpoints in the web console's api, which are mounted at ``/api/web/account/``.

The web console is a single-page React application. It calls these endpoints with the browser's Django session and
CSRF token, unlike the REST api in :mod:`smarter.apps.core.account.api.v1`, whose clients usually have an api key.

- **Signing in and out, signing up, activation and password resets**: :mod:`~smarter.apps.core.account.api.web.views`.
- **The user menu**: :mod:`~smarter.apps.core.account.api.web.profile_image`,
  :mod:`~smarter.apps.core.account.api.web.data_export` and :mod:`~smarter.apps.core.account.api.web.user_profiles`.
- **The Account pages**: :mod:`~smarter.apps.core.account.api.web.account_editor`,
  :mod:`~smarter.apps.core.account.api.web.new_accounts`, :mod:`~smarter.apps.core.account.api.web.sharing_map` and
  :mod:`~smarter.apps.core.account.api.web.regions`.
- **The Users pages**: :mod:`~smarter.apps.core.account.api.web.user_editor`,
  :mod:`~smarter.apps.core.account.api.web.user_accounts`,
  :mod:`~smarter.apps.core.account.api.web.user_permission_map` and
  :mod:`~smarter.apps.core.account.api.web.new_users`.
- **What the pages share**: :mod:`~smarter.apps.core.account.api.web.administered_accounts` decides which accounts a
  user may administer, and :mod:`~smarter.apps.core.account.api.web.contract` defines the requests and responses.

Two packages serve the whole platform, not only the account app: :mod:`~smarter.apps.core.account.api.web.listview`
has the base classes of every resource list's api, and :mod:`~smarter.apps.core.account.api.web.reports` the contract
of the account reports.
"""
