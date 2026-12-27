"""
The ``email_job_log`` command: how an operator learns the outcome of a Kubernetes Job without reading its log.

The Helm chart's init Job, which runs at each installation and upgrade, and its scheduled database backup Job write
their output to a file, and run this command last. It emails the log, and can also post the outcome to a Slack channel.

**What it sends**

- **The outcome**: the job's name, and whether the job succeeded.
- **The summary**, if ``--summary`` names a file: a short text at the top of the message, e.g. the name, size and
  location of the file that the backup Job saved.
- **The complete log**, as an attachment of the email, and as a file in the thread of the Slack message.

**How it works**

1. :func:`redact` removes the values of the environment variables that look like credentials from the log and the
   summary.
2. A log of at most ``--max-attachment-bytes`` is attached to the email. A larger one would exceed the size limit of the
   mail server, so :func:`save_public` saves it to the platform's default file storage, and the email links to it. That
   storage is public (an S3 bucket with a ``public-read`` ACL, served by the CDN), so the file has a name that cannot be
   guessed. If the log cannot be saved, the email contains its last ``--lines`` lines.
3. ``infrastructure.email`` sends the email to ``--to``, by default the platform's admin,
   ``smarter_settings.platform_email_admin``. The admin also receives a blind copy of an email to anyone else.
4. If ``--slack-channel`` is given, :meth:`Command.post_to_slack` posts the outcome with ``infrastructure.slack``,
   whether or not the email was sent. If the log cannot be uploaded, e.g. because the bot lacks the scope
   ``files:write``, the thread receives the last lines that fit in a message, and the link to the log if it was saved to
   public storage.

**Rules**

- **The command does not change the outcome of the job.** A failure to email or post is logged and reported, but does
  not affect the exit status.
- **Text from the job is escaped** before it is posted to Slack, so that it cannot mention anyone, e.g. with
  ``<!channel>``.
- **Slack is optional.** Without ``SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN``, nothing is posted.

.. code-block:: console

    python manage.py email_job_log --file /tmp/job.log --job smarter-job-init --status 1
    python manage.py email_job_log --file /tmp/backup.log --summary /tmp/backup-summary.txt --job smarter-mysql-backup
    python manage.py email_job_log --file /tmp/job.log --job smarter-job-init --slack-channel smarter
"""

import html
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urljoin

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.utils.text import slugify

from smarter.apps.core.infrastructure.services import EmailAttachment, infrastructure
from smarter.common.conf import smarter_settings
from smarter.common.helpers.text_helpers import escape
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.django.validators import SmarterValidator

logger = logging.getSmarterLogger(__name__)

SECRET_ENV_NAME = re.compile(r"PASSWORD|SECRET|TOKEN|KEY", re.IGNORECASE)
"""
The words by which :func:`redact` recognizes an environment variable that contains a credential.

The values of the variables whose names contain one of them are removed from the log.
"""

MIN_SECRET_LENGTH = 6
"""
The minimum length of a value that is redacted, in characters.

A shorter value, e.g. a port number, occurs so often in a log by chance that redacting it would make the log unreadable.
"""

REDACTED = "********"

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
"""
The size of the largest log that is attached to the email, in bytes, unless ``--max-attachment-bytes`` gives another.

Base64 encoding adds a third to the size of an attachment, and AWS Simple Email Service accepts messages of up to 10 MB.
"""

STORAGE_FOLDER = "job-logs"
"""The folder of the default file storage that holds logs too large to attach."""

SLACK_TAIL_CHARACTERS = 3500
"""The most characters of the log's last lines that are posted to Slack when the log cannot be uploaded.

Slack shortens a message's text after 4,000 characters.
"""


def secret_values() -> list[str]:
    """
    Return the values of the environment variables that look like credentials, longest first.

    A variable looks like a credential if its name contains ``PASSWORD``, ``SECRET``, ``TOKEN`` or ``KEY``. Values
    shorter than :data:`MIN_SECRET_LENGTH` are excluded, because they also occur in ordinary text.

    :returns: The values. A longer value precedes a shorter one that it contains, so that it is redacted completely.
    """
    values = {
        value for name, value in os.environ.items() if SECRET_ENV_NAME.search(name) and len(value) >= MIN_SECRET_LENGTH
    }
    return sorted(values, key=len, reverse=True)


def redact(text: str) -> str:
    """
    Replace each value of :func:`secret_values` in a text with :data:`REDACTED`.

    :param text: The text, e.g. a job's log.
    :returns: The redacted text.
    """
    for value in secret_values():
        text = text.replace(value, REDACTED)
    return text


