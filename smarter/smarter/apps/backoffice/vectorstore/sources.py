"""
Read the documents of a request: uploaded files, text, or a public url, and their metadata.

The REST API's documents view (``POST /api/v1/vectorstores/<id>/documents/``) and the CLI API's ``documents`` command
(``POST /api/v1/cli/documents/Vectorstore/?name=<name>``) both read them with :func:`request_sources` and
:func:`request_metadata`, and add them with
:meth:`smarter.apps.backoffice.vectorstore.service.VectorstoreService.add_documents`.

A request may have, in any combination:

- files, as multipart/form-data, in the field ``files`` (repeated), or ``file``;
- ``text``, with an optional ``name``;
- ``url``, a public http or https url, fetched with :func:`smarter.apps.backoffice.llmtool.plugin.safe_http.fetch`,
  which refuses private addresses;
- ``metadata``, a JSON object, stored with every chunk of every document. In a multipart form, it is the object's JSON
  text.
"""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Optional

from django.core.files.uploadedfile import UploadedFile
from django.utils.datastructures import MultiValueDict

from smarter.apps.backoffice.llmtool.plugin.safe_http import fetch
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .extract import MAX_DOCUMENT_BYTES
from .models import VectorstoreDocumentSource

FILE_FIELDS = ("files", "file")
"""The multipart fields of the uploaded files.

Only the first that has any is read.
"""


@dataclass(frozen=True)
class DocumentSource:
    """
    A document of a request, before its text is extracted.

    :ivar name: Its name: a file name, the url, or the request's ``name``.
    :ivar data: Its bytes, or None if the request sent text.
    :ivar text: Its text, or None if it has bytes.
    :ivar content_type: Its declared media type, or None.
    :ivar source: How it was added, a :class:`~smarter.apps.backoffice.vectorstore.models.VectorstoreDocumentSource`.
    """

    name: str
    data: Optional[bytes]
    text: Optional[str]
    content_type: Optional[str]
    source: str


def request_files(files: MultiValueDict) -> list[UploadedFile]:
    """
    Return a request's uploaded files.

    :param files: The request's ``FILES``, a Django ``MultiValueDict``.
    :returns: The files of the first of :data:`FILE_FIELDS` that has any.
    """
    for field in FILE_FIELDS:
        uploads = files.getlist(field)
        if uploads:
            return list(uploads)
    return []


def request_sources(files: MultiValueDict, data: Mapping[str, Any]) -> Iterator[DocumentSource]:
    """
    Yield the documents of a request: its uploaded files, then its text, then its url.

    :param files: The request's ``FILES``.
    :param data: The request's data: a JSON object, or a multipart form.
    :returns: An iterator of the documents. A file is read, and a url fetched, only when its document is reached.
    :raises ValueError: If a file is larger than
        :data:`~smarter.apps.backoffice.vectorstore.extract.MAX_DOCUMENT_BYTES`.
    :raises smarter.apps.backoffice.llmtool.plugin.safe_http.SafeHttpError: If the url can't be fetched safely.
    """
    for upload in request_files(files):
        size = upload.size or 0
        if size > MAX_DOCUMENT_BYTES:
            raise ValueError(f"{upload.name} is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MiB.")
        yield DocumentSource(
            name=str(upload.name),
            data=upload.read(),
            text=None,
            content_type=upload.content_type,
            source=VectorstoreDocumentSource.UPLOAD,
        )
    text = data.get("text")
    if text:
        name = data.get("name") or "text"
        yield DocumentSource(
            name=str(name), data=None, text=str(text), content_type="text/plain", source=VectorstoreDocumentSource.TEXT
        )
    url = data.get("url")
    if url:
        response = fetch(str(url), max_bytes=MAX_DOCUMENT_BYTES)
        yield DocumentSource(
            name=response.url,
            data=response.content,
            text=None,
            content_type=response.content_type,
            source=VectorstoreDocumentSource.URL,
        )


def request_metadata(data: Mapping[str, Any]) -> Optional[SmarterDictType]:
    """
    Return the metadata to store with the chunks of a request's documents.

    :param data: The request's data. Its ``metadata`` is a JSON object, or, in a multipart form, its text.
    :returns: The metadata, or None if there is none.
    :raises ValueError: If the metadata is not a JSON object.
    """
    metadata = data.get("metadata")
    if metadata is None or metadata == "":
        return None
    if isinstance(metadata, str):
        try:
            metadata = json.loads(metadata)
        except ValueError as e:
            raise ValueError("metadata must be a JSON object.") from e
    if not isinstance(metadata, dict):
        raise ValueError("metadata must be a JSON object.")
    return metadata


__all__ = ["FILE_FIELDS", "DocumentSource", "request_files", "request_metadata", "request_sources"]
