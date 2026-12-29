"""
The Django models of the orchestrator app.

- :class:`Orchestrator`: which LLMClients work together, and the strategy that coordinates them.
- :class:`OrchestratorHarness`: one LLMClient's membership of an Orchestrator, with its role and order.
- :class:`OrchestrationRun`: one attempt at an objective.
- :class:`OrchestrationStep`: one call of an LLMClient in a run.

An Orchestrator is configuration, which its manifest describes. Its runs and their steps are the record of its use.
"""

from .orchestration_harness import OrchestratorHarness
from .orchestration_run import OrchestrationRun
from .orchestration_step import OrchestrationStep
from .orchestrator import Orchestrator

__all__ = ["Orchestrator", "OrchestratorHarness", "OrchestrationRun", "OrchestrationStep"]
