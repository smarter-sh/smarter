"""
The SAM kinds of the account app's identity models: Account, User and Budget.

Their manifest models and brokers are built on the SAM engine, :mod:`smarter.apps.core.manifest`, which is
itself built on the account app. Keeping them in an app of their own keeps the account app free of SAM: the
account app holds identity and tenancy, and this app is how manifests read and change them.
"""