def read_summary_text(filename: str) -> str:
    """
    Read and redact the summary of a job, from the file that ``--summary`` names.

    A missing file is logged and ignored, because a job that fails may not have written its summary.

    :param filename: The path of the file, or empty if the job has no summary.
    :returns: The summary, or an empty string if there is none.
    """
    if not filename:
        return ""
    try:
        return redact(Path(filename).read_text(encoding="utf-8", errors="replace")).strip()
    except OSError as e:
        logger.warning("could not read the summary %s: %s", filename, e)
        return ""


def slack_code_block(text: str) -> str:
    """
    Format text as a code block in Slack's ``mrkdwn``, and escape it.

    :param text: The text, e.g. the last lines of a log.
    :returns: The code block. Three consecutive backticks in the text are separated, so that they do not end the block.
    """
    return "```\n" + escape(text).replace("```", "`\u200b``") + "\n```"


def slack_tail(log: list[str], limit: int = SLACK_TAIL_CHARACTERS) -> list[str]:
    """
    Return the last lines of a log that fit in a Slack message after they are escaped.

    :param log: The lines of the log.
    :param limit: The maximum number of characters, after escaping, including newlines.
    :returns: The lines, in their original order. If the last line alone is too long, only the end of it is returned.
    """
    tail: list[str] = []
    size = 0
    for line in reversed(log):
        size += len(escape(line)) + 1
        if size > limit:
            break
        tail.append(line)
    if not tail and log:
        # an escaped character is at most five characters, e.g. &amp;
        end = log[-1][-limit:]
        tail = [end if len(escape(end)) <= limit else log[-1][-(limit // 5) :]]
    return list(reversed(tail))


def save_public(filename: str, content: bytes) -> str:
    """
    Save a file to the platform's default file storage, and return its public URL.

    The default file storage is an S3 bucket whose objects are ``public-read`` and served by the
    CDN, or, without AWS, the local file system. The file's name ends with a random token, so that
    its URL cannot be guessed.

    :param filename: The file's name, e.g. ``smarter-job-init-20261015T120000Z.txt``.
    :param content: The file's contents.
    :returns: The file's absolute URL.
    :raises Exception: If the file cannot be saved.
    """
    stem, dot, suffix = filename.rpartition(".")
    name = f"{STORAGE_FOLDER}/{stem}-{secrets.token_urlsafe(16)}{dot}{suffix}"
    name = default_storage.save(name, ContentFile(content))
    url = default_storage.url(name)
    # FileSystemStorage's url is relative.
    return url if SmarterValidator.is_valid_url(url) else urljoin(smarter_settings.environment_url, url)


class Command(SmarterCommand):
    """
    Email the log of a finished job, and optionally post the job's outcome to Slack.

    The Helm chart's init and backup Jobs run the command as their last step, with ``--file``, the path of the log, and
    ``--status``, the job's exit status, of which 0 is success. ``--job`` is the name that appears in the subject.

    The command reports its own failures in its output and in the log, and never through its exit status, so that a mail
    server that is unavailable cannot make a successful job fail. The module's documentation describes every step.
    """

    help = (
        "Email a job's log, by default to the platform's admin (smarter_settings.platform_email_admin), with credentials "
        "redacted. The log is attached, or, if it is too large, saved to the platform's public file storage and "
        "linked. With --slack-channel, also post the outcome to Slack, with the log in the message's thread. "
        "Never fails, so that it never changes the job's outcome."
    )

    def add_arguments(self, parser):
        """
        Add the command's options: the log file, the job, its exit status, the recipient and the Slack channel.

        :param parser: The command's argument parser.
        """
        parser.add_argument("--file", type=str, required=True, help="The log file.")
        parser.add_argument("--job", type=str, default="job", help="The job's name, for the subject.")
        parser.add_argument("--status", type=int, default=0, help="The job's exit status. 0 is success.")
        parser.add_argument(
            "--to", type=str, default="", help="The recipient. By default, smarter_settings.platform_email_admin."
        )
        parser.add_argument(
            "--summary",
            type=str,
            default="",
            help="A short file whose text is shown at the top of the email, e.g. what a backup saved and where.",
        )
        parser.add_argument(
            "--max-attachment-bytes",
            type=int,
            default=MAX_ATTACHMENT_BYTES,
            help="The largest log that is attached. A larger one is saved to public file storage and linked.",
        )
        parser.add_argument(
            "--slack-channel",
            type=str,
            default="",
            help=(
                "Also post the job's outcome to this Slack channel, e.g. smarter, with the log in the message's thread. "
                "Needs SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN, a bot with the scopes chat:write and files:write, in the channel. "
                "Empty: don't post."
            ),
        )
        parser.add_argument(
            "--lines",
            type=int,
            default=500,
            help="How many of the log's last lines to send in the body if the log can be neither attached nor saved.",
        )

    # pylint: disable=too-many-locals
    def handle(self, *args, **options):
        """
        Send the redacted log of the job by email, and optionally post the outcome to Slack.

        A log larger than ``--max-attachment-bytes`` is saved to public file storage. Failures to read, save, email or
        post the log are reported, not raised.

        :param args: Unused.
        :param options: The command's options. See :meth:`add_arguments`.
        """
        self.handle_begin()
        job = options["job"]
        status = options["status"]
        lines = max(options["lines"], 1)
        outcome = "SUCCEEDED" if status == 0 else f"FAILED (exit status {status})"

        log: Optional[list[str]] = None
        read_error = ""
        note = ""
        try:
            log = redact(Path(options["file"]).read_text(encoding="utf-8", errors="replace")).splitlines()
        except OSError as e:
            read_error = str(e)
            note = f"<p>The log could not be read: {html.escape(read_error)}</p>"

        attachments: list[EmailAttachment] = []
        filename = ""
        content = b""
        url = ""
        if log is not None:
            timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            filename = f"{slugify(job) or 'job'}-{timestamp}.txt"
            content = ("\n".join(log) + "\n").encode("utf-8")
            size = f"{len(log)} lines, {len(content):,} bytes"
            if len(content) <= options["max_attachment_bytes"]:
                attachments.append(EmailAttachment(filename=filename, content=content))
                note = f"<p>The log ({size}) is attached as {html.escape(filename)}.</p>"
            else:
                url, note = self._save_large_log(job, log, filename, content, size, lines)

        subject = f"[{smarter_settings.environment_platform_domain}] {job} {outcome}"
        summary = read_summary_text(options["summary"])
        summary_html = f"<pre>{html.escape(summary)}</pre>" if summary else ""
        body = f"<p>{html.escape(job)} {html.escape(outcome)}.</p>{summary_html}{note}"

        to = options["to"] or str(smarter_settings.platform_email_admin)
        emailed = self._send_email(job, to, subject, body, attachments)

        channel = options["slack_channel"].strip().lstrip("#")
        if channel:
            self._post_to_slack_or_warn(job, channel, subject, status, summary, log, filename, content, url, read_error)

        # the job's outcome is decided by the job, not by whether its log could be emailed or posted.
        if emailed:
            self.handle_completed_success()
        else:
            self.handle_completed_failure(None, msg=f"The log of {job} could not be emailed to {to}.")

    # pylint: disable=too-many-arguments
    def _save_large_log(
        self, job: str, log: list[str], filename: str, content: bytes, size: str, lines: int
    ) -> tuple[str, str]:
        """
        Save a log that is too large to attach to public file storage, and describe its location for the email.

        :param job: The job's name.
        :param log: The lines of the log, redacted.
        :param filename: The name of the log file.
        :param content: The contents of the log file.
        :param size: The description of the log's size in the email, e.g. ``1200 lines, 6,000,000 bytes``.
        :param lines: The number of the log's last lines to include in the email if the log cannot be saved.
        :returns: The public URL of the log, or an empty string if it could not be saved, and the paragraph in HTML,
            which contains either the link or the last lines.
        """
        url = ""
        try:
            url = save_public(filename, content)
            note = (
                f"<p>The log ({size}) is too large to attach. It is public, at "
                f'<a href="{html.escape(url)}">{html.escape(url)}</a></p>'
            )
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("could not save the log of %s: %s", job, e)
            tail = "\n".join(log[-lines:])
            note = (
                f"<p>The log ({size}) is too large to attach, and could not be saved: "
                f"{html.escape(str(e))}</p><p>Its last {min(lines, len(log))} lines:</p>"
                f"<pre>{html.escape(tail)}</pre>"
            )
        return url, note

    def _send_email(self, job: str, to: str, subject: str, body: str, attachments: list[EmailAttachment]) -> bool:
        """
        Email the job's log, and print whether it was sent.

        :param job: The job's name.
        :param to: The recipient.
        :param subject: The subject.
        :param body: The body, in HTML.
        :param attachments: The log, or an empty list if it is not attached.
        :returns: True if the email was sent.
        """
        emailed = infrastructure.email.send_email(subject=subject, body=body, to=to, html=True, attachments=attachments)
        if emailed:
            self.stdout.write(self.style.SUCCESS(f"Emailed the log of {job} to {to}."))
        else:
            self.stdout.write(self.style.WARNING(f"The log of {job} could not be emailed to {to}."))
        return emailed

    # pylint: disable=too-many-arguments
    def _post_to_slack_or_warn(
        self,
        job: str,
        channel: str,
        subject: str,
        status: int,
        summary: str,
        log: Optional[list[str]],
        filename: str,
        content: bytes,
        url: str,
        read_error: str,
    ) -> None:
        """
        Post the job's outcome with :meth:`post_to_slack`, and report an exception instead of raising it.

        :param job: The job's name.
        :param channel: The Slack channel, without its ``#``.
        :param subject: The title of the message.
        :param status: The job's exit status.
        :param summary: The job's summary, or an empty string.
        :param log: The lines of the log, redacted, or None if it could not be read.
        :param filename: The name of the log file.
        :param content: The contents of the log file.
        :param url: The public URL of the log, or an empty string.
        :param read_error: The reason that the log could not be read, or an empty string.
        """
        try:
            self.post_to_slack(channel, subject, status, summary, log, filename, content, url, read_error)
        # pylint: disable=broad-except
        except Exception as e:
            logger.error("could not post the log of %s to Slack: %s", job, e)
            self.stdout.write(self.style.WARNING(f"The log of {job} could not be posted to Slack #{channel}."))

    # pylint: disable=too-many-arguments
    def post_to_slack(
        self,
        channel: str,
        title: str,
        status: int,
        summary: str,
        log: Optional[list[str]],
        filename: str,
        content: bytes,
        url: str,
        read_error: str,
    ) -> bool:
        """
        Post the job's outcome to a Slack channel, and upload the log to the message's thread.

        The message contains the outcome, with an emoji, and the summary, if there is one. If the log cannot be
        uploaded, the thread receives its last lines instead, and the link to the log, if it was saved to public
        storage.

        :param channel: The channel's name, e.g. ``smarter``, or its id.
        :param title: The title of the message, e.g. ``[platform.example.com] smarter-job-init SUCCEEDED``.
        :param status: The job's exit status.
        :param summary: The job's summary, redacted, or an empty string.
        :param log: The lines of the log, redacted, or None if it could not be read.
        :param filename: The name of the log file.
        :param content: The contents of the log file.
        :param url: The public URL of the log, or an empty string if it was not saved to public storage.
        :param read_error: The reason that the log could not be read, or an empty string.
        :returns: True if the outcome was posted, even if the log was not.
        """
        slack = infrastructure.slack
        if not slack.ready:
            logger.warning(
                "Slack is not configured. Nothing was posted to %s.",
                channel,
            )
            self.stdout.write(
                self.style.WARNING(
                    f"Slack is not configured (SMARTER_SUBSYSTEM_SLACK_BOT_TOKEN). Nothing was posted to #{channel}."
                )
            )
            return False

        emoji = ":white_check_mark:" if status == 0 else ":x:"
        text = f"{emoji} *{escape(title)}*"
        if summary:
            text += "\n" + slack_code_block(summary)
        if read_error:
            text += f"\nThe log could not be read: {escape(read_error)}"
        message = slack.post_message(channel, text)
        if message is None:
            self.stdout.write(self.style.WARNING(f"The outcome could not be posted to Slack #{channel}."))
            return False

        if log is None:
            self.stdout.write(self.style.SUCCESS(f"Posted the outcome to Slack #{channel}."))
            return True
        if slack.upload_file(message.channel_id, filename, content, thread_ts=message.ts):
            self.stdout.write(self.style.SUCCESS(f"Posted the outcome and the log to Slack #{channel}."))
            return True

        tail = slack_tail(log)
        reply = f"The log ({len(log)} lines, {len(content):,} bytes) could not be uploaded. Its last {len(tail)} lines:"
        reply += "\n" + slack_code_block("\n".join(tail))
        if url:
            reply += f"\nThe whole log: {escape(url)}"
        if slack.post_message(message.channel_id, reply, thread_ts=message.ts):
            self.stdout.write(self.style.WARNING(f"Posted the outcome and the log's last lines to Slack #{channel}."))
        else:
            self.stdout.write(self.style.WARNING(f"Posted the outcome to Slack #{channel}, without the log."))
        return True
