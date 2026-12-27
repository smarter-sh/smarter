"""
Test that smarter-types knows every field of a manifest that names another resource.

``SAMKinds.references`` lists those fields, and the order in which manifests are applied is checked against it. A field that
is missing there can't fail any other test, so these tests look for it in the kinds' JSON Schemas.
"""

import re
from collections.abc import Iterator

from smarter.apps.backoffice.api.v1.contract.sam import sam_schema
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib.typing import SmarterDictType
from smarter.lib.unittest.base_classes import SmarterTestBase

CREDENTIAL_WORDS = {"secret", "password", "credential", "apikey", "token", "privatekey", "serviceaccountkey"}
"""The words in the names of the fields that hold the name of a Secret, or of an API key."""

OTHER_WORDS = {"connection", "plugin", "approver"}
"""The words of the other fields that name a resource, and that aren't the name of a kind."""

COMMON_WORDS = {"database", "plugin", "prompt", "user"}
"""The kinds whose names are also everyday words, e.g. in ``username``, so that they say nothing about a field."""

REFERENCE_WORDS = ({kind.value.lower() for kind in SAMKinds} - COMMON_WORDS) | CREDENTIAL_WORDS | OTHER_WORDS

NOT_REFERENCES: dict[tuple[str, str], str] = {
    ("ApiConnection", "connection.proxyHost"): "a network proxy's host, not a Proxy",
    ("ApiConnection", "connection.proxyProtocol"): "a network proxy's protocol, not a Proxy",
    ("ApiConnection", "connection.proxyUsername"): "a network proxy's username, not a Proxy",
    ("SqlConnection", "connection.proxyHost"): "a network proxy's host, not a Proxy",
    ("SqlConnection", "connection.proxyUsername"): "a network proxy's username, not a Proxy",
    ("LLMHost", "resources.serviceAccountName"): "a Kubernetes service account, not an Account",
    ("MCPClient", "config.apiKeyHeader"): "the name of an http header",
    ("Provider", "provider.name"): "the Provider's own name",
}
"""The fields that look like references and aren't, by kind and path in ``spec``, and what each one is."""

HOW_TO_FIX = (
    "If the field holds the name of a resource, add it to smarter_types/kinds/references.py in smarter-types, and check "
    "the kind's place in apply_order.py. If it doesn't, add it to NOT_REFERENCES in this module, and say what it is."
)


def text_fields(schema: SmarterDictType, part: SmarterDictType, path: str = "", within: tuple = ()) -> Iterator[str]:
    """
    Yield the path of each field of a JSON Schema that holds free text, or a list of it.

    A path passes through lists without saying so, as the paths of ``SAMKinds.references`` do.

    :param schema: The whole schema, which has the definitions that ``$ref`` refers to.
    :param part: The part of the schema to read, e.g. that of ``spec``.
    :param path: The path of the part.
    :param within: The definitions that the part is in, so that one that contains itself ends.
    :yields: The paths, e.g. ``config.prompt.provider``. The same one may come more than once.
    """
    reference = part.get("$ref")
    if reference:
        # e.g. "#/$defs/SAMProxySpec" is the definition SAMProxySpec.
        definition = reference.split("/")[-1]
        if definition not in within:
            yield from text_fields(schema, schema["$defs"][definition], path, (*within, definition))
        return
    # an optional field is "anyOf" its type and null.
    for alternative in [*part.get("anyOf", []), *part.get("allOf", []), *part.get("oneOf", [])]:
        yield from text_fields(schema, alternative, path, within)
    if part.get("type") == "array":
        yield from text_fields(schema, part.get("items", {}), path, within)
    for name, field in part.get("properties", {}).items():
        field_path = f"{path}.{name}" if path else name
        yield from text_fields(schema, field, field_path, within)
    is_choice = "enum" in part or "const" in part
    if part.get("type") == "string" and not is_choice:
        yield path


def looks_like_a_reference(path: str) -> bool:
    """
    Return whether a field's name suggests that it holds the name of a resource.

    :param path: The field's path in ``spec``.
    :returns: True for e.g. ``provider.api_key`` and ``config.agents.llmClients.name``.
    """
    names = path.split(".")
    name = names[-1]
    if name in ("name", "id") and len(names) > 1:
        # the field above says whose name it is.
        name = names[-2]
    # "api_key" and "apiKey" are both "apikey".
    word = re.sub(r"[^a-z]", "", name.lower())
    return any(reference_word in word for reference_word in REFERENCE_WORDS)


class TestSamReferences(SmarterTestBase):
    """Test the fields of every kind's manifest against ``SAMKinds.references``."""

    def test_every_field_that_looks_like_a_reference_is_one(self):
        """A new field that names a resource must be in smarter-types, or the apply order can't take it into account."""
        for kind in SAMKinds:
            schema = sam_schema(kind.value)
            for path in dict.fromkeys(text_fields(schema, schema["properties"]["spec"])):
                if path in kind.references or (kind.value, path) in NOT_REFERENCES:
                    continue
                with self.subTest(kind=kind.value, path=path):
                    self.assertFalse(
                        looks_like_a_reference(path),
                        f"{kind.value}.spec.{path} looks like the name of a resource. {HOW_TO_FIX}",
                    )

    def test_the_exceptions_are_still_needed(self):
        """An exception for a field that is gone, or that is a reference after all, would hide a later mistake."""
        for kind, path in NOT_REFERENCES:
            with self.subTest(kind=kind, path=path):
                schema = sam_schema(kind)
                self.assertIn(path, set(text_fields(schema, schema["properties"]["spec"])))
                self.assertNotIn(path, SAMKinds(kind).references)
                self.assertTrue(looks_like_a_reference(path))

    def test_what_looks_like_a_reference(self):
        """The rule finds the fields that have been missed or mistaken before."""
        for path in ("guardrails", "apiKey", "provider.api_key", "config.agents.llmClients.name", "source.mcpClient"):
            with self.subTest(path=path):
                self.assertTrue(looks_like_a_reference(path))
        for path in ("name", "connection.username", "connection.sslKey", "config.prompt.defaultModel"):
            with self.subTest(path=path):
                self.assertFalse(looks_like_a_reference(path))
