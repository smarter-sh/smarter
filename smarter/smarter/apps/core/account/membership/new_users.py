"""
Adding users to an account, with the ``create_user`` management command.

``manage.py create_user``, the web console's Add New User page (:mod:`smarter.apps.core.account.api.web.new_users`) and the
batch api (:mod:`smarter.apps.core.account.api.v1.views.batch_create_users`) all add a user with the one command:
the two apis call it with :func:`run_create_user`.

:func:`matching_user` is the rule for a user who exists already: a username and an email address that are both the
same user's are that person, e.g. a student who takes a second course. If only one of them is, it is someone else.
"""

from io import StringIO
from typing import Literal, Optional

from django.core.management import call_command

from smarter.apps.core.account.models import User


class UserConflictError(Exception):
    """
    The username or the email address of a new user is another user's.

    :param field: The one that is taken.
    :param user: The user who has it.
    """

    def __init__(self, field: Literal["username", "email"], user: User):
        self.field = field
        self.user = user
        label = "username" if field == "username" else "email address"
        super().__init__(f"The {label} belongs to another user.")


def matching_user(username: str, email: str) -> Optional[User]:
    """
    Return the existing user who has both this username and this email address, in any case.

    :param username: The username.
    :param email: The email address.
    :returns: The user, or None when nobody has either.
    :raises UserConflictError: If a user has one of them, but not the other.
    """
    by_username = User.objects.filter(username__iexact=username).first()
    by_email = User.objects.filter(email__iexact=email).first()
    if by_username is None and by_email is None:
        return None
    if by_username is None:
        raise UserConflictError("email", by_email)  # type: ignore[arg-type]
    if by_username != by_email:
        raise UserConflictError("username", by_username)
    return by_username


# pylint: disable=too-many-arguments
def run_create_user(
    *,
    account_number: str,
    username: str,
    email: str,
    first_name: str,
    last_name: str,
    password: Optional[str] = None,
    is_admin: bool = False,
    is_superuser: bool = False,
    language: Optional[str] = None,
    keep_existing: bool = False,
    is_account_admin: bool = False,
    is_test: bool = False,
    send_password_email: Optional[bool] = None,
) -> None:
    """
    Run ``manage.py create_user`` for an api.

    The command prints the user's name and email address. A server's output is its log, so the output is discarded.

    :param account_number: The number of the account that the user joins.
    :param username: The username.
    :param email: The email address.
    :param first_name: The first name.
    :param last_name: The last name.
    :param password: The password. Without one, a new user gets a random password.
    :param is_admin: Whether the user is staff.
    :param is_superuser: Whether the user is a superuser.
    :param language: The language of the user's emails, one of ``settings.LANGUAGES``.
    :param keep_existing: Whether to leave an existing user as they are, and only add them to the account.
    :param is_account_admin: Whether the user administers this account, and only this one.
    :param is_test: Whether their new profile in the account is a test's.
    :param send_password_email: Whether to email a new user their password. None is whether the platform's switch is on.
    :raises CommandError: If the user can't be created.
    """
    output = StringIO()
    call_command(
        "create_user",
        account_number=account_number,
        username=username,
        email=email,
        first_name=first_name,
        last_name=last_name,
        password=password or None,
        admin=is_admin,
        superuser=is_superuser,
        language=language,
        keep_existing=keep_existing,
        account_admin=is_account_admin,
        test=is_test,
        send_password_email=send_password_email,
        stdout=output,
        stderr=output,
    )


__all__ = ["UserConflictError", "matching_user", "run_create_user"]
