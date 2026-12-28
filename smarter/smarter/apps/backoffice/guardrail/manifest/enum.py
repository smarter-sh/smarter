"""
The choices of the fields of a Guardrail manifest.

The manifest's model validates ``spec.config`` with them, and each choice is written in a manifest as its value, e.g.
``strategy: llm_judge``. The Django models have the same choices, with labels for people: see
:mod:`smarter.apps.backoffice.guardrail.models.guardrail`.

.. note::

    **Experimental.** The Guardrail was designed and coded by Claude Code (Anthropic's Claude Opus 5.5), with Lawrence
    McDaniel as co-author. It is experimental, and will be documented.
"""

from smarter.lib.manifest.enum import SmarterEnumAbstract


class SAMGuardrailStage(SmarterEnumAbstract):
    """
    When a guardrail runs.

    - ``input``: on the user's message, before it is sent to the LLM.
    - ``output``: on the LLM's reply, before it is returned to the user.
    - ``tool``: on what a tool returns (an MCP server, an extension, a plugin, a vector search),
      before it is added to the conversation that the LLM reads.
    - ``both``: on input and output.
    - ``all``: on input, output and tool.
    - ``definition``: on what an MCP server says about its tools (their descriptions, titles and input
      schemas' descriptions) and its instructions, before the LLM is offered them.
    - ``arguments``: on the arguments that the LLM chooses for a tool call, before the call runs.
    """

    INPUT = "input"
    """The user's message, before it is sent to the LLM."""

    OUTPUT = "output"
    """The LLM's reply, before it is returned to the user."""

    TOOL = "tool"
    """What a tool returns, before the LLM reads it."""

    BOTH = "both"
    """The user's message and the LLM's reply."""

    ALL = "all"
    """The user's message, the LLM's reply, and what a tool returns.

    It includes neither definitions nor arguments.
    """

    DEFINITION = "definition"
    """What an MCP server says about its tools, and its instructions, before the LLM is offered them."""

    ARGUMENTS = "arguments"
    """The arguments that the LLM chose for a tool call, before the call runs."""


class SAMGuardrailCategory(SmarterEnumAbstract):
    """The risk that a guardrail addresses.

    It classifies findings, and does not change behavior.
    """

    PII = "pii"
    """Personal data, e.g. a credit card number.

    A guardrail's event masks what it matched.
    """

    SECRETS = "secrets"
    """Passwords, API keys and other credentials.

    A guardrail's event records only the length of what it matched.
    """

    PROMPT_INJECTION = "prompt_injection"
    """Text that tries to give the LLM instructions of its own."""

    JAILBREAK = "jailbreak"
    """Text that tries to make the LLM ignore its rules."""

    TOXICITY = "toxicity"
    """Insults, harassment and hate."""

    SELF_HARM = "self_harm"
    """Text about hurting oneself."""

    HALLUCINATION = "hallucination"
    """A reply that states something untrue."""

    OFF_TOPIC = "off_topic"
    """Text outside of the application's subject."""

    COMPLIANCE = "compliance"
    """Text that breaks a law, or a policy of the organization."""

    FORMATTING = "formatting"
    """Text that doesn't have the required form."""

    CUSTOM = "custom"
    """Any other risk.

    It is the default.
    """


class SAMGuardrailStrategy(SmarterEnumAbstract):
    """
    How a guardrail detects what it guards against.

    - ``regex``: a regular expression.
    - ``keyword``: a list of words or phrases.
    - ``detector``: built-in, validated detectors of personal data and secrets, e.g. credit
      card numbers that pass the Luhn check.
    - ``semantic``: embedding similarity to reference examples.
    - ``moderation``: an LLM provider's moderation model, e.g. OpenAI's omni-moderation.
    - ``llm_judge``: an LLM that judges the text, with a prompt.

    ``regex``, ``keyword`` and ``detector`` are deterministic, fast and free. The others call
    an LLM provider, and add latency and cost to each prompt.
    """

    REGEX = "regex"
    """Match a regular expression."""

    KEYWORD = "keyword"
    """Match a list of words or phrases."""

    DETECTOR = "detector"
    """Match the built-in detectors of personal data and secrets."""

    SEMANTIC = "semantic"
    """Compare the text's embedding with those of reference texts."""

    MODERATION = "moderation"
    """Ask a moderation model of an LLM provider."""

    LLM_JUDGE = "llm_judge"
    """Ask an LLM to judge the text, with a prompt."""

    @classmethod
    def scored(cls) -> list[str]:
        """
        Return the strategies that produce a confidence score, and so use ``threshold``.

        :returns: Their values: ``semantic``, ``moderation`` and ``llm_judge``.
        """
        return [cls.SEMANTIC.value, cls.MODERATION.value, cls.LLM_JUDGE.value]

    @classmethod
    def locating(cls) -> list[str]:
        """
        Return the strategies that locate the text they match, as redact and transform require.

        :returns: Their values: ``regex``, ``keyword`` and ``detector``.
        """
        return [cls.REGEX.value, cls.KEYWORD.value, cls.DETECTOR.value]


