"""
Retrieval of remote Agent Skills for the SkillPlugin.

A SkillPlugin manifest can refer to a skill by URL rather than containing it verbatim.
See :py:mod:`smarter.apps.backoffice.llmtool.manifest.models.skill_plugin.source` for the supported
URLs. The skill is retrieved when the manifest is applied, and a snapshot of it is stored
with the plugin, so that tool calls never depend on the availability of the remote host.

- **GitHub:** the skill directory is listed with the GitHub git trees api, and SKILL.md and
  every file beneath the skill directory is downloaded from raw.githubusercontent.com.
  Files that are not UTF-8 text, such as images and fonts, are recorded without contents.
- **Any other https URL:** SKILL.md is downloaded, along with the bundled files that it
  refers to by relative path. Files that cannot be downloaded are recorded without contents.

.. warning::

    Skill source URLs are user supplied, so requests are made with
    :py:mod:`smarter.apps.backoffice.llmtool.plugin.safe_http`, which restricts them to https, to hosts
    whose addresses are all public, and to a bounded number of redirects and response sizes,
    in order to prevent server-side request forgery and resource exhaustion.

.. note::

    One GitHub api request is made per GitHub-sourced skill, per apply. Without a token,
    GitHub api requests are anonymous, and so are rate limited to 60 per hour per client IP
    address, which hosts that share an address, such as GitHub Actions runners, exceed. Set
    ``smarter_settings.github_token`` (``GITHUB_TOKEN``) to authenticate them.
    The token is sent only to ``api.github.com``.

.. note::

    **Experimental.** The SkillPlugin was designed and coded by Claude Code (Anthropic's
    Claude Opus 5.5), with Lawrence McDaniel as co-author. It is experimental, and will
    be documented.

The package's modules:

    - ``retrieval``: :func:`~.retrieval.retrieve_skill`, which retrieves a skill and its bundled files.
    - ``github``: a skill in a GitHub repository.
    - ``http``: the HTTP requests, to public https urls only.
    - ``const``: the limits, timeout and user agent of a retrieval.
"""
