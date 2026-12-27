"""
Adding users to an account: one path for the command line, the web console and the batch API.

A user can be added with ``manage.py create_user``, on the web console's Add New User page
(:mod:`smarter.apps.core.account.api.web.new_users`), or with the batch API
(:mod:`smarter.apps.core.account.api.v1.views.batch_create_users`). All of them run the ``create_user`` command, so that
passwords, emails and API keys are handled in one place.

**What it provides**

- :func:`run_create_user` runs the command on behalf of an API, and discards its output, which contains personal data.
- :func:`matching_user` decides whether a new user is a person who already has a user. A username and an email address
  that both belong to one user identify that person, e.g. a student who takes a second course. If only one of them
  matches, the new user is someone else, and :class:`UserConflictError` is raised.
"""

from io import StringIO
from typing import Literal, Optional

from django.core.management import call_command

from smarter.apps.core.account.models import User


class UserConflictError(Exception):
    """
    The username or the email address of a new user already belongs to a different user.

    :func:`matching_user` raises it when an existing user has one of the two, but not the other. The user can't be
    created: the ``create_user`` command fails with a ``CommandError``, and the web console's Add New User page reports
    the conflict. The message says which value is taken, and doesn't name the user who has it.

    :param field: The value that is taken: ``username`` or ``email``.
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
    Run ``manage.py create_user`` for an API.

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
    :param keep_existing: Whether to leave an existing user unchanged, and only add them to the account.
    :param is_account_admin: Whether the user administers this account, and only this one.
    :param is_test: Whether the user's new profile in the account is marked as a test profile.
    :param send_password_email: Whether to email a new user their password. None follows the platform's waffle switch.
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
