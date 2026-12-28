"""The limits, the headers and the content types of reading a web page."""

USER_AGENT_TOKEN = "SmarterBot"
"""The user agent token that robots.txt rules are matched against."""


USER_AGENT = f"Mozilla/5.0 (compatible; {USER_AGENT_TOKEN}/1.0; +https://smarter.sh)"
"""The ``User-Agent`` of a request, which names Smarter and links to its website."""


ACCEPT = "text/html,application/xhtml+xml,text/plain,text/markdown,application/json,application/xml;q=0.9,*/*;q=0.1"
"""The ``Accept`` header of a request, which prefers HTML and text."""


MAX_PAGE_BYTES = 5_000_000
"""The largest page that is read."""


MAX_ROBOTS_BYTES = 512_000
"""The largest robots.txt that is read."""


MAX_REDIRECTS = 5
"""How many redirects a request follows."""


TRUNCATION_MARKER = "\n\n[content truncated]"
"""What ends the content of a page that was cut to the limit."""


HTML_TYPES = ("text/html", "application/xhtml+xml")
"""The content types of an HTML page, which is converted to Markdown."""


TEXT_TYPES = ("text/plain", "text/markdown", "text/x-markdown", "text/csv")
"""The content types of text, which is returned as it is."""


JSON_TYPES = ("application/json", "application/ld+json")
"""The content types of JSON, which is indented."""


XML_TYPES = ("application/xml", "text/xml", "application/rss+xml", "application/atom+xml")
"""The content types of XML, feeds included."""


SUPPORTED_TYPES = HTML_TYPES + TEXT_TYPES + JSON_TYPES + XML_TYPES
"""Every content type that can be read."""
