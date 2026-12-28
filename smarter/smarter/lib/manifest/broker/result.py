"""
Models of the ``data`` in the responses to broker commands.

The commands ``apply``, ``delete``, ``deploy`` and ``undeploy`` return :class:`SAMBrokerCommandResult`, which identifies
the resource. The command ``logs`` returns :class:`CliApiLogs`.

The state of the broker, from :meth:`~smarter.apps.core.manifest.broker.AbstractBroker.to_json`, is intended for
logging, and must not be returned to clients.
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
        Return the result as the ``data`` of a journaled response.

        :returns: The JSON data.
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
