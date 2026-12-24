"""
Recognize the recordings that a person attaches, by their first bytes.

A recording is turned into text with the LLMClient's transcription model
(:mod:`smarter.apps.backoffice.llmtool.media.transcription`), as what a person says into the chat's microphone is. A video
is read the same way: the LLM gets what is said in it.
"""

from typing import Optional

from .exceptions import AttachmentError

UNSUPPORTED_AUDIO = "This recording's format can't be read. Save it as MP3, M4A or WAV, then attach that."
"""What the person reads about a recording that the transcription models don't take."""

EBML_SIGNATURE = b"\x1a\x45\xdf\xa3"
"""How a WebM file begins."""

HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis")
"""The brands of a photo in the same container as MP4."""

UNSUPPORTED_SIGNATURES = (b"#!AMR", b"FORM", b"\x30\x26\xb2\x75", b"MThd", b"caff")
"""How recordings in AMR, AIFF, WMA, MIDI and CAF begin."""


def frame_format(content: bytes) -> Optional[str]:
    """
    Return the format of a file that begins with an MPEG audio frame.

    A frame begins with eleven bits that are all 1. The two bits after the version's name the layer, which is 0 for AAC
    and never 0 for MP3.

    :param content: The file's bytes.
    :returns: ``mp3``, or None for any other file.
    :raises AttachmentError: If it is raw AAC, which the transcription models don't take.
    """
    if len(content) < 2 or content[0] != 0xFF:
        return None
    if content[1] & 0xE0 != 0xE0:
        return None
    # 0xFE after 0xFF begins a text in UTF-16.
    if content[1] == 0xFE:
        return None
    if content[1] & 0x06 == 0:
        if content[1] & 0xF0 == 0xF0:
            raise AttachmentError(UNSUPPORTED_AUDIO)
        return None
    return "mp3"


def audio_format(content: bytes) -> Optional[str]:
    """
    Return the format of a recording, or a video.

    :param content: The file's bytes.
    :returns: Its extension, as the transcription api knows it, e.g. ``mp3``, or None if the file isn't a recording.
    :raises AttachmentError: If it is a recording in a format that the transcription models don't take.
    """
    if content.startswith(b"RIFF") and content[8:12] == b"WAVE":
        return "wav"
    if content[4:8] == b"ftyp" and content[8:12] not in HEIF_BRANDS:
        return "m4a" if content[8:11] == b"M4A" else "mp4"
    for signature, extension in ((b"ID3", "mp3"), (b"OggS", "ogg"), (b"fLaC", "flac"), (EBML_SIGNATURE, "webm")):
        if content.startswith(signature):
            return extension
    if content.startswith(UNSUPPORTED_SIGNATURES) and b"\x00" in content[:64]:
        raise AttachmentError(UNSUPPORTED_AUDIO)
    return frame_format(content)


__all__ = ["audio_format"]
