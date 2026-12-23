"""
An order Interview's cart step: the tools with which the LLM fills a person's cart, and the instructions it reads.

An order whose ``order.catalog`` names a Catalog takes its order in a ``cart`` step (ADR-039). While that step waits,
the person chats with the LLM, as they would without an Interview, and the LLM is offered the cart's tools for the
length of the step: it looks items up, then adds, changes and removes lines as the person asks, and checks the cart
out when the person is done. Smarter owns the cart, and the LLM only asks for changes to it. Each call is checked
against the Catalog by :mod:`smarter.apps.frontoffice.catalog.cart`, which also computes every price, in decimals, and the tool's
result is the cart as it now stands, or what to correct. A refused call leaves the cart as it was.

:class:`CartToolkit` holds the tools of one run. Its :meth:`~CartToolkit.call` validates the LLM's arguments with the
request models of :mod:`smarter.apps.frontoffice.catalog.cart`, whose JSON Schemas are also the tools' parameters (see
:func:`smarter.lib.openai.tools.function_tool`), so a call whose arguments don't fit is answered with what is wrong,
for the LLM to correct. A change locks the run's row (``select_for_update``) while it reads, changes and saves the
cart, in :attr:`~smarter.apps.frontoffice.interview.models.InterviewSession.cart`, so that two prompts of the same session can't
lose each other's lines.

The tools, each prefixed with :data:`FUNCTION_NAME_PREFIX`:

- ``find_items``: the Catalog's items that match some words, or a category, with their choices and prices;
- ``add_line``, ``change_line`` and ``remove_line``: the cart's changes;
- ``view_cart``: the cart as it stands;
- ``checkout``: ends the cart step, once the cart is priced again from the Catalog as it is now and has nothing to
  correct (:func:`smarter.apps.frontoffice.catalog.cart.checkout_errors`). The toolkit then sets :attr:`CartToolkit.checked_out`,
  and the harness answers the step, as if the person had pressed its Check out button, which they may also do:
  see :meth:`~smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.interview.interviews.InterviewsMixin.end_cart_step`.

When the step starts, the LLM is told how to take the order with these tools, and whatever the step's
``instructions`` add, by :func:`cart_instructions`, a system message that stays in the thread.
"""

from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, JsonValue, ValidationError

from smarter.apps.backoffice.llmtool.toolkit import ToolCallAnswer, ToolWait
from smarter.apps.frontoffice.catalog.cart import (
    Cart,
    CartItemSearch,
    CartLineChange,
    CartLineRemoval,
    CartLineRequest,
    CatalogNotLoadedError,
    add_line,
    change_line,
    checkout_errors,
    find_items,
    remove_line,
    spec_of,
)
from smarter.apps.frontoffice.catalog.manifest.models.catalog.spec import SAMCatalogSpec
from smarter.apps.frontoffice.catalog.models import Catalog
from smarter.apps.frontoffice.interview.manifest.models.interview.spec import (
    SAMInterviewSpecStep,
)
from smarter.apps.frontoffice.interview.models import InterviewSession
from smarter.apps.frontoffice.interview.modes import cart_of
from smarter.lib import logging
from smarter.lib.openai.tools import arguments_of, function_tool, validation_errors
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)

FUNCTION_NAME_PREFIX = "smarter_cart_"
"""The prefix of the cart tools' function names."""

FIND_ITEMS = f"{FUNCTION_NAME_PREFIX}find_items"
ADD_LINE = f"{FUNCTION_NAME_PREFIX}add_line"
CHANGE_LINE = f"{FUNCTION_NAME_PREFIX}change_line"
REMOVE_LINE = f"{FUNCTION_NAME_PREFIX}remove_line"
VIEW_CART = f"{FUNCTION_NAME_PREFIX}view_cart"
CHECKOUT = f"{FUNCTION_NAME_PREFIX}checkout"

OK = "ok"
INVALID = "invalid"
CHECKED_OUT = "checked_out"


class CartNoArguments(BaseModel):
    """The arguments of a cart tool that takes none: view_cart and checkout."""

    model_config = {"extra": "forbid"}


