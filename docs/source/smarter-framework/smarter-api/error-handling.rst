CLI Error Handling
===================

Smarter API V1 CLI base view (see :py:class:`smarter.apps.backoffice.api.v1.cli.views.base.CliBaseApiView`) implements a common
error handling mechanism in its
``dispatch`` method. This mechanism captures and maps exceptions to a finite set of
HTTP status codes, ensuring consistent error responses across the CLI API.

Error responses are returned in a structured JSON format using the
:class:`smarter.apps.core.journal.http.SmarterJournaledJsonErrorResponse` class,
which properly formats the error details for CLI client consumption.


.. code-block:: python

        try:
            return super().dispatch(request, *args, **kwargs)
        except Exception as e:
            status: int = HTTPStatus.INTERNAL_SERVER_ERROR.value

            if type(e) in (SAMBrokerNotImplementedError,):
                status = HTTPStatus.NOT_IMPLEMENTED.value
            elif type(e) in (SAMBrokerNotReadyError,):
                status = HTTPStatus.SERVICE_UNAVAILABLE.value
            elif type(e) in (SAMBrokerNotFoundError,):
                status = HTTPStatus.NOT_FOUND.value
            elif type(e) in (SAMBrokerReadOnlyError,):
                status = HTTPStatus.METHOD_NOT_ALLOWED.value
            elif type(e) in (
                SmarterAPIV1CLIViewNotAuthenticatedError,
                SmarterInvalidApiKeyError,
                SmarterTokenError,
                NotAuthenticated,
                AuthenticationFailed,
                AttributeError,  # can be raised by a django admin decorator if request or request.user is None
            ):
                status = HTTPStatus.FORBIDDEN.value
            elif type(e) in (
                SAMBrokerError,
                SmarterValueError,
                SmarterIlligalInvocationError,
                SmarterBusinessRuleViolationError,
            ):
                status = HTTPStatus.BAD_REQUEST.value
            elif type(e) in (
                SmarterChatappViewError,
                SmarterLLMClientException,
                DocsError,
                SmarterPluginError,
                SmarterConfigurationError,
                SmarterInfrastructureError,
                SmarterException,
            ):
                status = HTTPStatus.INTERNAL_SERVER_ERROR.value

            return SmarterJournaledJsonErrorResponse(
                request=request,
                thing=self.manifest_kind,
                command=self.command,
                e=e,
                status=status,
                stack_trace=traceback.format_exc(),
            )
