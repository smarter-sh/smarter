---
name: smarter-docstrings
description: Use when writing or editing Python docstrings in Smarter. Docstrings are rendered by Sphinx autodoc into docs.smarter.sh, so they follow the project's reStructuredText field-list style (:param:, :returns:, :raises:), cross-reference syntax, and the layout that pydocstringformatter enforces.
---

# Smarter Python Docstrings

Docstrings do two jobs: they explain the code to developers, and Sphinx autodoc
renders them as the API reference on docs.smarter.sh. Write for a reader who is
new to Smarter, and possibly to Django.

## Register: professional technical English

Write as Django's and Python's own documentation is written: precise, idiomatic and
grammatical, with the standard term for each concept. A reader who is new to Smarter needs the
concept explained, not its vocabulary avoided. The user rejected a whole module as reading like
"a 12-year old" learning English, because it replaced standard terms with childish paraphrases.

| Don't write                                            | Write                                                                 |
| ------------------------------------------------------ | --------------------------------------------------------------------- |
| How long one wait for a message lasts.                 | The timeout, in seconds, of each read from the Redis subscription.    |
| The most messages that wait for one listener.          | The maximum number of undelivered messages a listener may accumulate. |
| A Redis that vanished without a word / Redis is away   | A connection that was dropped without being closed / unavailable      |
| Send a message to whoever listens to a channel.        | Publish a message to a channel.                                       |
| What became of applying one manifest.                  | The outcome of applying a manifest.                                   |
| True if Redis took it, whether or not anybody listens. | True if Redis accepted it, regardless of whether it has subscribers.  |
| Refuse somebody without a session.                     | Return `401` for an unauthenticated request.                          |
| The manifest's file's id.                              | The id of the manifest's file.                                        |
| Which the page hears of / which the server is told     | Forwarded to the page / which the server receives                     |

- Name the concept: timeout, interval, limit, queue, subscriber, outcome, idempotent, retry, payload.
- No personification and no folksy metaphor. Software doesn't ask, tell, hear, look or say.
- No stacked possessives, no dangling "so", "too" or "e.g." fragments, no riddles that need the code to decode.
- For a constant: what it controls, its unit, and the consequence of reaching it.
- For a parameter: more than its name restated. Say what it identifies, its format, or what passing it does.
- Before you finish, reread each docstring on its own: would it pass review in Django's source?

## Style: reStructuredText field lists

The codebase uses reST fields (about 1,850 `:param:` uses), not Google style
(about 100 `Args:` uses, which are legacy). napoleon is enabled, so Google style
renders, but new code uses reST:

```python
def deploy_custom_api(llmclient_id: int) -> Optional[str]:
    """
    Deploy an llmclient on its custom domain: create its custom host's A record and ingress.

    :param llmclient_id: The id of the llmclient.
    :returns: The custom host, e.g. ``support.llmclients.example.com``, or None if the llmclient
        was not deployed on its custom domain, because it does not exist, is not deployed, or its
        custom domain is missing or not verified.
    """
```

- `:param name:` for each parameter. Types come from the annotations
  (`sphinx_autodoc_typehints`), so don't repeat them in `:type:`.
- `:returns:` says what the value means, including `None` cases. Use `:rtype:`
  only when there is no annotation.
- `:raises SomeError: when ...` for each exception that callers should handle.
- Indent continuation lines by four spaces.

## Layout (pydocstringformatter enforces it)

- Opening `"""` on its own line, then a **one-line summary that ends with a
  period**, then a blank line, then the body.
- **Keep the summary to one line.** pydocstringformatter puts a period at the
  end of the first line and splits the body after it. A two-line summary is
  mangled into "Queue the task, which." followed by "creates its hosted
  zone...". About 280 docstrings were repaired by putting each whole first
  sentence on the summary line, the only form the formatter leaves alone. Keep
  it that way.
- A body paragraph starts with a capital letter. A body that starts lower case
  usually means a summary was split.
- Use one blank line between paragraphs, and between the body and the fields.
- **pydocstringformatter capitalizes the first word.** A summary that starts
  with a name, e.g. `apply() creates ...`, becomes `Apply() creates ...`. Put
  the name in double backticks, which the formatter leaves alone, or rephrase.
  Start a module docstring with a sentence, not the module's dotted name:
  about 20 modules open with a mangled title such as `Smarter.common.utils`.

## Content

