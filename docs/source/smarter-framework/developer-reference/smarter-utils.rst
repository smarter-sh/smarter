Smarter Utils
==================

``smarter.common.utils`` holds the small helper functions that the whole codebase shares. Look here before you write one.

- **Names and case**: convert between camelCase and snake_case, in strings, lists and the keys of dictionaries, and make a
  name valid in DNS (RFC 1034).
- **Masking**: hide email addresses, identifiers and the query parameters of a url before they are logged.
- **Requests**: tell whether a request is authenticated, build its absolute url, and convert it to JSON.
- **Data**: sort and compare nested dictionaries, and read YAML and CSV files.
- **Environment**: read a boolean environment variable, generate an encryption key, normalize Smarter's version, and gather
  diagnostics about the server.

Technical References
-----------------------------

.. toctree::
   :maxdepth: 1

   utils/conversion
   utils/diagnostics
   utils/dict
   utils/file_handlers
   utils/request_to_json
   utils/request
   utils/rfc1034_compliance
   utils/uri
   utils/utils
   utils/version
