"""
The ``smarter`` commands that people copy from an email or a web page to set up the CLI on their computer.

Before someone can use the ``smarter`` command line, they must save their API key in it. The command to do so depends on
the platform, on the account and on the key, and a beginner who has to assemble it from documentation makes mistakes.
Smarter therefore displays the complete command, ready to be copied. The email that brings a student their API key has
it, and so does the App Builder in the web console.

**What it provides**

- :func:`cli_configure_command` returns the command that saves an API key.
- :func:`cli_check_command` returns the command that verifies it, by displaying the user and account of the key.
- :func:`cli_environment_flag` returns the option that both need for a platform on a developer's own computer.

**How it works**

For example, on the platform ``platform.example.com``, :func:`cli_configure_command` returns the following command for
the account ``1234-5678-9012``. The placeholder stands for a key that doesn't exist yet::

    smarter configure --root_domain platform.example.com --account_number 1234-5678-9012 --api_key YOUR_API_KEY

**Rules**

- Each command is a single line, because line continuation isn't portable: the shells of macOS and Linux use a
  backslash, and those of Windows don't.
- A command that contains a real key must never be logged.
"""

from smarter.common.conf import smarter_settings
from smarter.common.const import SmarterEnvironments

API_KEY_PLACEHOLDER = "YOUR_API_KEY"
"""The text that a command displays in place of an API key that hasn't been created yet."""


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
