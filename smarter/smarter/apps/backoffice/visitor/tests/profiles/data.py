"""The fake analyst and tool calls that the profile tests share."""

from openai.types.chat import ChatCompletionMessageToolCallParam

from smarter.apps.backoffice.visitor.dossiers import AnalysisUsage
from smarter.lib import json

IMAGE_URL = "https://images.example.com/alpine-lake.jpg"
USAGE = AnalysisUsage(provider="openai", provider_locator="provider-rabc", model="gpt-6-luna")


def fake_analysis(llmclient, messages):
    """The LLM's labels: a warm text, or a landscape photo."""
    if isinstance(messages[1]["content"], list):
        return json.dumps({"subject": "landscape", "style": "photo"}), USAGE
    return json.dumps({"tone": "warm"}), USAGE


def tool_call(call_id: str, name: str, arguments: dict) -> ChatCompletionMessageToolCallParam:
    """A tool call, as the LLM's message holds it."""
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}
