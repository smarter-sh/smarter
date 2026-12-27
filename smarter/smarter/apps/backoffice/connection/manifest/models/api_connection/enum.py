"""Enumeration classes for the manifest models."""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class AuthMethods(SmarterEnumAbstract):
    """How Smarter authenticates to an API: not at all, or with a basic, token or OAuth credential."""

    NONE = "none"
    BASIC = "basic"
    TOKEN = "token"
    OAUTH = "oauth"
