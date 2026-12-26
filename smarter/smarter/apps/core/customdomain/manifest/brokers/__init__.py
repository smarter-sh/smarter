"""
The broker of the kind ``CustomDomain``, which carries out the ``smarter`` CLI's commands on custom domains.

A broker is the class that knows what ``apply``, ``deploy``, ``describe`` and the other commands mean for one kind of
resource. The app has one,
:class:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain.SAMCustomDomainBroker`, in
:mod:`~smarter.apps.core.customdomain.manifest.brokers.custom_domain`.
:class:`~smarter.apps.core.customdomain.apps.CustomDomainConfig` registers it, so that the API can find it by its kind.
"""
