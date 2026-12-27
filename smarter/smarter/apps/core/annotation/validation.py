"""
The rules for valid annotations, and the functions that check them and convert them to one format.

An annotation is a pair of key and value that other software attaches to a Smarter resource, such as
``acme.com/crm-account-id: A-10042``. The rules follow those of Kubernetes annotations.

**The rules**

- **Keys**: a key is a name, optionally preceded by a prefix and a slash. The prefix is a domain name that identifies
  the software that owns the annotation, e.g. ``acme.com``, so that the keys of two integrations never collide. Unlike
  in Kubernetes, the name may itself contain slashes, e.g. ``smarter.sh/llmclient/use-case``. Every valid Kubernetes key
  is therefore a valid Smarter key, but not the reverse.
- **Values**: a value is a string. Numbers, booleans and dates, which YAML recognizes in unquoted text, are converted.
- **Size**: the keys and values of one resource take at most 256 KiB together.

**What it provides**

- :func:`normalize_annotations` validates a resource's annotations, and returns them as a dict of strings. The SAM
  manifest models, the ``MetaDataModel.annotations`` setter and the data migrations all call it, so the same rules apply
  everywhere.
- :func:`validate_annotation_key` and :func:`coerce_annotation_value` handle a single key and value.
- :func:`split_annotation_key`, :func:`prefix_matches` and :func:`is_reserved_annotation_key` answer who owns a key.

**Example**

.. code-block:: python

    normalize_annotations({"acme.com/crm-account-id": 10042})  # {"acme.com/crm-account-id": "10042"}
    normalize_annotations({"Acme Corp/id": "10042"})           # raises SmarterAnnotationError
"""

import datetime
import decimal
import json as std_json  # one-line JSON: smarter.lib.json.dumps always indents
import re
import uuid
from typing import Optional, Union

from smarter.common.exceptions import SmarterValueError
from smarter.lib.typing import SmarterDictType

from .const import (
    ANNOTATION_KEY_MAX_LENGTH,
    ANNOTATION_KEY_PREFIX_MAX_LENGTH,
    ANNOTATION_KEY_SEGMENT_MAX_LENGTH,
    ANNOTATIONS_TOTAL_MAX_BYTES,
    RESERVED_ANNOTATION_PREFIXES,
)

DNS_LABEL = r"[a-z0-9]([-a-z0-9]*[a-z0-9])?"
DNS_SUBDOMAIN_PATTERN = re.compile(rf"{DNS_LABEL}(\.{DNS_LABEL})*")
"""A DNS subdomain as Kubernetes defines it (RFC 1123): lowercase labels separated by dots.

Use it with ``fullmatch()``.
"""

NAME_SEGMENT_PATTERN = re.compile(r"([A-Za-z0-9][-A-Za-z0-9_.]*)?[A-Za-z0-9]")
"""A Kubernetes qualified name: alphanumeric at both ends, with ``-``, ``_`` and ``.`` between.

Use it with ``fullmatch()``.
"""

AnnotationsMap = dict[str, str]
"""A resource's annotations: string keys mapped to string values, as in Kubernetes."""

AnnotationsInput = Union[None, str, SmarterDictType, list[SmarterDictType]]
"""
The formats in which callers may pass annotations to :func:`normalize_annotations`.

They are a map, the list of one-key maps that older manifests use, either of them as a JSON string, or ``None``.
"""


class SmarterAnnotationError(SmarterValueError):
    """
    Raised when an annotation breaks the rules, for example because its key contains a space.

    Its message is written for the user who made the mistake: it names the key, and states the rule. The functions of
    :mod:`smarter.apps.core.annotation.validation` raise it for an invalid key, a value that can't be a string, a
    duplicate key, and annotations that are too large. Those of :mod:`smarter.apps.core.annotation.selectors` raise it
    for an invalid search.

    It is a client's error, not the server's, so callers catch it and show its message. For example, the web console's
    lists display it beside the filter, and still show the unfiltered resources.
    """


def split_annotation_key(key: str) -> tuple[Optional[str], str]:
    """
    Split an annotation key into its prefix and its name.

    The prefix is everything before the first slash. A key without a slash has no prefix.

    **Example:**

    .. code-block:: python

        split_annotation_key("acme.com/crm/account-id")  # ("acme.com", "crm/account-id")
        split_annotation_key("owner")                    # (None, "owner")

    :param key: The annotation key.
    :returns: The prefix, or ``None``, and the name.
    """
    if "/" in key:
        prefix, name = key.split("/", 1)
        return prefix, name
    return None, key