class CartToolResult(BaseModel):
    """What a cart tool that changes or shows the cart returns to the LLM."""

    status: Literal["ok", "invalid", "checked_out"] = Field(
        ...,
        description="ok if the call did what it asked, invalid if it changed nothing, checked_out after a checkout.",
    )
    errors: list[str] = Field(default_factory=list, description="What to correct, if the status is invalid.")
    cart: Cart = Field(..., description="The cart as it now stands.")


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    FIND_ITEMS: (
        CartItemSearch,
        "Looks up the items that the customer can order, with their ids, prices, the choices that each one offers "
        "(its modifier groups: how many options to pick, and what each costs), and the ingredients that may be left "
        "off. Call it before you add an item, to learn its id and choices. An empty query lists every item.",
    ),
    ADD_LINE: (
        CartLineRequest,
        "Adds a line to the cart: an item, how many, the options picked in each of its modifier groups, the "
        "ingredients to leave off, and a note. Smarter checks it against the menu and prices it. The result is the "
        "cart, or what to correct, e.g. a modifier group that needs a pick: then ask the customer.",
    ),
    CHANGE_LINE: (
        CartLineChange,
        "Changes a line of the cart, by its lineId. Give only what changes: a new quantity keeps the line's options. "
        "The result is the cart, or what to correct.",
    ),
    REMOVE_LINE: (CartLineRemoval, "Removes a line from the cart, by its lineId. The result is the cart."),
    VIEW_CART: (CartNoArguments, "Returns the cart as it stands: its lines, their prices and the subtotal."),
    CHECKOUT: (
        CartNoArguments,
        "Checks the cart out, when the customer says that they have everything they want. Smarter prices the cart "
        "again first: if a price changed or an item sold out, the result says so, and the cart is not checked out. "
        "Tell the customer, and call it again once they agree. After a checkout, the order goes on without you.",
    ),
}
"""Each cart tool's function name, the model of its arguments, and its description."""


def cart_instructions(step: SAMInterviewSpecStep, catalog: Catalog) -> str:
    """
    Return what the LLM is told when a cart step starts: how to take the order with the cart's tools.

    :param step: The cart step, whose ``instructions`` are added.
    :param catalog: The Catalog that the order sells from.
    :returns: The text of a system message.
    """
    lines = [
        f'You are now taking the user\'s order from the menu "{catalog.name}", in step {step.name} of the Interview. '
        f'The user was asked: "{step.prompt}"',
        "Smarter keeps the cart and computes every price. Use the tools whose names start with "
        f"{FUNCTION_NAME_PREFIX}: look items up before you add them, add, change and remove lines as the user asks, "
        "and never state a price or an item that a tool didn't return.",
        "When an item has choices that the user hasn't made, e.g. a size, ask them. When a tool says what to correct, "
        "fix the call, or ask the user.",
        f"When the user says that they have everything, read the cart back to them, then call {CHECKOUT}.",
    ]
    if step.instructions:
        lines.append(step.instructions)
    text = "\n\n".join(lines)
    return text


