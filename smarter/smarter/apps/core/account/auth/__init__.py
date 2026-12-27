"""
Authentication for the web console: signing in and up, activation, password reset, and the log of failed sign-ins.

The console's account api, :mod:`smarter.apps.core.account.api.web.views`, receives the user's forms and calls this
package, which contains the rules.

- :mod:`~smarter.apps.core.account.auth.sign_in`: sign-in and sign-up with an email address and a password.
- :mod:`~smarter.apps.core.account.auth.activation`: the emailed link that activates a new user.
- :mod:`~smarter.apps.core.account.auth.password_reset`: the emailed link with which a user chooses a new password.
- :mod:`~smarter.apps.core.account.auth.email_links`: how both kinds of links are created and checked.
- :mod:`~smarter.apps.core.account.auth.login_audit`: the log of failed sign-ins, which contains no email addresses.
- :mod:`~smarter.apps.core.account.auth.oauth`: whether sign-in with Google and GitHub is offered.
- :mod:`~smarter.apps.core.account.auth.pipeline`: what happens after a user returns from Google or GitHub.
- :mod:`~smarter.apps.core.account.auth.multitenant`: the authentication backends of a hosted platform, which also check
  that the user's subscription is active.
"""
