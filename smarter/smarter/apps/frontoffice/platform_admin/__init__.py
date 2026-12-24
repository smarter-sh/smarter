"""
Platform administration: what sets up a whole Smarter platform, and keeps it current.

It sits above every other app, because its work reaches all of them: ``manage.py initialize_platform`` and
``initialize_account``, which create the platform's accounts and resources; ``load_from_github``, and the web console's
Apply page, which apply a GitHub repository of manifests of every kind; and the cleanup of retired examples and renamed
Stackademy resources. Nothing else imports it.
"""
