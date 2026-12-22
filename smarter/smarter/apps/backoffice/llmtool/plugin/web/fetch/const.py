"""The limits, headers and content types of a page fetch."""

USER_AGENT_TOKEN = "SmarterBot"
"""The user agent token that robots.txt rules are matched against."""


USER_AGENT = f"Mozilla/5.0 (compatible; {USER_AGENT_TOKEN}/1.0; +https://smarter.sh)"


ACCEPT = "text/html,application/xhtml+xml,text/plain,text/markdown,application/json,application/xml;q=0.9,*/*;q=0.1"


MAX_PAGE_BYTES = 5_000_000


MAX_ROBOTS_BYTES = 512_000


MAX_REDIRECTS = 5


TRUNCATION_MARKER = "\n\n[content truncated]"


HTML_TYPES = ("text/html", "application/xhtml+xml")


TEXT_TYPES = ("text/plain", "text/markdown", "text/x-markdown", "text/csv")


JSON_TYPES = ("application/json", "application/ld+json")


XML_TYPES = ("application/xml", "text/xml", "application/rss+xml", "application/atom+xml")


SUPPORTED_TYPES = HTML_TYPES + TEXT_TYPES + JSON_TYPES + XML_TYPES