def validate_annotation_key(key: str) -> str:
    """
    Validate an annotation key, and return it.

    A key is ``[prefix/]name``. The prefix, when present, is a DNS subdomain of at most 253
    characters. The name is one or more segments separated by slashes. Each segment is at most 63
    characters, alphanumeric at both ends, with ``-``, ``_`` and ``.`` between. The whole key is
    at most 317 characters.

    :param key: The annotation key.
    :raises SmarterAnnotationError: If the key is not valid.
    :returns: The key.
    """
    if not isinstance(key, str) or not key:
        raise SmarterAnnotationError(f"Annotation keys must be non-empty strings, got {key!r}.")
    if len(key) > ANNOTATION_KEY_MAX_LENGTH:
        raise SmarterAnnotationError(
            f"Annotation key {key!r} is {len(key)} characters long. The limit is {ANNOTATION_KEY_MAX_LENGTH}."
        )
    prefix, name = split_annotation_key(key)
    if prefix is not None:
        if len(prefix) > ANNOTATION_KEY_PREFIX_MAX_LENGTH or not DNS_SUBDOMAIN_PATTERN.fullmatch(prefix):
            raise SmarterAnnotationError(
                f"Annotation key {key!r} has an invalid prefix {prefix!r}. A prefix must be a lowercase DNS "
                f"subdomain of at most {ANNOTATION_KEY_PREFIX_MAX_LENGTH} characters, e.g. 'acme.com'."
            )
    for segment in name.split("/"):
        if len(segment) > ANNOTATION_KEY_SEGMENT_MAX_LENGTH or not NAME_SEGMENT_PATTERN.fullmatch(segment):
            raise SmarterAnnotationError(
                f"Annotation key {key!r} has an invalid name segment {segment!r}. Each part of the name between "
                f"slashes must be 1 to {ANNOTATION_KEY_SEGMENT_MAX_LENGTH} characters, begin and end with a letter "
                "or digit, and contain only letters, digits, '-', '_' and '.'."
            )
    return key


