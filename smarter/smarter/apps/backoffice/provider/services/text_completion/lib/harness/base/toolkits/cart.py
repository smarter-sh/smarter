"""Offer the LLM the cart's tools, while an order Interview's cart step waits for the person to check out."""

from smarter.apps.backoffice.prompt.receivers import (
    llm_tool_presented,
)

from .vectorsearches import (
    VectorsearchToolsMixin,
)


class CartToolsMixin(VectorsearchToolsMixin):
    """Offer the LLM the cart's tools, which Smarter answers itself."""

    def handle_cart(self) -> None:
        """
        Offer the LLM the cart's tools, while an order Interview's cart step waits.

        The tools look items up in the order's Catalog, change the person's cart, and check it out: see
        :mod:`smarter.apps.frontoffice.interview.llm.cart`. Smarter answers them itself, so they cost nothing but the LLM's tokens.

        :returns: None
        :rtype: None
        """
        toolkit = self.cart_toolkit
        if toolkit is None:
            return
        if self.tools is None:
            self.tools = []
        if self.available_functions is None:
            self.available_functions = {}
        for tool in toolkit.tools:
            self.tools.append(tool)
            self.available_functions[tool["function"]["name"]] = toolkit.call
            llm_tool_presented.send(sender=self.handle_cart, tool=tool, plugin=None)
        self.append_note(f"Smarter added the cart tools of Catalog {toolkit.catalog.name}.")


__all__ = ["CartToolsMixin"]
