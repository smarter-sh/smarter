Dashboard Authentication Views
================================

This is the code behind the web console's sign-in and the personal items of its user menu. It lives in the account app.

- **Download My Data** emails a user a zip file with the manifest of every resource that they own, in every account that
  they belong to.
- **Login audit** logs each failed sign-in, with the reason and a keyed hash of the email address that was tried.
- **Multitenant sign-in** provides the Google, GitHub and password backends of a hosted platform, which check that the user
  has an active subscription.
- **Profile image** lets a user upload or remove the picture in the user menu, and chooses which picture to show.

The endpoints that the console calls to sign in and out are on
:doc:`/smarter-framework/developer-reference/web-console-api`.

.. toctree::
   :maxdepth: 1
   :glob:

   authentication/data_export
   authentication/login_audit
   authentication/multitenant
   authentication/profile_image
