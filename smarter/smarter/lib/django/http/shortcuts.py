# pylint: disable=C0115,W1113
"""
Response classes that render an HTML page with a message.

Each class renders the template for its status code, e.g. ``404.html``, with a single context variable, ``message``.
Each has a default message, which should be replaced with a more specific one where possible.
"""

from http import HTTPStatus
from typing import Optional

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from smarter.lib.typing import SmarterDictType


class SmarterHttpResponse(HttpResponse):
    """
    A response that renders a template with a message.

    :param request: The HTTP request.
    :param error_message: The message, available in the template as ``message``. Defaults to a generic message.
    :param status_code: The HTTP status code. Defaults to 200.
    :param template_file: The name of the template. Defaults to ``"200.html"``.
    :param args: Additional positional arguments for ``HttpResponse``.
    :param kwargs: Additional keyword arguments for ``HttpResponse``. The default ``content_type`` is ``"text/html"``.
    :raises django.template.TemplateDoesNotExist: If the template doesn't exist.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.http.shortcuts import SmarterHttpResponse

        def my_view(request):
            return SmarterHttpResponse(
                request,
                error_message="Custom error occurred.",
                status_code=400,
                template_file="400.html"
            )
    """

    status_code: int
    context: SmarterDictType = {}

    def __init__(
        self,
        request: HttpRequest,
        error_message: Optional[str] = None,
        status_code: int = HTTPStatus.OK.value,
        template_file: str = "200.html",
        *args,
        **kwargs,
    ):
        kwargs.setdefault("content_type", "text/html")
        self.status_code: int = status_code
        if not error_message:
            error_message = "Something went wrong! Please try again later."
        self.context = {"message": error_message}
        rendered = render(request=request, template_name=template_file, context=self.context)
        content = rendered.content
        super().__init__(content, *args, **kwargs)


class SmarterHttpErrorResponse(SmarterHttpResponse):
    """
    The base class of the responses that report an error to the user.

    It allows code that processes responses, e.g. a test or a middleware, to recognize every kind of error with one
    ``isinstance()`` check. Return one of the subclasses, which set the status code.
    """


class SmarterHttpResponseBadRequest(SmarterHttpErrorResponse):
    """
    A ``400 Bad Request`` response, which renders the ``400.html`` template.

    :param request: The HTTP request.
    :param error_message: The message. Defaults to a generic message.
    :param args: Additional positional arguments for :class:`SmarterHttpErrorResponse`.
    :param kwargs: Additional keyword arguments for :class:`SmarterHttpErrorResponse`.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.http.shortcuts import SmarterHttpResponseBadRequest

        def my_view(request):
            if not request.GET.get("important_param"):
                return SmarterHttpResponseBadRequest(
                    request,
                    error_message="Missing required parameter: important_param"
                )
    """

    def __init__(self, request: HttpRequest, error_message: Optional[str] = None, *args, **kwargs):
        status_code: int = HTTPStatus.BAD_REQUEST.value
        if not error_message:
            error_message = "Dohhhh, that's a bad request my friend."
        template_file = "400.html"
        super().__init__(
            request,
            error_message,
            status_code,
            template_file,
            *args,
            **kwargs,
        )


class SmarterHttpResponseForbidden(SmarterHttpErrorResponse):
    """
    A ``403 Forbidden`` response, which renders the ``403.html`` template.

    :param request: The HTTP request.
    :param error_message: The message. Defaults to a generic message.
    :param args: Additional positional arguments for :class:`SmarterHttpErrorResponse`.
    :param kwargs: Additional keyword arguments for :class:`SmarterHttpErrorResponse`.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.http.shortcuts import SmarterHttpResponseForbidden

        def my_view(request):
            if not request.user.has_perm("myapp.can_access"):
                return SmarterHttpResponseForbidden(
                    request,
                    error_message="You do not have permission to access this resource."
                )
    """

    def __init__(self, request: HttpRequest, error_message: Optional[str] = None, *args, **kwargs):
        status_code: int = HTTPStatus.FORBIDDEN.value
        if not error_message:
            error_message = "Awe shucks, you're not allowed to do that."
        template_file = "403.html"
        super().__init__(
            request,
            error_message,
            status_code,
            template_file,
            *args,
            **kwargs,
        )


class SmarterHttpResponseNotFound(SmarterHttpErrorResponse):
    """
    A ``404 Not Found`` response, which renders the ``404.html`` template.

    :param request: The HTTP request.
    :param error_message: The message. Defaults to a generic message.
    :param args: Additional positional arguments for :class:`SmarterHttpErrorResponse`.
    :param kwargs: Additional keyword arguments for :class:`SmarterHttpErrorResponse`.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.http.shortcuts import SmarterHttpResponseNotFound

        def my_view(request, pk):
            obj = MyModel.objects.filter(pk=pk).first()
            if obj is None:
                return SmarterHttpResponseNotFound(
                    request,
                    error_message="The requested object does not exist."
                )
    """

    def __init__(self, request: HttpRequest, error_message: Optional[str] = None, *args, **kwargs):
        status_code: int = HTTPStatus.NOT_FOUND.value
        if not error_message:
            error_message = "Oh no!!! We couldn't find that page."
        template_file = "404.html"
        super().__init__(
            request,
            error_message,
            status_code,
            template_file,
            *args,
            **kwargs,
        )


class SmarterHttpResponseServerError(SmarterHttpErrorResponse):
    """
    A ``500 Internal Server Error`` response, which renders the ``500.html`` template.

    :param request: The HTTP request.
    :param error_message: The message. Defaults to a generic message.
    :param args: Additional positional arguments for :class:`SmarterHttpErrorResponse`.
    :param kwargs: Additional keyword arguments for :class:`SmarterHttpErrorResponse`.

    **Example:**

    .. code-block:: python

        from smarter.lib.django.http.shortcuts import SmarterHttpResponseServerError

        def my_view(request):
            try:
                process(request)
            except Exception:
                logger.exception("failed")
                return SmarterHttpResponseServerError(
                    request,
                    error_message="An unexpected error occurred."
                )
    """

    def __init__(self, request: HttpRequest, error_message: Optional[str] = None, *args, **kwargs):
        status_code: int = HTTPStatus.INTERNAL_SERVER_ERROR.value
        if not error_message:
            error_message = "Ugh!!! Something went wrong on our end."
        template_file = "500.html"
        super().__init__(
            request,
            error_message,
            status_code,
            template_file,
            *args,
            **kwargs,
        )
