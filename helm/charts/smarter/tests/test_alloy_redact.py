"""
Tests of the log redaction of the Helm chart's Grafana Alloy, loki.process "redact" in values.yaml.

Alloy redacts credentials and personal data from each log line before Loki stores it. These
tests read its expressions from values.yaml, and apply them as Alloy's stage.replace does, with
Python's re, whose syntax for these expressions is the same as Alloy's RE2. They check that real
credentials are redacted, and that the false positives of issue #913 are not: a Secret's name,
values that Smarter already masked, and a Python source line in a traceback.

They need only the standard library. Run them from the repository's root:

    python -m unittest discover -s helm/charts/smarter/tests
"""

import re
import unittest
from pathlib import Path

VALUES_PATH = Path(__file__).resolve().parent.parent / "values.yaml"

BLOCK_START = 'loki.process "redact" {'

STAGE_PATTERN = re.compile(r'expression = "((?:[^"\\]|\\.)*)"\s*\n\s*replace\s*= "((?:[^"\\]|\\.)*)"')
"""One stage.replace: its expression and its replacement, as Alloy strings."""


def alloy_string(value: str) -> str:
    """
    Return the text of an Alloy string literal, without its escapes.

    :param value: The literal's content, between its quotes.
    :returns: The text, with ``\\\\`` as one backslash and ``\\"`` as a quote.
    """
    return re.sub(r"\\(.)", r"\1", value)


def redact_stages() -> list[tuple[re.Pattern, str]]:
    """
    Return the stages of loki.process "redact", in order.

    :returns: Each stage's compiled expression and its replacement.
    """
    text = VALUES_PATH.read_text(encoding="utf-8")
    start = text.index(BLOCK_START)
    end = text.index("forward_to", start)
    block = text[start:end]
    stages = []
    for match in STAGE_PATTERN.finditer(block):
        expression = alloy_string(match.group(1))
        replace = alloy_string(match.group(2))
        stages.append((re.compile(expression), replace))
    return stages


STAGES = redact_stages()


def redact(line: str) -> str:
    """
    Redact a log line as Alloy does: each stage replaces what its capture group matched.

    :param line: A log line.
    :returns: The line that Loki would store.
    """
    for expression, replace in STAGES:
        parts = []
        position = 0
        for match in expression.finditer(line):
            if match.group(1) is None:
                continue
            parts.append(line[position : match.start(1)])
            parts.append(replace)
            position = match.end(1)
        parts.append(line[position:])
        line = "".join(parts)
    return line


class TestAlloyRedactStages(unittest.TestCase):
    """The stages themselves: found, and valid RE2."""

    def test_stages_are_found(self):
        """Every stage.replace of the block is read, each with one capture group."""
        self.assertEqual(len(STAGES), 9)
        for expression, _ in STAGES:
            self.assertEqual(expression.groups, 1, expression.pattern)

    def test_proxy_keeps_its_addresses(self):
        """
        The address stage runs on every pod's lines but the egress proxy's (#1085).

        Its lines name the client pod by its address, which says which kind of pod asked for a host.
        The selector also needs a matcher that an empty value can't match, which LogQL requires.
        """
        text = VALUES_PATH.read_text(encoding="utf-8")
        match_start = text.index("stage.match {", text.index(BLOCK_START))
        match_block = text[match_start : text.index("\n          }\n", match_start)]
        self.assertIn(
            'selector = "{component=~\\".+\\", component!=\\"{{ .Values.global.appName }}-egress-proxy\\"}"',
            match_block,
        )
        self.assertIn('replace    = "<ip>"', match_block)
        self.assertEqual(text.count('replace    = "<ip>"'), 1)

    def test_no_lookaround(self):
        """RE2 has no lookahead or lookbehind, so Alloy would refuse an expression that uses them."""
        for expression, _ in STAGES:
            for construct in ("(?=", "(?!", "(?<=", "(?<!"):
                self.assertNotIn(construct, expression.pattern)


class TestAlloyRedactsCredentials(unittest.TestCase):
    """Credentials and personal data are redacted."""

    def test_password(self):
        self.assertEqual(redact("login failed, password=hunter2xyz"), "login failed, password=<redacted>")

    def test_secret_value(self):
        self.assertEqual(redact('{"secret": "abcd1234"}'), '{"secret": "<redacted>"}')

    def test_api_key(self):
        self.assertEqual(redact('"api_key": "sk-proj-abcdefghijklmnopqrstuv"'), '"api_key": "<redacted>"')
        self.assertEqual(redact("api_key=abcd1234efgh"), "api_key=<redacted>")

    def test_url_password(self):
        self.assertEqual(redact("mysql://u:p4ss@h:3306/db"), "mysql://u:<redacted>@h:3306/db")

    def test_bearer_token(self):
        self.assertEqual(
            redact("Authorization: Bearer abcdefghijklmnop12"),
            "Authorization: Bearer <redacted>",
        )
        self.assertEqual(redact("token=abcdefghijklmnop, user=1"), "token=<redacted>, user=1")

    def test_provider_keys(self):
        self.assertEqual(redact("key AKIAABCDEFGHIJKLMNOP used"), "key <redacted> used")
        self.assertEqual(redact("pat ghp_" + "a" * 36), "pat <redacted>")

    def test_email_and_ip(self):
        self.assertEqual(redact("user someone@example.com from 10.0.0.1"), "user <email> from <ip>")


