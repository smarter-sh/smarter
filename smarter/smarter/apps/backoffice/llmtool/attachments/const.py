"""Limits, names and messages of the files that a person attaches to a chat message."""

MAX_RECORDING_BYTES = 25 * 1024 * 1024
"""The largest recording that the transcription models take."""

MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
"""The largest file that a person may attach, 50 MiB."""

MAX_ATTACHMENTS_PER_MESSAGE = 10
"""The most files of one message."""

MAX_IMAGE_PIXELS = 60_000_000
"""The most pixels of an image that the worker opens, about a 60 megapixel photo.

A small file can hold an image of any size, so this is checked before the image is decoded.
"""

MAX_IMAGE_SIDE = 2_000
"""The longest side of an image that the LLM reads, in pixels.

The providers shrink larger ones themselves, and Anthropic's api refuses them in a request with many images.
"""

MAX_PNG_BYTES = 1_500_000
"""The largest image that is kept as a PNG, whose text stays sharp.

A larger one is saved as a JPEG.
"""

JPEG_QUALITY = 85
"""The quality of a JPEG, from 1 to 95."""

MAX_SCANNED_PAGES = 10
"""The most pages of a scanned PDF that the LLM sees, each as an image."""

MAX_PDF_PAGES = 1_000
"""The most pages of a PDF whose text is read."""

MAX_DOCUMENT_CHARACTERS = 1_000_000
"""The most characters of a document's text that are kept."""

DOCUMENT_PART_CHARACTERS = 60_000
"""The characters of a document that the LLM reads at once: with the message, and at each opening of the file."""

MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
"""The most bytes that an Office or OpenDocument file, which is a zip archive, may hold once it is unzipped."""

MAX_NAME_LENGTH = 200
"""The most characters of a file's name that are kept."""

RECENT_USER_MESSAGES = 3
"""How many of the person's messages, counted from the newest, still show their images to the LLM.

Every request sends its images again, and pays for them again.
"""

ACCEPTED_KINDS = "Attach an image, a recording, a PDF, a Word, Excel or PowerPoint file, an OpenDocument file, an email, or a text file."
"""What the person reads about a file of any other kind."""

UPLOAD_KEY_PREFIX = "chat-uploads"
"""The folder of the storage that holds an upload until the worker has prepared it."""

MEDIA_PATH = "/chat-media/"
"""The path of a file's link, which tells a link of Smarter's from any other url."""

OPEN_ATTACHMENT = "smarter_attachment_open"
"""The tool with which the LLM opens an earlier attachment again."""

OLD_IMAGE_TEXT = f"[This image is no longer shown. {OPEN_ATTACHMENT} shows it again, by the attachment's number.]"
"""What the LLM reads in place of an image of an older message."""

UNAVAILABLE_IMAGE_TEXT = "[This image can't be loaded right now. Tell the person.]"
"""What the LLM reads in place of an image that the storage can't return."""

UNREADABLE_IMAGE_TEXT = (
    "[The person attached an image here, but this model can't read images. Tell them so, and ask them to describe "
    "it, or to paste its text.]"
)
"""What the LLM reads in place of an image that its model rejected."""


__all__ = [
    "MAX_RECORDING_BYTES",
    "ACCEPTED_KINDS",
    "DOCUMENT_PART_CHARACTERS",
    "JPEG_QUALITY",
    "MAX_ATTACHMENTS_PER_MESSAGE",
    "MAX_ATTACHMENT_BYTES",
    "MAX_DOCUMENT_CHARACTERS",
    "MAX_IMAGE_PIXELS",
    "MAX_IMAGE_SIDE",
    "MAX_NAME_LENGTH",
    "MAX_PDF_PAGES",
    "MAX_PNG_BYTES",
    "MAX_SCANNED_PAGES",
    "MAX_UNZIPPED_BYTES",
    "MEDIA_PATH",
    "OLD_IMAGE_TEXT",
    "OPEN_ATTACHMENT",
    "RECENT_USER_MESSAGES",
    "UNAVAILABLE_IMAGE_TEXT",
    "UNREADABLE_IMAGE_TEXT",
    "UPLOAD_KEY_PREFIX",
]
