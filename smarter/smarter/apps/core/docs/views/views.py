"""
The documentation pages of the SAM kinds: the example manifests and the JSON Schemas.

A person who writes a manifest needs a valid example to start from, and the schema that the manifest must satisfy.
These pages show both, for every kind of Smarter Application Manifest (SAM).

**How it works**

Django only answers with the web console's page, and the console fetches the content. For example, a user opens
``/docs/manifest/llmclient/``:

1. :class:`DocsExampleManifestView` checks with :func:`is_sam_kind` that ``llmclient`` is a kind, and answers ``404``
   if it isn't.
2. The view returns the console's page (:class:`~smarter.apps.core.platform.console.app.ConsoleAppView`).
3. The console reads the list of kinds from its session (``samKinds``), and the example from the public CLI API, at
   ``/api/v1/cli/example-manifest/<kind>/``. The page of a schema reads ``/api/v1/cli/json-schema/<kind>/`` instead.

The pages are public, as those API routes are.
"""

from django.http import Http404, HttpRequest, HttpResponse

from smarter.apps.core.platform.console.app import ConsoleAppView
from smarter.apps.core.platform.sam.kinds import SAMKinds


def is_sam_kind(kind: str) -> bool:
    """
    Return whether the kind in a URL is a SAM kind.

    The comparison ignores case, because the URLs of the documentation are in lower case.

    :param kind: The kind, e.g. ``llmclient`` or ``LLMClient``.
    :returns: True if the kind exists.
    """
    kinds = [name.lower() for name in SAMKinds.all()]
    return kind.lower() in kinds


class DocsExampleManifestsView(ConsoleAppView):
    """
    The index of the example manifests, where a user finds one to start from: ``GET /docs/manifests/``.

    A manifest is the YAML file that describes a Smarter resource, such as an LLMClient, a Guardrail or a Secret. The
    CLI's ``smarter apply`` creates the resource from it. The page explains what a manifest is, and links to the example
    of each kind.

    ``/docs/`` redirects here. Anyone may open the page without signing in. The web console renders it, so the view only
    returns the console's page.
    """


class DocsJsonSchemasView(ConsoleAppView):
    """
    The index of the JSON Schemas, the exact rules that manifests must follow: ``GET /docs/json-schemas/``.

    An example shows one valid manifest. A schema describes all of them: every field, its type, and whether it is
    required. A program can read it, for example an editor that checks a manifest while the user types. The page
    explains what the schemas are for, and links to the schema of each kind.

    Anyone may open the page without signing in. The web console renders it, so the view only returns the console's
    page.
    """


class DocsKindView(ConsoleAppView):
    """
    The base class of the pages that document one kind of resource, such as LLMClient or Guardrail.

    :class:`DocsExampleManifestView` shows the kind's example manifest, and :class:`DocsJsonSchemaView` its JSON Schema.
    Both inherit :meth:`get`, which answers ``404`` if the kind in the URL doesn't exist.

    The check is necessary because the web console's page is the same for every URL. Without it, a misspelled kind would
    be answered with ``200`` and a page that has nothing to show.
    """

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the web console's page if the URL names a SAM kind.

        :param request: The request.
        :param args: The URL's positional arguments, of which there are none.
        :param kwargs: The URL's keyword arguments, among them ``kind``.
        :returns: The console's page, or ``503`` if the console isn't installed.
        :raises Http404: If the kind does not exist.
        """
        kind = kwargs.get("kind", "")
        if not is_sam_kind(kind):
            raise Http404(f"{kind} is not a kind of Smarter resource.")
        return super().get(request, *args, **kwargs)


class DocsExampleManifestView(DocsKindView):
    """
    An example manifest of one kind, for users to copy: ``GET /docs/manifest/<kind>/``.

    For example, ``/docs/manifest/llmclient/`` shows an LLMClient as YAML. A user copies it, changes the name and
    whatever else differs, and applies it. The Smarter CLI's help links to this page.

    Anyone may open it without signing in. An unknown kind is answered with ``404``. The console loads the example from
    ``/api/v1/cli/example-manifest/<kind>/``.
    """


class DocsJsonSchemaView(DocsKindView):
    """
    The JSON Schema of one kind's manifest: ``GET /docs/json-schema/<kind>/``.

    It answers what the example can't: which other fields a manifest may have, and which values each accepts. For
    example, ``/docs/json-schema/guardrail/`` shows the fields of a Guardrail.

    Anyone may open the page without signing in. An unknown kind is answered with ``404``. The console loads the schema
    from ``/api/v1/cli/json-schema/<kind>/``.
    """


__all__ = [
    "DocsExampleManifestView",
    "DocsExampleManifestsView",
    "DocsJsonSchemaView",
    "DocsJsonSchemasView",
    "DocsKindView",
    "is_sam_kind",
]
