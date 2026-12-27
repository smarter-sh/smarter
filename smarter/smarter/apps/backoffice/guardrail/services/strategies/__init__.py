"""
The strategies of guardrails: how each one detects what it guards against.

A strategy is a :class:`~smarter.apps.backoffice.guardrail.services.strategies.base.BaseGuardrailStrategy`, in a module
of its own, and :func:`~smarter.apps.backoffice.guardrail.services.strategies.registry.get_strategy` finds it by its
name in the manifest.
"""
