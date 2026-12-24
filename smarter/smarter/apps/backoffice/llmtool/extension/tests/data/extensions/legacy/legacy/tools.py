"""The legacy extension's tool, written as the official extensions published before the apps were grouped are."""

from pydantic import BaseModel

from smarter.apps.llmtool.extension import ExtensionContext, SmarterExtensionTool


class NoArguments(BaseModel):
    """The tool takes no arguments."""


class Hello(SmarterExtensionTool):
    """Says hello."""

    name = "hello"
    description = "Says hello."
    arguments_model = NoArguments

    def call(self, arguments: BaseModel, context: ExtensionContext):
        return "hello"
