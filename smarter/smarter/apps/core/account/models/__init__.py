"""
The Django models of the Account app: accounts, their users and contacts, their spending, and ownership.

Import every model from this package rather than from its modules.

**What it provides**

- **Accounts and users**: :class:`Account` is a container for users who belong together, such as a company, a
  department or a class section. A :class:`UserProfile` is one user's membership of one account, and an
  :class:`AccountContact` is a person whom the account's emails are sent to.
- **Ownership**: :class:`MetaDataWithOwnershipModel` is the base class of the models of most SAM kinds. It gives each
  row an owner, a UserProfile, and its managers filter rows by what a user may read or manage.
- **Spending**: a :class:`Charge` records what one use of a resource cost, priced by :class:`LLMPrices`. A
  :class:`Budget` limits the charges of the resources that it is attached to, and :func:`charge_authorization` enforces
  the limit.
- **Data exports**: a :class:`DataExport` tracks one use of Download My Data.

**How it works**

When Jane signs up, a UserProfile links her User to an Account, and an AccountContact is created with her email address.
An LLMClient that she creates belongs to her UserProfile. Each prompt creates charges for the LLMClient and for her
UserProfile, and either one's budget can refuse the next prompt.

``User`` is Django's own model, which this package exports for convenience.
"""

from django.contrib.auth.models import User

from .account import (
    Account,
    ResolvedUserType,
    get_resolved_user,
    is_authenticated_user,
    welcome_email_context,
)
from .account_contact import (
    SLACK_INVITATION_EMAIL,
    WELCOME_EMAIL,
    AccountContact,
    ContactEmail,
    contact_email_context,
    send_contact_email,
    unsubscribe_email_address,
    unsubscribe_token,
    unsubscribe_url,
    welcome_email_languages,
)
from .budget import (
    Budget,
    BudgetAction,
    BudgetPeriod,
    BudgetUnit,
    ResourceConstraint,
    ResourceLock,
    SmarterBudgetExceededError,
    SmarterChargeAuthorizationError,
    charge_authorization,
    evaluate_budgets,
    evaluate_resource_constraints,
)
from .charge import Actuals, AggregatedCharges, Charge, ChargeTypes, get_actuals
from .data_export import (
    DATA_EXPORT_STALE_AFTER,
    DataExport,
    DataExportStatus,
    DataExportStep,
)
from .llm_prices import LLMPrices, LLMPriceSource
from .metadata_with_ownership import (
    MetaDataWithOwnershipModel,
    MetaDataWithOwnershipModelManager,
    SmarterQuerySetWithPermissions,
)
from .user_profile import UserProfile, active_language, user_administers_account

__all__ = [
    "Account",
    "AccountContact",
    "Actuals",
    "Budget",
    "DATA_EXPORT_STALE_AFTER",
    "DataExport",
    "DataExportStatus",
    "DataExportStep",
    "BudgetAction",
    "BudgetPeriod",
    "BudgetUnit",
    "ResourceConstraint",
    "ResourceLock",
    "SmarterBudgetExceededError",
    "SmarterChargeAuthorizationError",
    "charge_authorization",
    "evaluate_budgets",
    "evaluate_resource_constraints",
    "get_actuals",
    "Charge",
    "AggregatedCharges",
    "ChargeTypes",
    "get_resolved_user",
    "is_authenticated_user",
    "UserProfile",
    "user_administers_account",
    "ResolvedUserType",
    "LLMPrices",
    "LLMPriceSource",
    "MetaDataWithOwnershipModel",
    "MetaDataWithOwnershipModelManager",
    "SmarterQuerySetWithPermissions",
    "User",
    "active_language",
    "welcome_email_context",
    "welcome_email_languages",
    "ContactEmail",
    "SLACK_INVITATION_EMAIL",
    "WELCOME_EMAIL",
    "contact_email_context",
    "send_contact_email",
    "unsubscribe_email_address",
    "unsubscribe_token",
    "unsubscribe_url",
]
