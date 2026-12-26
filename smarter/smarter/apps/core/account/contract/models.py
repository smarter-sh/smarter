"""
Pydantic models of the account data in the REST api's responses: accounts, users, profiles, contacts and owners.

Smarter publishes the models as JSON Schemas in the api's OpenAPI document, from which the SDKs and other clients learn
what a response contains. The models describe existing output, so changing a field changes the published api.

**The owner of a resource**

A resource that a user owns, such as an LLMClient or a plugin, is returned with its owner as an
:class:`AccountApiUserProfile`, which contains the owner's username and email address (:class:`AccountApiUser`) and the
number of their account (:class:`AccountApiAccount`). It is the output of
:class:`smarter.apps.core.account.serializers.UserProfileSerializer`.

**The accounts api**

``/api/v1/accounts/``, which only superusers may call, returns accounts (:class:`AccountApiAccountDetail`), users
(:class:`AccountApiUserDetail`), user profiles (:class:`AccountApiProfile`) and account contacts
(:class:`AccountApiContact`). They are the outputs of :class:`smarter.apps.core.account.serializers.AccountSerializer`,
``UserSerializer`` and ``AccountContactSerializer``.

**Rules**

- The models forbid extra fields, so that the api returns exactly what they declare.
- Each model's ``from_model()`` creates it from the Django model's row.
"""

from datetime import datetime
from typing import TYPE_CHECKING, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from smarter.lib.typing import required

if TYPE_CHECKING:
    from smarter.apps.core.account.models import Account, AccountContact, UserProfile
    from smarter.apps.core.account.models import User as UserModel


MetaDataApiAnnotations = Optional[dict[str, str]]
"""
A resource's annotations: a map of keys to string values, as in Kubernetes, or None if it has none.

An example is ``{"example.com/crm-account-id": "A-10042"}``. The type is that of ``MetaDataModel.annotations``.
"""


class AccountApiModel(BaseModel):
    """
    The base class of the account data that the Smarter api returns, which defines how it is written as JSON.

    - JSON names are camelCase, e.g. ``accountNumber``, although the Python fields are snake_case, e.g.
      ``account_number``. A model can be created with either.
    - Extra fields are forbidden. A response that contains an undeclared field is an error, so clients can rely on the
      schema.

    The class has no fields of its own, and no response consists of it alone.
    """

    model_config = ConfigDict(
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        serialize_by_alias=True,
    )


class AccountApiUser(AccountApiModel):
    """
    The username and email address of the user who owns a resource.

    It is the ``user`` part of an ``AccountApiUserProfile``, which the api includes with each resource, so that a client
    can show who owns it. It contains only what is needed for that. ``AccountApiUserDetail`` describes a user in full.

    **Fields**

    - ``username``: the name with which the user is identified on the platform. It can be an email address.
    - ``email``: the user's email address, or null.
    """

    username: str = Field(..., description="User.username.")
    email: Optional[str] = Field(None, description="User.email.")

    @classmethod
    def from_model(cls, user: "UserModel") -> "AccountApiUser":
        """
        Return the contract's model of a user, as the owner of a resource.

        :param user: The user's row.
        :returns: The model.
        """
        return cls(username=user.username, email=user.email)


class AccountApiAccount(AccountApiModel):
    """
    The account to which a resource or a user belongs, identified by its account number.

    An account is a container for people and what they create. It can stand for a company, a functional area such as
    marketing, a section of a course, or any other organizational unit.

    The api includes it wherever a response refers to an account without describing it, such as in the owner of a
    resource (``AccountApiUserProfile``) and in an account contact (``AccountApiContact``). ``AccountApiAccountDetail``
    describes an account in full.

    **Fields**

    - ``accountNumber``: the number that identifies the account to people and in api requests, e.g. ``1234-5678-9012``.
    """

    account_number: str = Field(..., description="Account.account_number, e.g. 1234-5678-9012.")

    @classmethod
    def from_model(cls, account: "Account") -> "AccountApiAccount":
        """
        Return the contract's model of an account, as the owner of a resource.

        :param account: The account's row.
        :returns: The model.
        :raises ValueError: If the account has no account number.
        """
        account_number = required(account.account_number, f"account {account.pk} account_number")
        return cls(account_number=account_number)


