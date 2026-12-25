"""
The commands of the ``smarter`` command-line interface that a person copies from an email or a page.

Each is one line, which works in every shell: macOS and Linux continue a line with a backslash, and Windows doesn't.
"""

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments

API_KEY_PLACEHOLDER = "YOUR_API_KEY"
"""What stands for the key in a command that is shown before there is one."""


def cli_environment_flag() -> str:
    """
    Return the flag that points the ``smarter`` command at this platform, with the space before it.

    The command finds a deployed platform by its domain, which ``smarter configure --root_domain`` saves. A
    developer's own platform has no domain, so each command names it.

    :returns: `` --environment local`` on a developer's computer, or an empty string.
    """
    if smarter_settings.environment == SmarterEnvironments.LOCAL:
        return " --environment local"
    return ""


def cli_configure_command(account_number: str, api_key: str = API_KEY_PLACEHOLDER) -> str:
    """
    Return the ``smarter configure`` command that saves a key, ready to paste.

    It leaves the username out, because the command needs none, and released versions refuse one with an ``@`` or a dot.

    :param account_number: The number of the account that the key acts in.
    :param api_key: The key itself, which nothing logs, or :data:`API_KEY_PLACEHOLDER`.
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
    Return the command that says whose key was saved.

    :returns: The command.
    """
    return f"smarter whoami{cli_environment_flag()}"


__all__ = ["API_KEY_PLACEHOLDER", "cli_check_command", "cli_configure_command", "cli_environment_flag"]
