"""
Platform administration: what sets up a whole Smarter platform, and keeps it current.

It sits above every other app, because its work reaches all of them: ``manage.py initialize_platform`` and
``initialize_account``, which create the platform's accounts and resources; ``load_from_github``, and the web console's
Apply page, which apply a GitHub repository of manifests of every kind; the cleanup of retired examples and renamed
Stackademy resources; and the Smarter LLM Price Checker, an LLMClient that keeps the LLM prices current. Nothing else
imports it.
"""
