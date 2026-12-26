"""
Detect the format of attached recordings from their leading bytes.

A recording is converted to text by the LLMClient's transcription model
(:mod:`smarter.apps.backoffice.llmtool.media.transcription`), which also transcribes speech from the chat's microphone.
Videos are handled in the same way: the LLM receives a transcript of the audio track.
"""

from typing import Optional

from .exceptions import AttachmentError

UNSUPPORTED_AUDIO = "This recording's format can't be read. Save it as MP3, M4A or WAV, then attach that."
"""The error message shown to the user for a recording that the transcription models do not accept."""

EBML_SIGNATURE = b"\x1a\x45\xdf\xa3"
"""The leading bytes of a WebM file, which is an EBML document."""

HEIF_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis")
"""The brands that identify a HEIF or AVIF image, which uses the same container format as MP4."""

UNSUPPORTED_SIGNATURES = (b"#!AMR", b"FORM", b"\x30\x26\xb2\x75", b"MThd", b"caff")
"""The leading bytes of AMR, AIFF, WMA, MIDI and CAF files, none of which can be transcribed."""


def frame_format(content: bytes) -> Optional[str]:
    """
    Return the format of a file that begins with an MPEG audio frame.

    A frame begins with an 11-bit sync word, in which every bit is 1, followed by a two-bit version and a two-bit layer.
    The layer is 0 for AAC, and is never 0 for MP3.

    :param content: The file's contents.
    :returns: ``mp3``, or None if the file does not begin with an MPEG audio frame.
    :raises AttachmentError: If the file is raw AAC, which the transcription models do not accept.
    """
    if len(content) < 2 or content[0] != 0xFF:
        return None
    if content[1] & 0xE0 != 0xE0:
        return None
    # 0xFF 0xFE is the byte order mark of a UTF-16 text file.
    if content[1] == 0xFE:
        return None
    if content[1] & 0x06 == 0:
        if content[1] & 0xF0 == 0xF0:
            raise AttachmentError(UNSUPPORTED_AUDIO)
        return None
    return "mp3"


def audio_format(content: bytes) -> Optional[str]:
    """
    Return the format of a recording or video.

    :param content: The file's contents.
    :returns: The file extension by which the transcription API identifies the format, e.g. ``mp3``, or None if the file
        is not a recording.
    :raises AttachmentError: If the file is a recording in a format that the transcription models do not accept.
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
