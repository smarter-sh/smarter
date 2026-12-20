"""Helpers of the Interview app's tests."""

import os

from smarter.apps.interview.const import HERE
from smarter.apps.interview.manifest.models.interview.model import SAMInterview
from smarter.apps.interview.models import Interview
from smarter.common.utils import get_readonly_yaml_file

DATA_PATH = os.path.join(HERE, "tests", "data")


def get_manifest(filename: str) -> SAMInterview:
    """Return a test manifest."""
    data = get_readonly_yaml_file(os.path.join(DATA_PATH, filename))
    return SAMInterview(**data)


def interview_of(filename: str) -> Interview:
    """Return an unsaved Interview of a test manifest, with its sections stored as the broker stores them."""
    manifest = get_manifest(filename)
    spec = manifest.spec
    quiz = None
    if spec.quiz is not None:
        quiz = spec.quiz.model_dump(mode="json", exclude_unset=True)
    steps = []
    for step in spec.steps:
        steps.append(step.model_dump(mode="json", exclude_unset=True))
    interview = Interview(
        name=manifest.metadata.name,
        description=manifest.metadata.description,
        version=manifest.metadata.version,
        mode=spec.mode,
        start=spec.start or "",
        quiz=quiz,
        steps=steps,
    )
    return interview