class CartToolkit:
    """
    The cart tools of one run of an order Interview.

    :param run: The run, whose Interview's ``catalog`` the order sells from, and whose ``cart`` the tools change. The
        tools change the prompt's own run, in memory, and the prompt's harness queues its save when the prompt ends.
    :raises ValueError: If the run's Interview has no Catalog.
    """

    def __init__(self, run: InterviewSession):
        catalog = run.interview.catalog
        if catalog is None:
            raise ValueError(f"Interview {run.interview.name} has no catalog, so it has no cart.")
        self.run: InterviewSession = run
        self.catalog: Catalog = catalog
        self.checked_out = False
        """Whether a call checked the cart out, which ends the cart step."""

    @property
    def tools(self) -> list[SmarterDictType]:
        """
        Return the cart's function tools, as the OpenAI api expects them.

        :returns: One tool per entry of :data:`TOOLS`.
        """
        tools = []
        for name, (model, description) in TOOLS.items():
            tools.append(function_tool(name, description, model))
        return tools

    def is_cart_function(self, function_name: str) -> bool:
        """
        Return whether a function name is one of the cart's tools.

        :param function_name: The function that the LLM called.
        :returns: True for a cart tool.
        """
        return function_name in TOOLS

    def owns(self, function_name: str) -> bool:
        """
        Return whether a function is one of this toolkit's: see :class:`~smarter.apps.backoffice.llmtool.toolkit.Toolkit`.

        :param function_name: The function that the LLM called.
        :returns: True for one of the cart's tools.
        """
        return self.is_cart_function(function_name)

    def display_name(self, function_name: str) -> str:
        """
        Return a cart tool's function name, which is already the name that people see.

        :param function_name: The function that the LLM called.
        :returns: The function's name.
        """
        return function_name

    def resource_name(self, function_name: str) -> Optional[str]:
        """
        Return None: a cart's tools belong to the Interview's session, not to a resource.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def waits_for(self, function_name: str) -> ToolWait:
        """
        Return who must agree to a call before it runs: nobody, for a change to the person's own cart.

        :param function_name: The function that the LLM called.
        :returns: :attr:`~smarter.apps.backoffice.llmtool.toolkit.ToolWait.NONE`.
        """
        return ToolWait.NONE

    def budget_resource(self, function_name: str) -> Optional[str]:
        """
        Return None: no budget applies to a cart's call.

        :param function_name: The function that the LLM called.
        :returns: None.
        """
        return None

    def answer(self, function_name: str, arguments: SmarterDictType) -> ToolCallAnswer:
        """
        Answer a cart tool's call, charged to the order's Catalog, so that its usage reports count the calls of its carts.

        :param function_name: The function that the LLM called.
        :param arguments: The call's arguments.
        :returns: The result, and the Catalog's record locator.
        """
        output = self.call(function_name, arguments)
        result = ToolCallAnswer(output=output)
        result.resource_locators.append(self.catalog.record_locator)
        return result

    def cacheable(self, function_name: str, result: ToolCallAnswer) -> bool:
        """
        Return False: a cart's tool reads or changes one person's cart.

        :param function_name: The function that the LLM called.
        :param result: The call's result.
        :returns: False.
        """
        return False

    def call(self, function_name: str, arguments: Union[SmarterDictType, str, None] = None) -> JsonValue:
        """
        Answer a call of one of the cart's tools.

        :param function_name: The function that the LLM called.
        :param arguments: Its arguments, as a dict or a JSON string.
        :returns: The items found, for find_items, and otherwise a :class:`CartToolResult`, as JSON.
        """
        entry = TOOLS.get(function_name)
        if entry is None:
            return {"error": f"{function_name} is not a cart tool."}
        model, _ = entry
        try:
            request = model.model_validate(arguments_of(arguments))
        except (ValueError, ValidationError) as e:
            errors = [str(e)]
            if isinstance(e, ValidationError):
                errors = validation_errors(e)
            return self.result(INVALID, errors)
        try:
            spec = spec_of(self.catalog)
        except CatalogNotLoadedError as e:
            # the Catalog's source hasn't been read yet: the LLM tells the person that the menu isn't ready.
            return self.result(INVALID, [str(e)])
        if isinstance(request, CartItemSearch):
            found = find_items(spec, request)
            return found.model_dump(mode="json")
        return self.change(function_name, request, spec)

    def change(self, function_name: str, request: BaseModel, spec: SAMCatalogSpec) -> JsonValue:
        """
        Change the run's cart, or check it out.

        :param function_name: The function that the LLM called: any cart tool but find_items.
        :param request: Its validated arguments.
        :param spec: The Catalog's spec.
        :returns: A :class:`CartToolResult`, as JSON.
        """
        run = self.run
        cart = cart_of(run)
        if cart is None:
            cart = Cart(currency=self.catalog.currency)
        errors = self.apply(function_name, request, cart, spec)
        status = OK
        if errors:
            status = INVALID
        elif function_name == CHECKOUT:
            status = CHECKED_OUT
            self.checked_out = True
        # a checkout that a price change refused keeps the new prices, which the person is then told about.
        run.cart = cart.model_dump(mode="json")
        prompt_id = run.prompt_id  # type: ignore[attr-defined]
        logger.info("prompt %s: %s %s, cart of %s lines.", prompt_id, function_name, status, len(cart.lines))
        result = CartToolResult(status=status, errors=errors, cart=cart)  # type: ignore[arg-type]
        return result.model_dump(mode="json")

    def apply(self, function_name: str, request: BaseModel, cart: Cart, spec: SAMCatalogSpec) -> list[str]:
        """
        Apply one call to a cart.

        :param function_name: The function that the LLM called.
        :param request: Its validated arguments.
        :param cart: The cart, which changes only if the call is valid.
        :param spec: The Catalog's spec.
        :returns: What to correct, or nothing.
        """
        if isinstance(request, CartLineRequest):
            return add_line(cart, spec, request)
        if isinstance(request, CartLineChange):
            return change_line(cart, spec, request)
        if isinstance(request, CartLineRemoval):
            return remove_line(cart, request.lineId)
        if function_name == CHECKOUT:
            return checkout_errors(cart, spec)
        return []

    def result(self, status: str, errors: list[str]) -> JsonValue:
        """
        Return a result that changes nothing: the cart as it stands, with what to correct.

        :param status: The result's status.
        :param errors: What to correct.
        :returns: A :class:`CartToolResult`, as JSON.
        """
        cart: Optional[Cart] = cart_of(self.run)
        if cart is None:
            cart = Cart(currency=self.catalog.currency)
        result = CartToolResult(status=status, errors=errors, cart=cart)  # type: ignore[arg-type]
        return result.model_dump(mode="json")


__all__ = [
    "ADD_LINE",
    "CHANGE_LINE",
    "CHECKOUT",
    "FIND_ITEMS",
    "FUNCTION_NAME_PREFIX",
    "REMOVE_LINE",
    "TOOLS",
    "VIEW_CART",
    "CartNoArguments",
    "CartToolResult",
    "CartToolkit",
    "cart_instructions",
]
