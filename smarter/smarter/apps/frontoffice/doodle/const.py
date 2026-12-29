"""The Doodle app's constants: its files, periods and cache lifetimes, and the names and limits of its LLMClients."""

import os
from typing import Literal

from django.utils.translation import gettext_noop

namespace = "doodle"
"""The app's label, which is also the namespace of its urls."""

presentation_app_name = gettext_noop("Doodle")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The app's folder."""

THEMES_PATH = os.path.join(HERE, "data", "themes")
"""The folder of the theme catalog: one ``<slug>.yaml`` per theme, and the ``.svg`` of its props."""

BASE_SCENE_PATH = os.path.join(HERE, "static", "doodle", "base.svg")
"""The base scene, which every doodle draws its props on.

It is also the static fallback image.
"""

BASE_SCENE_STATIC_PATH = "doodle/base.svg"
"""The base scene's path among the static files, for ``{% static %}``."""

DEFAULT_THEME_SLUG = "default"
"""The evergreen theme, the base scene with no props, shown when no other theme is due."""

PLANNING_DAYS = 7
"""How many days ahead the planner prepares doodles, so that a week of content is always ready."""

RETENTION_DAYS = 30
"""How many days of past doodles the planner keeps, for the record."""

DOODLE_CACHE_TIMEOUT = 600
"""Seconds that a day's doodle, for one region, is cached."""

ARTWORK_CACHE_MAX_AGE = 60 * 60 * 24 * 365
"""Seconds that a browser may cache an artwork.

Its url is its content's hash, so it never changes.
"""

NEWEST_DRAWN_DOODLES = 6
"""How many doodles that the Smarter Doodle Artist drew the dashboard's Newest Doodles widget shows."""

TODAY_CACHE_MAX_AGE = 300
"""Seconds that a browser may cache the response of the doodle of the day."""

SVG_NAMESPACE = "http://www.w3.org/2000/svg"
"""The XML namespace of SVG elements."""

VIEWBOX = "0 0 520 340"
"""The coordinate system of the base scene, which every theme's props must share."""

PROPS_PLACEHOLDER_ID = "doodle-props"
"""The id of the empty group in the base scene that a theme's props are drawn into."""

EDITOR_LLMCLIENT = "smarter_doodle_editor"
"""The staff-only LLMClient of the Smarter account that chooses each region's doodle, from example-manifests."""

ARTIST_LLMCLIENT = "smarter_doodle_artist"
"""The staff-only LLMClient of the Smarter account that draws a holiday that the catalog has no theme for."""

EDITOR_MAX_ATTEMPTS = 3
"""How many times the planner asks the editor about a day, before it leaves the day to the calendar."""

MAX_OBSERVANCES_PER_REGION = 12
"""How many of a region's holidays of a day the editor is told about, at most."""

MAX_GENERATED_SVG_LENGTH = 40_000
"""The longest SVG, in characters, that the Smarter Doodle Artist may answer with."""

DOODLE_BLOG_POST_URL = "https://blog.smarter.sh/2026/11/04/smarter-doodle-llm-editor-artist/"
"""
The blog post that explains how the doodle is chosen and drawn, on blog.smarter.sh.

The credit's Learn how links to it. Empty, it links to :data:`DOODLE_DOCS_URL`.
"""

DOODLE_DOCS_URL = "https://docs.smarter.sh/smarter-framework/developer-reference/react-integration/doodle.html"
"""The doodle's documentation, where the credit's Learn how links to when there is no blog post."""

if DOODLE_BLOG_POST_URL:
    LEARN_HOW_URL = DOODLE_BLOG_POST_URL
else:
    LEARN_HOW_URL = DOODLE_DOCS_URL
"""Where the credit of a doodle that a Smarter AI application chose or drew links to: how it works."""

DoodleAiCredit = Literal["", "chosen", "drawn"]
"""What a Smarter AI application did for a doodle: chose it, drew it too, or nothing."""

TRENDS_HORIZON_DAYS = 1
"""How many days after today the editor looks at again, with trends: trends are news."""

TONE_GUARDRAIL = "upbeat_occasion_input"
"""The Guardrail of the Smarter account that judges whether an occasion is fun and upbeat, from example-manifests."""

TASK_NAME_PREFIX = "smarter.apps.doodle.tasks"
"""
The start of every doodle task's Celery name, e.g. ``smarter.apps.doodle.tasks.plan_doodles``.

Each task names itself with it, so that it keeps the name it had when Celery named it after its module, before the app
moved into ``smarter.apps.frontoffice``: Celery Beat's schedule and the messages already waiting in Redis use that name.
"""
