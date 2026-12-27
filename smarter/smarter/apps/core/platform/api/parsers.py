"""
Reads the body of an API request that is written in YAML.

Smarter's manifests are YAML files, and a client can send one to the API as it is, without converting it to JSON first.
The project's DRF settings list :class:`YAMLParser` among the default parsers, so every endpoint accepts YAML.
"""

import yaml
from rest_framework.exceptions import ParseError
from rest_framework.parsers import BaseParser

from smarter.lib import logging
from smarter.lib.manifest.parsing import yaml_error_summary

logger = logging.getSmarterLogger(__name__)

YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
"""PyYAML's C safe loader when PyYAML was built with libyaml, which is much faster, else the pure Python one."""


class YAMLParser(BaseParser):
    """
    Lets a client send YAML, such as a Smarter manifest, as the body of any API request.

    DRF chooses a parser by the request's ``Content-Type``, and this one reads ``application/x-yaml``. The view receives
    the same Python data in ``request.data`` as it would from the equivalent JSON.

    The YAML is loaded safely: it can only create plain values, such as strings, numbers, lists and mappings, and never
    a Python object. A body that can't be read is answered with a ``400 Bad Request``, whose message doesn't quote the
    body.

    The body of a request may contain a credential, as the manifest of a Secret does, so only the type of the parsed
    data is logged. For a body that can't be parsed, the kind of error and its position are logged, at DEBUG.
    """

    media_type = "application/x-yaml"

    def parse(self, stream, media_type=None, parser_context=None):
        """
        Parse a UTF-8 YAML request body.

        :param stream: The request body stream.
        :param media_type: The request's media type, unused.
        :param parser_context: DRF's parser context, unused.
        :returns: The parsed data.
        :raises ParseError: If the body is not UTF-8, or not valid YAML.
        """
        try:
            data = stream.read().decode("utf-8")
            retval = yaml.load(data, Loader=YAML_LOADER)  # nosec B506 - a safe loader
        except (ValueError, yaml.YAMLError) as exc:
            # the parser's own message quotes the body, which may contain a credential.
            logger.debug("YAML parse error: %s", yaml_error_summary(exc))
            raise ParseError("YAML parse error - the request body is not valid UTF-8 YAML.") from exc
        logger.debug("parsed a YAML body of type %s", type(retval).__name__)
        return retval
