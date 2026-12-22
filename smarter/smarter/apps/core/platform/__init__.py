"""
The platform app: the plumbing that every other app builds on.

It holds the web console's page view (:class:`~smarter.apps.core.platform.console.app.ConsoleAppView`), the api's
signals and url namespaces, the kinds of Smarter Application Manifest and their icons, which kinds this platform
enables, and two registries that every app fills from its AppConfig: the brokers of the SAM kinds
(:mod:`smarter.apps.core.platform.sam.registry`), and the functions that an app provides to the core apps
(:mod:`smarter.apps.core.platform.services`). It imports no other Smarter app, so any app may import it.
"""