class TestAlloyKeepsWhatIsNotACredential(unittest.TestCase):
    """The false positives of issue #913 pass unchanged."""

    def test_java_class_in_a_probe(self):
        """A scanner's url-encoded Java payload is not an email address (#1319), but one beside it is."""
        path = "/$%7B@java.lang.Runtime@getRuntime().exec(%22id%22)%7D/"
        self.assertEqual(redact(f"{path} failed security tests."), f"{path} failed security tests.")
        self.assertEqual(redact(f"{path} someone@example.com"), f"{path} <email>")
        self.assertEqual(redact("someone@java.example.com, Someone@EXAMPLE.COM"), "<email>, <email>")

    def test_secret_name(self):
        """Secret_accessed_receiver() names a Secret as "Secret <name>", which is not a value of secret."""
        line = (
            "smarter.apps.core.secret.receivers.secret_accessed() from SecretTransformer, Secret openai_api_key, id: 1, "
            "user_profile: pk=1"
        )
        self.assertEqual(redact(line), line)

    def test_masked_connection_string(self):
        """SqlConnection.get_connection_string() masks the password as ******."""
        line = (
            "smarter.apps.backoffice.connection.receivers.sql_connection_success() "
            "django.db.backends.mysql://smarter:******@smarter-mariadb:3306/stackademy is READY"
        )
        self.assertEqual(redact(line), line)

    def test_masked_api_key(self):
        """Mask_string() masks all but the last four characters with *."""
        self.assertEqual(redact('    "api_key": "****abcd",'), '    "api_key": "****abcd",')
        self.assertEqual(redact("Prompt configuration: api_key=****abcd"), "Prompt configuration: api_key=****abcd")

    def test_traceback_source_line(self):
        """A traceback's source line that calls something is code, not a token."""
        line = "    stored_token = self.redis.get(self.name)"
        self.assertEqual(redact(line), line)

    def test_kind_name(self):
        """A log names an API key as "SmarterAuthToken <name>": its name, not its value (#971)."""
        line = "could not describe SmarterAuthToken 1234_5678_9012.someone: get() returned more than one"
        self.assertEqual(redact(line), line)

    def test_secret_reference_keys(self):
        """A key that ends in Secret holds a Secret's name, or its id, or null: not a credential (#990)."""
        line = '      "tokenSecret": "huggingface_token",'
        self.assertEqual(redact(line), line)
        line = '  "apiKeySecret": null,'
        self.assertEqual(redact(line), line)
        line = '  "apiKeySecret": 12345,'
        self.assertEqual(redact(line), line)

    def test_json_literals(self):
        """A JSON null, true or false after a password or secret key is not a credential (#990)."""
        self.assertEqual(redact('{"password": null}'), '{"password": null}')
        self.assertEqual(redact('{"secret": true, "x": 1}'), '{"secret": true, "x": 1}')
        self.assertEqual(redact("api_key=false"), "api_key=false")

    def test_python_literals(self):
        """Python's None, True or False after a password key, e.g. in a dict's repr, is not a credential (#1143)."""
        line = "{'password': None, 'proxy_password': None, 'port': 3306}"
        self.assertEqual(redact(line), line)
        self.assertEqual(redact("{'secret': True}"), "{'secret': True}")
        self.assertEqual(redact("password=nonexistent1"), "password=<redacted>")

    def test_named_secret(self):
        """A broker names a missing Secret as "<field>: Secret <name>": its name, not a value (#1186)."""
        line = "spec.apiKey: Secret openai_api_key not found in the account of pk=1"
        self.assertEqual(redact(line), line)
        line = "spec.connection.password: Secret example_password not found"
        self.assertEqual(redact(line), line)
        self.assertEqual(redact("password: Secretive123"), "password: <redacted>")
        self.assertEqual(redact("password=secret123"), "password=<redacted>")

    def test_mysql_using_password(self):
        """MySQL's "(using password: YES)" or "NO)" says whether a password was sent, not what it was (#1186)."""
        line = "(1045, \"Access denied for user 'smarter'@'10.0.0.1' (using password: YES)\")"
        expected = "(1045, \"Access denied for user 'smarter'@'<ip>' (using password: YES)\")"
        self.assertEqual(redact(line), expected)
        line = "Access denied for user 'smarter'@'localhost' (using password: NO)"
        self.assertEqual(redact(line), line)
        self.assertEqual(redact("password: YESterday1"), "password: <redacted>")

    def test_values_that_begin_like_literals(self):
        """A value that only begins with null, true or false is still redacted."""
        self.assertEqual(redact("password=nullified123"), "password=<redacted>")
        self.assertEqual(redact('{"secret": "null"}'), '{"secret": "<redacted>"}')

    def test_keys_after_a_non_letter(self):
        """A key whose word follows an underscore, a quote or the start of the line is still redacted."""
        self.assertEqual(redact('"client_secret": "abcd1234"'), '"client_secret": "<redacted>"')
        self.assertEqual(redact("DB_PASSWORD=abcd1234"), "DB_PASSWORD=<redacted>")
        self.assertEqual(redact("password: abcd1234"), "password: <redacted>")
        self.assertEqual(redact('"apiKey": "abcd1234"'), '"apiKey": "<redacted>"')

    def test_token_after_underscore(self):
        """A key such as access_token is still redacted."""
        self.assertEqual(redact("access_token=abcdefghijklmnop"), "access_token=<redacted>")
        self.assertEqual(redact("Token abcdefghijklmnop12"), "Token <redacted>")


if __name__ == "__main__":
    unittest.main()
