"""
The name that the shared connection models use for the kind that they describe.

The shared models can't name one of the two kinds, ApiConnection or SqlConnection, so their field descriptions use this
word.
"""

MANIFEST_KIND = "Connection"
"""The word ``Connection``, which appears in descriptions and error messages.

It isn't a SAM kind.
"""
