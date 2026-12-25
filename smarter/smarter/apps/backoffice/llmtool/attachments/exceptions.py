"""The error of a file that a person attached."""


class AttachmentError(Exception):
    """A file can't be attached.

    Its message tells the person why, in their words, and never repeats the file's name or contents.
    """


__all__ = ["AttachmentError"]
