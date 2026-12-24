"""Test the function tools whose parameters are a Pydantic model's JSON Schema."""

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from smarter.lib.openai.tools import function_tool, inline_refs, model_parameters
from smarter.lib.unittest.base_classes import SmarterTestBase


class Leaf(BaseModel):
    """A nested model."""

    value: int


class Branch(BaseModel):
    """A model that refers to another twice, once with a description of its own."""

    model_config = ConfigDict(extra="forbid")

    first: Leaf
    second: Optional[Leaf] = Field(default=None, description="The second leaf.")
    leaves: list[Leaf] = Field(default_factory=list)


class LineRequest(BaseModel):
    """A request with one required field, a default, and a list of nested models, as an LLM tool's arguments are."""

    itemId: str = Field(..., description="The id of the item.")
    quantity: int = Field(default=1, ge=1, description="How many of it.")
    picks: list[Leaf] = Field(default_factory=list, description="The options picked.")


class Loop(BaseModel):
    """A model that refers to itself, which can't be inlined."""

    child: Optional["Loop"] = None


def references(schema: object) -> list[str]:
    """Return every key of a schema that is a reference, a definition or a title, which none may keep."""
    found = []
    if isinstance(schema, dict):
        for key, value in schema.items():
            if key in ("$ref", "$defs", "title"):
                found.append(key)
            found.extend(references(value))
    if isinstance(schema, list):
        for value in schema:
            found.extend(references(value))
    return found


class TestFunctionTool(SmarterTestBase):
    """Test :mod:`smarter.lib.openai.tools`."""

    def test_nested_models_are_inlined(self):
        parameters = model_parameters(Branch)
        self.assertEqual(references(parameters), [])
        properties = parameters["properties"]
        self.assertEqual(properties["first"]["properties"], {"value": {"type": "integer"}})
        self.assertEqual(properties["leaves"]["items"]["required"], ["value"])
        self.assertEqual(parameters["additionalProperties"], False)

    def test_a_references_own_keys_are_kept(self):
        """A description beside a reference stays, since it says what this use of the model is for."""
        reference = {"$ref": "#/$defs/Leaf", "description": "The leaf."}
        definitions = {"Leaf": {"type": "object", "title": "Leaf", "description": "A nested model."}}
        inlined = inline_refs(reference, definitions)
        self.assertEqual(inlined, {"type": "object", "description": "The leaf."})

    def test_refused(self):
        with self.assertRaisesRegex(ValueError, "Loop refers to itself"):
            model_parameters(Loop)
        with self.assertRaisesRegex(ValueError, "#/\\$defs/Missing names no definition"):
            inline_refs({"$ref": "#/$defs/Missing"}, {})

    def test_function_tool(self):
        """A tool tells the LLM exactly the fields that its model validates."""
        tool = function_tool("add_line", "Adds a line.", LineRequest)
        self.assertEqual(tool["type"], "function")
        function = tool["function"]
        self.assertEqual((function["name"], function["description"]), ("add_line", "Adds a line."))
        parameters = function["parameters"]
        self.assertEqual(set(parameters["properties"]), set(LineRequest.model_fields))
        self.assertEqual(parameters["required"], ["itemId"])
        self.assertEqual(references(parameters), [])
