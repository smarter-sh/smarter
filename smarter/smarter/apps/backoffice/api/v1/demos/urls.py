"""
URL configuration for the api's demo end points, ``/api/v1/demos/``.

These serve the fictional data that the platform's example resources query, e.g. the
Stackademy course catalogue of the Stackademy ApiPlugin, and the tools of Stackademy's
enrollment Interview: its promo code check, its quote and its submission.
"""

from django.urls import path

from .const import namespace
from .views.stackademy import StackademyCourseCatalogueView
from .views.stackademy_enrollment import (
    StackademyEnrollmentQuoteView,
    StackademyEnrollmentView,
    StackademyPromoCodeCheckView,
)

app_name = namespace


class ApiV1DemoUrls:
    """
    The names of the routes of the demo endpoints.

    :attr:`namespace` ends with a colon, so a route's full name is the two joined:

    .. code-block:: python

        from django.urls import reverse

        url = reverse(ApiV1DemoUrls.namespace + ApiV1DemoUrls.STACKADEMY_ENROLLMENT)
    """

    namespace = f"api:v1:{namespace}:"
    """The full namespace of the routes, with its trailing colon."""

    STACKADEMY_COURSE_CATALOGUE = "stackademy_course_catalogue"
    """The course catalogue, which the Stackademy ApiPlugin queries."""

    STACKADEMY_PROMO_CODE_CHECK = "stackademy_promo_code_check"
    """The check of a promo code, the enrollment Interview's validator."""

    STACKADEMY_ENROLLMENT_QUOTE = "stackademy_enrollment_quote"
    """The price of an enrollment, the enrollment Interview's quote."""

    STACKADEMY_ENROLLMENT = "stackademy_enrollment"
    """The submission of an enrollment, the enrollment Interview's last step."""


# /api/v1/demos/ is the main entry point
urlpatterns = [
    path(
        "stackademy/course-catalogue/",
        StackademyCourseCatalogueView.as_view(),
        name=ApiV1DemoUrls.STACKADEMY_COURSE_CATALOGUE,
    ),
    path(
        "stackademy/promo-codes/check/",
        StackademyPromoCodeCheckView.as_view(),
        name=ApiV1DemoUrls.STACKADEMY_PROMO_CODE_CHECK,
    ),
    path(
        "stackademy/enrollments/quote/",
        StackademyEnrollmentQuoteView.as_view(),
        name=ApiV1DemoUrls.STACKADEMY_ENROLLMENT_QUOTE,
    ),
    path(
        "stackademy/enrollments/",
        StackademyEnrollmentView.as_view(),
        name=ApiV1DemoUrls.STACKADEMY_ENROLLMENT,
    ),
]
