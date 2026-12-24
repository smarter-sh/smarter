"""The content and usage that the dossier tests share."""

from smarter.apps.backoffice.visitor.dossiers.analyst import AnalysisUsage

IMAGE_URL = "https://images.example.com/photos/2024/alpine-lake_sunset.jpg"
"""An image's url, whose path says what it shows."""

ANSWER = (
    "Here is a calm lake.\n\n"
    f"![A lake]({IMAGE_URL})\n\n"
    "```mermaid\nflowchart TD\n  A --> B\n```\n"
    f"And again: ![The same lake]({IMAGE_URL})"
)
"""An answer with a text, one image shown twice, and a chart."""

USAGE = AnalysisUsage(
    provider="openai",
    provider_locator="provider-rabc",
    model="gpt-6-luna",
    prompt_tokens=100,
    completion_tokens=10,
    total_tokens=110,
)
"""The usage of one analysis."""
