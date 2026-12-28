"""
The Django models of the llmhost app.

- :class:`LLMHost`: a model that Smarter hosts on Kubernetes;
- :class:`LLMHostCompute`: a kind of node that LLMHosts run on, and its node group;
- :class:`LLMHostEvent`: an event of an LLMHost's lifecycle.
"""

from .compute import LLMHostCompute
from .llmhost import LLMHost, LLMHostEvent

__all__ = ["LLMHost", "LLMHostCompute", "LLMHostEvent"]