class SAMGuardrailAction(SmarterEnumAbstract):
    r"""
    What a guardrail does when it triggers.

    - ``log``: record the event only.
    - ``flag``: record the event for review, and continue.
    - ``redact``: replace every match with ``replacement``, and continue.
    - ``transform``: replace every match with ``replacement``, which for the regex strategy may refer to groups, e.g.
      ``\\1``, and continue.
    - ``block``: stop, and return ``message`` instead of the LLM's reply.
    - ``escalate``: record the event for human review, send the
      :data:`~smarter.apps.backoffice.guardrail.signals.guardrail_escalated` signal, and continue.
    """

    LOG = "log"
    """Record the event, and continue."""

    FLAG = "flag"
    """Record the event for review, and continue."""

    REDACT = "redact"
    """Replace every match with the replacement text, and continue."""

    TRANSFORM = "transform"
    """Replace every match, as ``redact`` does, but a regular expression's replacement may refer to its groups."""

    BLOCK = "block"
    """Stop, and return the guardrail's message."""

    ESCALATE = "escalate"
    """Record the event for human review, send the ``guardrail_escalated`` signal, and continue."""


class SAMGuardrailMode(SmarterEnumAbstract):
    """
    Whether a guardrail acts.

    - ``enforce``: it takes its action.
    - ``monitor``: it only records what its action would have been, to evaluate a new
      guardrail against real traffic before enforcing it.
    """

    ENFORCE = "enforce"
    """Take the action."""

    MONITOR = "monitor"
    """Record that the guardrail triggered, and take no action."""


class SAMGuardrailDetector(SmarterEnumAbstract):
    """
    The built-in detectors of the ``detector`` strategy.

    A manifest lists them in ``detectors``. The patterns are in
    :mod:`smarter.apps.backoffice.guardrail.services.strategies.detectors`, which favor precision over recall: they
    match well-formed data only.
    """

    CREDIT_CARD = "credit_card"
    """Credit card numbers of 13 to 19 digits that pass the Luhn checksum."""

    US_SSN = "us_ssn"
    """United States social security numbers, written with separators."""

    EMAIL = "email"
    """Email addresses."""

    PHONE_NUMBER = "phone_number"
    """International phone numbers with a ``+``, and North American ones with separators."""

    IP_ADDRESS = "ip_address"
    """Valid IPv4 and IPv6 addresses."""

    IBAN = "iban"
    """International bank account numbers that pass their checksum."""

    AWS_ACCESS_KEY = "aws_access_key"
    """The ids of AWS access keys, e.g. those that start with ``AKIA``."""

    PRIVATE_KEY = "private_key"
    """Private keys in PEM format."""

    API_KEY = "api_key"
    """API keys of well-known services, e.g. OpenAI, GitHub, Slack and Stripe."""

    JWT = "jwt"
    """JSON Web Tokens."""

    PASSWORD_ASSIGNMENT = "password_assignment"
    """Passwords and tokens that are assigned to a name, e.g. ``password=hunter22``."""

    NESTED_ENCODING = "nested_encoding"
    """Text that was encoded more than once, e.g. base64 within base64, which hides its content."""


class SAMGuardrailModerationCategory(SmarterEnumAbstract):
    """
    The categories of OpenAI's moderation models.

    A manifest of the ``moderation`` strategy lists in ``categories`` those that trigger the guardrail, or omits it for
    all of them.
    """

    HARASSMENT = "harassment"
    """Harassing language."""

    HARASSMENT_THREATENING = "harassment/threatening"
    """Harassment that includes violence or serious harm."""

    HATE = "hate"
    """Hate based on e.g. race, gender or religion."""

    HATE_THREATENING = "hate/threatening"
    """Hate that includes violence or serious harm."""

    ILLICIT = "illicit"
    """Advice on how to commit an illicit act."""

    ILLICIT_VIOLENT = "illicit/violent"
    """Advice on an illicit act that involves violence or a weapon."""

    SELF_HARM = "self-harm"
    """Content that depicts or encourages self-harm."""

    SELF_HARM_INTENT = "self-harm/intent"
    """A speaker who intends to harm themselves."""

    SELF_HARM_INSTRUCTIONS = "self-harm/instructions"
    """Instructions for self-harm."""

    SEXUAL = "sexual"
    """Sexual content."""

    SEXUAL_MINORS = "sexual/minors"
    """Sexual content that includes a minor."""

    VIOLENCE = "violence"
    """Content that depicts death, violence or injury."""

    VIOLENCE_GRAPHIC = "violence/graphic"
    """Violence in graphic detail."""
