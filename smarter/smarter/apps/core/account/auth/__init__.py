"""
Signing in and signing up: email and password, social sign-in, activation, password reset, and the audit of failed sign-ins.

A multitenant platform signs users in with the backends of :mod:`~smarter.apps.core.account.auth.multitenant`, which
check the user's subscription first.
"""