def coerce_annotation_value(key: str, value: object, lenient: bool = False) -> str:
    """
    Return an annotation's value as a string.

    Values are strings, as in Kubernetes, but YAML reads unquoted text such as ``true``, ``42`` or ``2026-10-28`` as
    other types. They are converted: booleans to ``"true"`` or ``"false"``, numbers to their usual notation, dates to
    ISO 8601, and ``None`` to ``""``.

    The result can differ from the text in the manifest, because YAML has already interpreted it. For example, ``1.10``
    becomes ``"1.1"``, and ``yes`` becomes ``"true"``. Users who need the exact text must quote it.

    :param key: The annotation's key, for the error message.
    :param value: The value.
    :param lenient: Whether to encode lists and dicts as JSON instead of rejecting them. Only the data migration of
        legacy rows sets it.
    :returns: The value as a string.
    :raises SmarterAnnotationError: If the value has another type, such as a list or a dict, or is bytes that aren't
        UTF-8.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, decimal.Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError as e:
            raise SmarterAnnotationError(f"Annotation {key!r} has a bytes value that is not UTF-8.") from e
    if isinstance(value, (list, dict)) and lenient:
        return std_json.dumps(value, default=str)
    raise SmarterAnnotationError(
        f"Annotation {key!r} has a {type(value).__name__} value. Annotation values are strings: "
        "to store structured data, quote it as a JSON string."
    )


def annotations_size(annotations: AnnotationsMap) -> int:
    """
    Return the size of a resource's annotations in bytes: every key and value, UTF-8 encoded.

    :param annotations: The annotations.
    :returns: The size in bytes.
    """
    return sum(len(key.encode("utf-8")) + len(value.encode("utf-8")) for key, value in annotations.items())


def normalize_annotations(value: AnnotationsInput, lenient: bool = False) -> AnnotationsMap:
    """
    Return annotations in any accepted shape as a validated map of strings to strings.

    Accepts the Kubernetes map, ``{"acme.com/crm-id": "42"}``, and the list of one-key maps that
    older SAM manifests use, ``[{"acme.com/crm-id": "42"}]``, or either one as a JSON string.

    **Example:**

    .. code-block:: python

        normalize_annotations([{"acme.com/active": True}])  # {"acme.com/active": "true"}

    :param value: The annotations.
    :param lenient: For legacy rows in data migrations: skip invalid keys, keep the last value of a
        duplicate key, encode lists and dicts as JSON, and don't enforce the size limit.
    :raises SmarterAnnotationError: If a key or value is invalid, a key appears twice, or the
        annotations are larger than 256 KiB.
    :returns: The annotations, in their original order.
    """
    if value is None or value == "":
        return {}
    parsed: object = value
    if isinstance(value, str):
        parsed = _parse_annotations_json(value)
    pairs = _annotation_pairs(parsed, lenient)

    retval: AnnotationsMap = {}
    for key, item_value in pairs:
        try:
            validate_annotation_key(key)
            if key in retval and not lenient:
                raise SmarterAnnotationError(f"Annotation key {key!r} appears more than once.")
            retval[key] = coerce_annotation_value(key, item_value, lenient=lenient)
        except SmarterAnnotationError:
            if not lenient:
                raise
    if not lenient and annotations_size(retval) > ANNOTATIONS_TOTAL_MAX_BYTES:
        raise SmarterAnnotationError(
            f"Annotations are {annotations_size(retval)} bytes. The limit is {ANNOTATIONS_TOTAL_MAX_BYTES} bytes."
        )
    return retval


def _parse_annotations_json(value: str) -> object:
    """
    Parse annotations that are a JSON string.

    :param value: The JSON string.
    :raises SmarterAnnotationError: If the string is not valid JSON.
    :returns: The parsed value: a map or a list, when the string is valid annotations.
    """
    try:
        return std_json.loads(value)
    except std_json.JSONDecodeError as e:
        raise SmarterAnnotationError(f"Annotations could not be parsed as JSON: {e}") from e


def _annotation_pairs(value: object, lenient: bool) -> list[tuple[str, object]]:
    """
    Return the key-value pairs of annotations that are a map, or a list of one-key maps.

    :param value: The annotations, parsed from JSON if they were a string.
    :param lenient: Skip the items of a list that are not maps, instead of rejecting them.
    :raises SmarterAnnotationError: If the annotations are neither a map nor a list, or a list item is not a map.
    :returns: The pairs, in their original order. A key may appear more than once.
    """
    if isinstance(value, dict):
        pairs = list(value.items())
    elif isinstance(value, list):
        pairs = []
        for item in value:
            if not isinstance(item, dict):
                if lenient:
                    continue
                raise SmarterAnnotationError(
                    f"Each item of a list of annotations must be a key-value map, got {type(item).__name__}: {item!r}"
                )
            pairs.extend(item.items())
    else:
        raise SmarterAnnotationError(f"Annotations must be a map of keys to values, got {type(value).__name__}.")
    return pairs


def prefix_matches(prefix: Optional[str], owner: str) -> bool:
    """
    Return whether a key's prefix is ``owner`` or one of its subdomains.

    **Example:**

    .. code-block:: python

        prefix_matches("crm.acme.com", "acme.com")  # True
        prefix_matches("notacme.com", "acme.com")   # False

    :param prefix: A key's prefix, from :func:`split_annotation_key`.
    :param owner: A DNS domain, e.g. ``acme.com``.
    :returns: True if the prefix belongs to the owner.
    """
    if not prefix:
        return False
    return prefix == owner or prefix.endswith("." + owner)


def is_reserved_annotation_key(key: str) -> bool:
    """
    Return whether a key belongs to the Smarter platform: its prefix is ``smarter.sh`` or a subdomain.

    :param key: The annotation key.
    :returns: True if the key's prefix is reserved.
    """
    prefix, _ = split_annotation_key(key)
    return any(prefix_matches(prefix, reserved) for reserved in RESERVED_ANNOTATION_PREFIXES)


__all__ = [
    "AnnotationsInput",
    "AnnotationsMap",
    "SmarterAnnotationError",
    "annotations_size",
    "coerce_annotation_value",
    "is_reserved_annotation_key",
    "normalize_annotations",
    "prefix_matches",
    "split_annotation_key",
    "validate_annotation_key",
]
