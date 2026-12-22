"""
What the LLM does for an Interview: it grades a quiz's written answers, fills a step in when the person reaches it,.

and fills an order's cart.

An Interview runs on Smarter's own logic, so that it asks the same steps, in the same order, of everyone, and records
answers that a program can trust. The LLM does only the work that needs a reader of words, and each time Smarter checks
what it returns:

- :mod:`~smarter.apps.frontoffice.interview.llm.grading`: the points that a quiz's ``text`` answer earns against the step's
  rubric. Smarter reads only a number from the reply, and keeps it between 0 and the step's points.
- :mod:`~smarter.apps.frontoffice.interview.llm.generation`: the options or the text of a step with ``generate``, which the LLM
  may look up with the LLMClient's tools. Smarter checks them as it checks a manifest's own, and falls back to the
  manifest's when they don't fit.
- :mod:`~smarter.apps.frontoffice.interview.llm.cart`: the tools with which the LLM fills an order's cart from a Catalog, during
  a ``cart`` step. Smarter checks every change against the Catalog, computes every price, and saves the cart itself.

Grading and generation build the requests and read the replies. The harness sends them with the LLMClient's own
model, and charges their tokens with Smarter's reply: see
:class:`~smarter.apps.backoffice.provider.services.text_completion.lib.openai_compatible_harness.interview_generation.InterviewGenerationMixin`.
An address field's sorting, which the LLM also does, lives with its format, in
:mod:`smarter.apps.frontoffice.interview.formats.addresses`.

Every public name is imported here too, so that callers may import from ``smarter.apps.frontoffice.interview.llm``.
"""

from smarter.apps.frontoffice.interview.llm.cart import (
    ADD_LINE,
    CHANGE_LINE,
    CHECKOUT,
    FIND_ITEMS,
    FUNCTION_NAME_PREFIX,
    REMOVE_LINE,
    TOOLS,
    VIEW_CART,
    CartNoArguments,
    CartToolkit,
    CartToolResult,
    cart_instructions,
)
from smarter.apps.frontoffice.interview.llm.generation import (
    FILL_STEP,
    GENERATOR_INSTRUCTIONS,
    fallback_step,
    fill_parameters,
    fill_tool,
    generated_step,
    generation_instructions,
)
from smarter.apps.frontoffice.interview.llm.grading import (
    GRADER_INSTRUCTIONS,
    grading_messages,
    points_from,
)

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
    "FILL_STEP",
    "GENERATOR_INSTRUCTIONS",
    "GRADER_INSTRUCTIONS",
    "fallback_step",
    "fill_parameters",
    "fill_tool",
    "generated_step",
    "generation_instructions",
    "grading_messages",
    "points_from",
]
