"""
The verification of Providers and their models: the checks that decide whether Smarter may use them.

:func:`verify_provider` checks a Provider: that its api answers and accepts its api key, and that its web pages,
logo and contact details are in order. :func:`verify_provider_model` checks one of its models, through the
Provider's api (ADR-045): that it answers, and which features it supports, e.g. tools, streaming or image input.
The Celery tasks in :mod:`smarter.apps.backoffice.provider.tasks.verify` run them. The app's receivers queue them,
through :mod:`smarter.apps.backoffice.provider.tasks.queue`: a Provider's when :meth:`Provider.verify()
<smarter.apps.backoffice.provider.models.Provider.verify>` requests it, and a model's when the model is created, or
when one of its ``supports_*`` fields is turned on. Each check records its result as one of the Provider's or the
model's verifications.
"""

from .provider import verify_provider
from .provider_model import verify_provider_model

__all__ = [
    "verify_provider",
    "verify_provider_model",
]