class AccountApiUserProfile(AccountApiModel):
    """
    The owner of a resource: a user, and the account in which the user owns it.

    A person can work in several accounts, for example a consultant with one for each client, or a student with one for
    each course. What they create belongs to them in one of these accounts, so the user alone doesn't identify the
    owner.

    Every resource that a user owns, such as an LLMClient, a plugin or a Secret, is returned by the api with its owner
    in this form.

    **Fields**

    - ``user``: the user's username and email address.
    - ``account``: the account's number.

    ``AccountApiProfile`` describes the same membership in full, for administrators.
    """

    user: AccountApiUser
    account: AccountApiAccount

    @classmethod
    def from_model(cls, user_profile: "UserProfile") -> "AccountApiUserProfile":
        """
        Return the contract's model of a resource's owner.

        :param user_profile: The user profile's row. Its ``user`` and ``account`` should be fetched with it, to avoid
            two more queries.
        :returns: The model.
        """
        return cls(
            user=AccountApiUser.from_model(user_profile.user),
            account=AccountApiAccount.from_model(user_profile.account),
        )


class AccountApiAccountDetail(AccountApiModel):
    """
    An account: a container for a group of people, the resources that they create, and what those cost.

    An account can stand for any organizational unit, such as a company, one of its functional areas, e.g. marketing or
    legal, or one section of a course at a university. Its users are the members of that unit. The LLMClients, plugins,
    Secrets and other resources that they create belong to the account, and are kept separate from those of other
    accounts.

    ``/api/v1/accounts/``, which only superusers may call, returns it for each account. Other responses refer to an
    account with an ``AccountApiAccount``, which contains only its number.

    **Fields**

    - ``id``, ``hashedId`` and ``accountNumber`` all identify the account. The number, e.g. ``1234-5678-9012``, is the
      one that people use. The ``id`` is used in the paths of the api, and the ``hashedId`` in the web console's urls.
    - ``name``, ``description``, ``version``, ``tags`` and ``annotations``: the metadata that every Smarter resource
      has.
    - ``companyName``, ``phoneNumber`` and the address fields: the name of the organizational unit, which need not be a
      company, and its contact details.
    - ``language``, ``timezone`` and ``currency``: the account's preferences.
    - ``isDefaultAccount``: whether it is the platform's default account.
    - ``useSharedResources``: whether the account's users may use resources that other accounts share.
    - ``hasStudents``: whether the account is for a course, whose users are students.
    - ``isActive``: whether the account is in use. The Providers of an inactive account refuse prompts.
    """

    id: int = Field(..., description="The row's primary key.")
    hashed_id: str = Field(..., description="The account's hashed id, e.g. rMTAwMDAwMQx.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    name: str = Field(..., description="MetaDataModel.name.")
    description: Optional[str] = Field(None, description="MetaDataModel.description.")
    version: Optional[str] = Field(None, description="MetaDataModel.version, e.g. 1.0.0.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    annotations: MetaDataApiAnnotations = Field(None, description="MetaDataModel.annotations.")
    account_number: Optional[str] = Field(None, description="Account.account_number, e.g. 1234-5678-9012.")
    is_default_account: bool = Field(..., description="Account.is_default_account.")
    company_name: str = Field(..., description="Account.company_name.")
    phone_number: Optional[str] = Field(None, description="Account.phone_number.")
    address1: Optional[str] = Field(None, description="Account.address1.")
    address2: Optional[str] = Field(None, description="Account.address2.")
    city: Optional[str] = Field(None, description="Account.city.")
    state: Optional[str] = Field(None, description="Account.state.")
    postal_code: Optional[str] = Field(None, description="Account.postal_code.")
    country: Optional[str] = Field(None, description="Account.country.")
    language: Optional[str] = Field(None, description="Account.language, e.g. EN.")
    timezone: Optional[str] = Field(None, description="Account.timezone, e.g. America/Denver.")
    currency: Optional[str] = Field(None, description="Account.currency, e.g. USD.")
    use_shared_resources: bool = Field(
        ..., description="Account.use_shared_resources: whether it may use what other accounts share."
    )
    has_students: bool = Field(
        ..., description="Account.has_students: whether it is a course's account, whose users are students."
    )
    is_active: bool = Field(..., description="Account.is_active.")

    @classmethod
    def from_model(cls, account: "Account") -> "AccountApiAccountDetail":
        """
        Return the contract's model of an account.

        :param account: The account's row.
        :returns: The model.
        """
        return cls(
            id=account.pk,
            hashed_id=account.hashed_id,
            created_at=account.created_at,
            updated_at=account.updated_at,
            name=account.name,
            description=account.description,
            version=account.version,
            tags=[tag.name for tag in account.tags.all()],
            annotations=account.annotations,
            account_number=account.account_number,
            is_default_account=account.is_default_account,
            company_name=account.company_name,
            phone_number=account.phone_number,
            address1=account.address1,
            address2=account.address2,
            city=account.city,
            state=account.state,
            postal_code=account.postal_code,
            country=account.country,
            language=account.language,
            timezone=account.timezone,
            currency=account.currency,
            use_shared_resources=account.use_shared_resources,
            has_students=account.has_students,
            is_active=account.is_active,
        )


class AccountApiUserDetail(AccountApiModel):
    """
    A user of the platform: a person who can sign in to Smarter, such as an employee, a teacher or a student.

    A user can belong to several accounts. What a user can do in each of them is described by the ``AccountApiProfile``
    that they have there. The password is never returned.

    The accounts api, ``/api/v1/accounts/``, which only superusers may call, returns it for each user of an account, and
    as the ``user`` of an ``AccountApiProfile``. Other responses identify a user with an ``AccountApiUser``.

    **Fields**

    - ``id``: the user's primary key, which the paths of the api use.
    - ``username``, ``firstName``, ``lastName`` and ``email``: who the user is. The names and the email address can be
      empty.
    - ``isStaff``: whether the user administers all of the accounts that they belong to, and may open the Django admin.
      To make a user the administrator of one account only, the profile has ``isAccountAdmin``.
    - ``isSuperuser``: whether the user administers the whole platform.
    """

    id: int = Field(..., description="The row's primary key.")
    username: str = Field(..., description="User.username.")
    first_name: str = Field("", description="User.first_name.")
    last_name: str = Field("", description="User.last_name.")
    email: str = Field("", description="User.email.")
    is_staff: bool = Field(
        ..., description="User.is_staff: staff, who administer each of their accounts and may open the Django admin."
    )
    is_superuser: bool = Field(..., description="User.is_superuser: whether the user administers the platform.")

    @classmethod
    def from_model(cls, user: "UserModel") -> "AccountApiUserDetail":
        """
        Return the contract's model of a user.

        :param user: The user's row.
        :returns: The model.
        """
        return cls(
            id=user.pk,
            username=user.username,
            first_name=user.first_name,
            last_name=user.last_name,
            email=user.email,
            is_staff=user.is_staff,
            is_superuser=user.is_superuser,
        )


class AccountApiProfile(AccountApiModel):
    """
    A user's membership of an account, which determines whose resources the user works with, and their role there.

    For example, an instructor who teaches two sections of a course has one account for each section, and so two
    profiles. The resources that the instructor creates belong to one profile or the other.

    The accounts api, ``/api/v1/accounts/``, which only superusers may call, returns it. In other responses the same
    membership appears as an ``AccountApiUserProfile``, which contains only what identifies it.

    **Fields**

    - ``user`` and ``account``: who the member is, and the number of the account.
    - ``isAccountAdmin``: whether the user administers this account, and no other, without access to the Django admin.
    - ``profileImage``: the url of an image that the user uploaded, or null.
    - ``profileImageUrl``: the url of the image that Google or GitHub supplied, or null. If both exist, ``profileImage``
      takes precedence.
    - ``isTest``: whether an automated test created the profile.
    - ``name``, ``description``, ``version``, ``tags`` and ``annotations``: the metadata that every Smarter resource
      has.
    """

    id: int = Field(..., description="The row's primary key.")
    hashed_id: str = Field(..., description="The user profile's hashed id.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    name: str = Field(..., description="MetaDataModel.name.")
    description: Optional[str] = Field(None, description="MetaDataModel.description.")
    version: Optional[str] = Field(None, description="MetaDataModel.version, e.g. 1.0.0.")
    tags: list[str] = Field(default_factory=list, description="MetaDataModel.tags, by name.")
    annotations: MetaDataApiAnnotations = Field(None, description="MetaDataModel.annotations.")
    user: AccountApiUserDetail = Field(..., description="UserProfile.user.")
    account: AccountApiAccount = Field(..., description="UserProfile.account.")
    profile_image_url: Optional[str] = Field(
        None, description="UserProfile.profile_image_url: the image that the oauth provider supplied."
    )
    profile_image: Optional[str] = Field(
        None,
        description="UserProfile.profile_image: the url of the image that the user uploaded, which takes precedence.",
    )
    is_test: bool = Field(..., description="UserProfile.is_test: whether a test created it.")
    is_account_admin: bool = Field(
        False,
        description=(
            "UserProfile.is_account_admin: whether the user administers this account, and only this one, without "
            "access to the Django admin site."
        ),
    )

    @classmethod
    def from_model(cls, user_profile: "UserProfile") -> "AccountApiProfile":
        """
        Return the contract's model of a user profile.

        :param user_profile: The user profile's row. Its ``user`` and ``account`` should be fetched with it, to avoid
            two more queries.
        :returns: The model.
        """
        return cls(
            id=user_profile.pk,
            hashed_id=user_profile.hashed_id,
            created_at=user_profile.created_at,
            updated_at=user_profile.updated_at,
            name=user_profile.name,
            description=user_profile.description,
            version=user_profile.version,
            tags=[tag.name for tag in user_profile.tags.all()],
            annotations=user_profile.annotations,
            user=AccountApiUserDetail.from_model(user_profile.user),
            account=AccountApiAccount.from_model(user_profile.account),
            profile_image_url=user_profile.profile_image_url,
            profile_image=user_profile.avatar_url if user_profile.profile_image else None,
            is_test=user_profile.is_test,
            is_account_admin=user_profile.is_account_admin,
        )


class AccountApiContact(AccountApiModel):
    """
    A person whom Smarter emails about an account, and which emails they have received.

    Contacts are often the account's users, but can also be people who never sign in, such as a department's manager or
    the person who approves its invoices.

    The accounts api, ``/api/v1/accounts/``, which only superusers may call, returns it. A contact is identified by
    their email address, and doesn't have to be a user of the platform.

    A new contact receives the welcome email. Some days later they may receive an invitation to the Slack workspace, if
    the platform sends these. A person can unsubscribe from both emails with the link that each contains.

    **Fields**

    - ``account``: the number of the account.
    - ``firstName``, ``lastName``, ``email`` and ``phone``: who the contact is.
    - ``isPrimary``: whether this is the account's main contact.
    - ``welcomed`` and ``welcomedAt``: whether, and when, the welcome email was sent. A contact who was welcomed before
      the date was recorded has no ``welcomedAt``.
    - ``slackInvitedAt``: when the Slack invitation was sent, or null.
    - ``unsubscribedAt``: when the person unsubscribed from the welcome and Slack invitation emails, or null.
    - ``isTest``: whether an automated test created the contact.
    """

    id: int = Field(..., description="The row's primary key.")
    account: AccountApiAccount = Field(..., description="AccountContact.account.")
    created_at: Optional[datetime] = Field(None, description="TimestampedModel.created_at.")
    updated_at: Optional[datetime] = Field(None, description="TimestampedModel.updated_at.")
    first_name: str = Field(..., description="AccountContact.first_name.")
    last_name: str = Field(..., description="AccountContact.last_name.")
    email: str = Field(..., description="AccountContact.email.")
    phone: Optional[str] = Field(None, description="AccountContact.phone.")
    is_primary: bool = Field(..., description="AccountContact.is_primary: whether it is the account's main contact.")
    is_test: bool = Field(..., description="AccountContact.is_test: whether a test created it.")
    welcomed: bool = Field(..., description="AccountContact.welcomed: whether it was sent the welcome email.")
    welcomed_at: Optional[datetime] = Field(
        None, description="AccountContact.welcomed_at: when it was sent the welcome email, if ever."
    )
    slack_invited_at: Optional[datetime] = Field(
        None,
        description="AccountContact.slack_invited_at: when its email address was sent the Slack invitation, if ever.",
    )
    unsubscribed_at: Optional[datetime] = Field(
        None,
        description="AccountContact.unsubscribed_at: when its email address unsubscribed from the welcome and Slack invitation emails, if it did.",
    )

    @classmethod
    def from_model(cls, contact: "AccountContact") -> "AccountApiContact":
        """
        Return the contract's model of an account contact.

        :param contact: The contact's row. Its ``account`` should be fetched with it, to avoid another query.
        :returns: The model.
        """
        return cls(
            id=contact.pk,
            account=AccountApiAccount.from_model(contact.account),
            created_at=contact.created_at,
            updated_at=contact.updated_at,
            first_name=contact.first_name,
            last_name=contact.last_name,
            email=contact.email,
            phone=contact.phone,
            is_primary=contact.is_primary,
            is_test=contact.is_test,
            welcomed=contact.welcomed,
            welcomed_at=contact.welcomed_at,
            slack_invited_at=contact.slack_invited_at,
            unsubscribed_at=contact.unsubscribed_at,
        )


ACCOUNT_API_MODELS = (AccountApiAccountDetail, AccountApiUserDetail, AccountApiProfile, AccountApiContact)
"""The models whose JSON Schemas are published in the OpenAPI document of the Smarter api."""


__all__ = [
    "ACCOUNT_API_MODELS",
    "AccountApiAccount",
    "AccountApiAccountDetail",
    "AccountApiContact",
    "AccountApiModel",
    "AccountApiProfile",
    "AccountApiUser",
    "AccountApiUserDetail",
    "AccountApiUserProfile",
    "MetaDataApiAnnotations",
]
