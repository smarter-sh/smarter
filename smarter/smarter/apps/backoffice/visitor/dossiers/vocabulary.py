"""
The fixed lists of labels that describe content: the boundary between what the analyst says and what a profile holds.

The analyst is an LLM, and it reads content that anybody could have written: a web page, a search result, text drawn in
an image. A profile is read back into the LLMClient's prompts. If a label could be any word the analyst chose, an
instruction planted in the content could travel through a profile into another person's prompt. So every label and every
value that the analyst gives comes from this module's lists, and :func:`labels_from` keeps exactly those from the
analyst's reply and drops everything else: unknown labels, values outside a label's list, values that aren't strings,
and replies that aren't JSON objects. A label that the analyst can't fill is simply missing.

- :data:`TEXT_LABELS`: tone, voice, length, format, topic and reading level of an answer's prose.
- :data:`IMAGE_LABELS`: subject, style, mood and quality of an image.
- :data:`CHART_KINDS`: the kind of a Mermaid chart, read from its first keyword by :func:`chart_traits`, without an LLM.

Changing a list changes what profiles can say. A value removed from a list stays in the dossiers and profiles that
already hold it until they are counted again.
"""

from typing import Optional

from smarter.lib import json

TEXT_LABELS: dict[str, tuple[str, ...]] = {
    "tone": ("formal", "casual", "warm", "neutral", "humorous", "enthusiastic", "serious"),
    "voice": ("first_person", "second_person", "impersonal"),
    "length": ("short", "medium", "long"),
    "format": ("prose", "list", "table", "code", "steps", "mixed"),
    "topic": (
        "arts",
        "business",
        "education",
        "entertainment",
        "food",
        "health",
        "history",
        "home",
        "law",
        "math",
        "nature",
        "personal",
        "politics",
        "science",
        "shopping",
        "sports",
        "technology",
        "travel",
        "other",
    ),
    "reading_level": ("simple", "intermediate", "advanced"),
}
"""The labels of a text, and the values that each may have."""

IMAGE_LABELS: dict[str, tuple[str, ...]] = {
    "subject": (
        "people",
        "animal",
        "landscape",
        "cityscape",
        "building",
        "food",
        "plant",
        "vehicle",
        "object",
        "art",
        "diagram",
        "text",
        "abstract",
    ),
    "style": ("photo", "illustration", "painting", "drawing", "render_3d", "cartoon", "diagram", "screenshot"),
    "mood": ("bright", "dark", "calm", "energetic", "warm", "cool"),
    "quality": ("high", "medium", "low"),
}
"""The labels of an image, and the values that each may have."""

CHART_KINDS: dict[str, str] = {
    "flowchart": "flowchart",
    "graph": "flowchart",
    "sequencediagram": "sequence",
    "classdiagram": "class",
    "statediagram": "state",
    "statediagram-v2": "state",
    "erdiagram": "entity_relationship",
    "pie": "pie",
    "gantt": "gantt",
    "journey": "journey",
    "mindmap": "mindmap",
    "timeline": "timeline",
    "quadrantchart": "quadrant",
    "xychart-beta": "xy",
}
"""Each Mermaid diagram's first keyword, lower-cased, and the ``chart`` label of its kind.

Any other is ``other``.
"""


def chart_traits(source: str) -> dict[str, list[str]]:
    """
    Return a Mermaid diagram's traits: the kind of diagram that its first keyword declares.

    :param source: The diagram's source.
    :returns: ``{"chart": [<kind>]}``, e.g. ``{"chart": ["flowchart"]}``.
    """
    words = source.split()
    first_word = words[0].lower() if words else ""
    kind = CHART_KINDS.get(first_word, "other")
    return {"chart": [kind]}


def labels_from(reply: Optional[str], vocabulary: dict[str, tuple[str, ...]]) -> dict[str, list[str]]:
    """
    Return the labels of the LLM's reply that are in the vocabulary, and drop everything else.

    :param reply: The reply, which should be a JSON object of labels and their values.
    :param vocabulary: Each label, and the values that it may have.
    :returns: Each known label whose value is one of its values, as a list of that one value.
    """
    try:
        parsed = json.loads(reply or "")
    except json.JSONDecodeError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    labels: dict[str, list[str]] = {}
    for name, values in vocabulary.items():
        value = parsed.get(name)
        if not isinstance(value, str):
            continue
        normalized = value.strip().lower()
        if normalized in values:
            labels[name] = [normalized]
    return labels


__all__ = [
    "CHART_KINDS",
    "IMAGE_LABELS",
    "TEXT_LABELS",
    "chart_traits",
    "labels_from",
]
