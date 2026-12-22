"""The charges for the tokens that a prompt uses."""

from smarter.apps.backoffice.provider.services.text_completion.lib.chat_provider_base.state import (
    ProviderState,
)
from smarter.common.exceptions import SmarterValueError


class ProviderCharges(ProviderState):
    """Charges the resources of a prompt, and its user, for the tokens of a response."""

    def _create_charge_by_type(self, resource_locators: list[str], charge_type: str, charge_user: bool = True) -> None:
        """
        Create a charge record based on the charge type.

        This method
        uses the internal db_create_charge_record method to create a charge
        record in the database.

        :param resource_locators: The resources to charge.
        :type resource_locators: list[str]
        :param charge_type: The type of charge (e.g., prompt completion, tool, plugin).
        :type charge_type: str
        :param charge_user: Whether to charge the user and the account too. See ``db_create_charge_record``.
        :type charge_user: bool

        :returns: None
        :rtype: None
        """
        if not resource_locators:
            raise SmarterValueError(f"{self.formatted_class_name}: resource_locators must be provided")
        if self.completion_tokens is None or self.prompt_tokens is None or self.total_tokens is None:
            raise SmarterValueError(
                f"{self.formatted_class_name}: completion_tokens, prompt_tokens, and total_tokens must be set before creating a charge."
            )
        self.db_create_charge_record(
            resource_locators=resource_locators,
            charge_type=charge_type,
            completion_tokens=self.completion_tokens,
            prompt_tokens=self.prompt_tokens,
            total_tokens=self.total_tokens,
            charge_user=charge_user,
        )


__all__ = ["ProviderCharges"]
