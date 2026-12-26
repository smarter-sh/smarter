"""
Generate the ``smarter`` command lines that emails and web pages display for users to copy.

Each command is a single line, because line continuation is not portable: the shells of macOS and Linux use a backslash,
and those of Windows do not.
"""

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments

API_KEY_PLACEHOLDER = "YOUR_API_KEY"
"""The placeholder displayed in place of an API key that has not been created yet."""


def cli_environment_flag() -> str:
    """
    Return the option that selects this platform's environment, if the ``smarter`` command requires one.

    The command locates a deployed platform by its domain, which ``smarter configure --root_domain`` saves. A platform
    that runs on a developer's computer has no domain, so every command must specify the environment explicitly.

    :returns: `` --environment local``, including the leading space, in the local environment, or else an empty string.
    """
    if smarter_settings.environment == SmarterEnvironments.LOCAL:
        return " --environment local"
    return ""


def cli_configure_command(account_number: str, api_key: str = API_KEY_PLACEHOLDER) -> str:
    """
    Return the ``smarter configure`` command that saves an API key.

    The command omits the username, which is not required, and which released versions of the cli reject if it contains
    an ``@`` or a period.

    :param account_number: The number of the account to which the API key belongs.
    :param api_key: The API key, which must never be logged, or :data:`API_KEY_PLACEHOLDER`.
    :returns: The command.
    """
    environment_flag = cli_environment_flag()
    words = ["smarter configure"]
    if environment_flag:
        words.append(environment_flag.strip())
    else:
        words.append(f"--root_domain {smarter_settings.environment_platform_domain}")
    words.append(f"--account_number {account_number}")
    words.append(f"--api_key {api_key}")
    return " ".join(words)


def cli_check_command() -> str:
    """
    Return the command that verifies the saved API key, by displaying the user and account to which it belongs.

    :returns: The command.
    """
    return f"smarter whoami{cli_environment_flag()}"


__all__ = ["API_KEY_PLACEHOLDER", "cli_check_command", "cli_configure_command", "cli_environment_flag"]
