"""
The ``data`` of the responses to broker commands: a command that changes a resource, and ``logs``.

``apply``, ``delete``, ``deploy`` and ``undeploy`` answer with the resource that they
changed, identified by its api version, kind and name. The journaled response adds its
``message``, e.g. "Guardrail profanity_output applied successfully". To read the resource
itself, describe it.

The broker's own state, e.g. its request, authentication, manifest data and cache key, is never
returned to the client: see :meth:`~smarter.apps.core.manifest.broker.AbstractBroker.to_json`, which is for logging.

The cli api's contract, :mod:`smarter.apps.backoffice.api.v1.contract.models`, publishes :class:`CliApiLogs`.
"""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.lib.typing import SmarterDictType


class SAMBrokerCommandResult(BaseModel):
    """The resource that a broker command changed."""

    model_config = ConfigDict(extra="forbid")

    apiVersion: str = Field(..., description='The api version, e.g. "smarter.sh/v1".')
    kind: str = Field(..., description="The resource's kind, e.g. Guardrail.")
    name: Optional[str] = Field(None, description="The resource's name.")

    def dump(self) -> SmarterDictType:
        """
        The result as the ``data`` of a journaled response.

        :returns: The result's JSON.
        """
        return self.model_dump(mode="json")


class CliApiLogs(BaseModel):
    """
    The ``data`` of a ``logs`` response: a resource's logs.

    A kind that keeps logs, e.g. an LLMHost or a Vectorstore, returns them in ``logs``. A kind that
    keeps none, e.g. a Guardrail, returns an empty string. A kind whose logs are not implemented
    answers 501. Brokers build it with
    :meth:`smarter.apps.core.manifest.broker.AbstractBroker.json_response_logs`.
    """

    # extra fields are allowed, as in every model of the cli api's response data.
    model_config = ConfigDict(extra="allow")

    logs: str = Field("", description="The resource's logs, as text. Empty if it has none yet.")
