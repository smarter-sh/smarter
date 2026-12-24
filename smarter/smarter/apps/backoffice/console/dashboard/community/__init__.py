"""
The dashboard's news of The Smarter Project: its blog's newest posts and announcements, and its Slack channel's newest messages.

Three widgets of the dashboard read them, through the dashboard's api
(:mod:`smarter.apps.backoffice.console.dashboard.views.community`):

- **Latest Blog Posts** and **Latest Releases**: the newest posts of the platform's blog,
  ``smarter_settings.platform_branding_blog_url``, from its public WordPress REST api, outside and
  inside its ``announcements`` category. See :mod:`smarter.apps.backoffice.console.dashboard.community.blog`.
- **Latest Runtime Activity**: the newest messages of the Slack channel
  ``smarter_settings.subsystem_slack_activity_channel``, which the worker reads with the Slack bot
  token, and caches, every few minutes. The app only reads that cache. See
  :mod:`smarter.apps.backoffice.console.dashboard.community.slack`.

Every user sees the same news. A widget whose source isn't configured, or failed, gets an empty
list, and hides itself.
"""
