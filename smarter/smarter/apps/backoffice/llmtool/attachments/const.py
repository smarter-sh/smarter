"""
Provides the limits, the identifiers and the message texts of chat attachments.

The limits bound what a file can cost: its size, the pixels and pages that are decoded, and the text that is stored and
sent to the LLM. The texts are what the person, or the LLM, reads when a file is refused.
"""

MAX_RECORDING_BYTES = 25 * 1024 * 1024
"""The maximum size of a recording, in bytes, that the transcription models accept."""

MAX_ATTACHMENT_BYTES = 50 * 1024 * 1024
"""The maximum size of an attached file, in bytes (50 MiB)."""

MAX_ATTACHMENTS_PER_MESSAGE = 10
"""The maximum number of files attached to a single message."""

MAX_IMAGE_PIXELS = 60_000_000
"""The maximum number of pixels in an image that the worker opens, equivalent to a 60-megapixel photo.

A small file can encode an arbitrarily large image, so this limit is checked before the image is decoded.
"""

MAX_IMAGE_SIDE = 2_000
"""The maximum length, in pixels, of the longer side of an image sent to the LLM.

Providers downscale larger images themselves, and Anthropic's API rejects them in a request that contains many images.
"""

MAX_PNG_BYTES = 1_500_000
"""The maximum size, in bytes, of an image that is stored as a PNG, which keeps text sharp.

An image that exceeds this limit is stored as a JPEG instead.
"""

JPEG_QUALITY = 85
"""The JPEG encoder's quality setting, on Pillow's scale of 1 to 95."""

MAX_SCANNED_PAGES = 10
"""The maximum number of pages of a scanned PDF that are sent to the LLM, each as an image."""

MAX_PDF_PAGES = 1_000
"""The maximum number of pages of a PDF from which text is extracted."""

MAX_DOCUMENT_CHARACTERS = 1_000_000
"""The maximum number of characters of a document's text that are stored.

The remainder is discarded.
"""

DOCUMENT_PART_CHARACTERS = 60_000
"""The number of characters in each part of a document's text.

The LLM receives the first part with the message, and one further part each time that it opens the file.
"""

MAX_UNZIPPED_BYTES = 200 * 1024 * 1024
"""The maximum uncompressed size, in bytes, of an Office or OpenDocument file, which is a zip archive.

A file that exceeds this limit is rejected.
"""

MAX_NAME_LENGTH = 200
"""The maximum length of a stored file name, in characters.

Longer names are truncated.
"""

RECENT_USER_MESSAGES = 3
"""The number of most recent user messages whose images are included in each request to the LLM.

Every request resends its images, and incurs their token cost again.
"""

ACCEPTED_KINDS = "Attach an image, a recording, a PDF, a Word, Excel or PowerPoint file, an OpenDocument file, an email, or a text file."
"""The sentence, shown to the user when a file's type is not supported, that lists the supported types."""

UPLOAD_KEY_PREFIX = "chat-uploads"
"""The storage folder that holds an upload until the worker has prepared it."""

MEDIA_PATH = "/chat-media/"
"""The url path of an attachment's link, which distinguishes Smarter's own links from other urls."""

OPEN_ATTACHMENT = "smarter_attachment_open"
"""The name of the tool with which the LLM reopens an earlier attachment."""

OLD_IMAGE_TEXT = f"[This image is no longer shown. {OPEN_ATTACHMENT} shows it again, by the attachment's number.]"
"""The text sent to the LLM in place of an image from an older message."""

UNAVAILABLE_IMAGE_TEXT = "[This image can't be loaded right now. Tell the person.]"
"""The text sent to the LLM in place of an image that cannot be retrieved from storage."""

UNREADABLE_IMAGE_TEXT = (
    "[The person attached an image here, but this model can't read images. Tell them so, and ask them to describe "
    "it, or to paste its text.]"
)
"""The text sent to the LLM in place of an image, after its model has rejected image input."""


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