- **Module docstrings** say what the module is for, and how it fits in (see
  `smarter/smarter/apps/frontoffice/llmclient/manifest/brokers/custom_domain.py`). A
  one-line summary is never enough, not even for a small submodule of a
  package: the user rejected one-liners as "too brief". Write several
  paragraphs: what the module does and why it exists, the rules it enforces,
  how its functions work together and with the package's other modules (with
  cross-references), and a worked example where one helps. The model is
  `smarter/smarter/apps/frontoffice/appbuilder/assistant/references.py`, whose
  docstring the user worked through line by line and approved. Its order:

  1. **The summary names the module's role**, then what it does for the feature:
     "Discovery and Technical Reference: how App Builder learns what it can
     build an app with."
  2. **The purpose, before any mechanics**: what the feature is trying to do, and
     what it could not do without this module.
  3. **What it provides**, as a list whose items start with a bold label. Each
     item names the function or file that does it, so no reader has to ask "how
     does it get this list?"
  4. **How it works**: the steps in order, each tied to its function, then one
     concrete scenario ("My clinic misses calls at night...") followed through
     as real Python calls with their real results, or as the actual data.
  5. **Limits, trust and formats** last.

  Put each fact under the heading that it belongs to. Refer to things by name,
  never by position ("the last three"). State the general rule, not the case at
  hand: "read() returns long files in parts", not "this page is longer, so it
  comes in parts", which makes the reader work out what "this" and "it" are.
  Open every paragraph and list item with what is true, as `smarter-writing`
  says: "App Builder's LLM chooses these steps", not "These steps are not
  programmed anywhere". Use the active voice, and name who acts: "The system
  prompt instructs App Builder to trust these files", not "App Builder is told
  to trust these files". Assume that the LLM knows nothing about Smarter, and
  explain why each step of an example works, so that no result looks like magic.
  Repeat a noun rather than write "it", "this", "the files" or "the other two
  tools" when more than one thing could be meant. Cut a sentence that only
  restates another. Show a real example instead of
  describing one, and run it. Put the explanation in the docstring, not in a
  comment. Match the length to the module: a small one needs steps 1, 2 and 4.

- **Class docstrings** say what the class represents, its role in the module's
  work, when it is created, and which methods to start with. A data class says
  what one instance stands for. Don't repeat the module's docstring. Larger
  classes use bold pseudo-headings such as `**Features:**`, `**Parameters:**`,
  and `**Methods:**` (see `SmarterCommand` in
  `smarter/smarter/lib/django/management/base.py`).
- **The docstring of a Pydantic model that describes a tool's arguments is part of
  the LLM's prompt.** Pydantic puts it in the JSON Schema that the LLM receives,
  as in `appbuilder/assistant/tools.py`. Write it for the LLM, keep it short, and
  don't change it as part of a documentation pass.
- **Functions and methods** cover purpose, parameters, return value, exceptions,
  and side effects: database writes, Celery tasks queued, signals sent, cache
  invalidated, and AWS or Kubernetes calls.
- **Model fields** can be documented with `#:` comments above the field, which
  autodoc picks up:

  ```python
  #: Where the custom domain is in verification. A domain is Verified when its NS records are
  #: delegated to its Route53 hosted zone, and its TLS certificate is issued.
  verification_status = models.CharField(...)
  ```

- Say why, not only what, when the reason isn't obvious. For example: "update(),
  rather than save(), which sends llmclient signals."
- Be accurate. A docstring that describes old behavior is worse than none. When
  you change behavior, update the docstring in the same edit.

## Scripts that take command-line parameters

The docstring of a script's `main()` documents its command line: the exact format in a literal block
(`::`), then every parameter, what it means, and whether it is required. Write the format out in full,
never as "e.g.". See `main()` in `scripts/.github/workflows/commitlint/ai_review.py`. The line that
reads `sys.argv` gets its own comment too (`smarter-development`, "Comments").

## reST inside docstrings

- `double backticks` for literals: field names, values, commands, and file
  names.
- Cross-references: `:class:`~smarter.apps.frontoffice.llmclient.models.LLMClient``,
`:func:`~smarter.apps.frontoffice.llmclient.tasks.verify_custom_domain``, and `:meth:`,
  `:attr:`, `:mod:`. The `~` shows only the last component.
- Example code: `.. code-block:: python` (or `json`, `yaml`), followed by a
  blank line and indented content, or `::` at the end of a paragraph.
- Lists need a blank line before them.

## Test docstrings

A test module has a one-line docstring naming what it tests
(`"""Test SAMCustomDomainBroker."""`). A test method has a one-line docstring
stating the behavior it proves, when the name alone isn't clear:
`"""Apply() creates the CustomDomain, owned by the user."""`.

## Verify

- Run the pre-commit hooks on the file (`smarter-code-quality`): pydocstringformatter
  rewrites docstrings. Review its diff.
- If the object appears in the docs, run
  `skills/smarter-sphinx-docs/scripts/check-docs.sh` on the page that autodocs it
  (`smarter-sphinx-docs`). Don't build the docs.
