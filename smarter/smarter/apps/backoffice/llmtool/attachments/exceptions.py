"""
Provides :class:`AttachmentError`, raised when an attached file is rejected or cannot be processed.

The views and the tasks of attachments catch it, and show its message to the person who attached the file.
"""


class AttachmentError(Exception):
    """
    Raised when a file cannot be attached.

    The message is shown to the user. It states the reason in non-technical language, and never includes the file's name
    or contents.
    """


__all__ = ["AttachmentError"]
