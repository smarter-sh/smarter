"""
The profile image in the web console's user menu: ``/api/web/account/profile-image/``, which uploads or removes it.

The console shows an image of the signed-in user. This endpoint lets the user replace it with one of their own
(``POST``), and remove that again (``DELETE``).

**How it works**

:class:`ProfileImageView` finds the user profile that the console acts as, because a user has one image in each
account. :class:`ProfileImageForm` validates the upload, and the image is saved to the profile. The view then
invalidates the cached profile and image URL, and returns the URL of the image that the console shows from now on.

**Rules**

- An image is at most :data:`PROFILE_IMAGE_MAX_BYTES`, and has one of the formats in
  :data:`PROFILE_IMAGE_CONTENT_TYPES`. SVG isn't one of them, because an SVG file can contain a script.
- A user can change only their own image.
"""

from http import HTTPStatus

from django import forms, http
from django.utils.translation import gettext_lazy as _

from smarter.apps.core.account.caching import get_cached_avatar_url
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.session.profile_selection import selected_user_profile_id
from smarter.apps.core.account.views.base import SmarterAuthenticatedNeverCachedWebView
from smarter.lib import logging
from smarter.lib.django.waffle import SmarterWaffleSwitches

logger = logging.getSmarterLogger(__name__, any_switches=[SmarterWaffleSwitches.ACCOUNT_LOGGING])

PROFILE_IMAGE_MAX_BYTES = 2 * 1024 * 1024
"""The largest profile image that a user may upload, in bytes: 2 MiB."""

PROFILE_IMAGE_CONTENT_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
"""
The content types of the images that a user may upload.

SVG isn't one of them, because an SVG file can contain a script.
"""


class ProfileImageForm(forms.ModelForm):
    """
    Validate an uploaded profile image, and save it to the user's profile.

    :class:`ProfileImageView` creates the form from the request's files, with the user's
    :class:`~smarter.apps.core.account.models.UserProfile` as its instance. Django's image field checks, with Pillow,
    that the file is an image. :meth:`clean_profile_image` then checks its size and its format. The form's errors are
    returned to the console, which shows them to the user.
    """

    class Meta:
        """Meta class for ProfileImageForm."""

        model = UserProfile
        fields = ["profile_image"]

    def clean_profile_image(self):
        """
        Require an image of an allowed format and size.

        The format is checked by the content type that the browser declares.

        :returns: The uploaded file.
        :raises forms.ValidationError: If no file was sent, or it is too large, or its format isn't allowed.
        """
        image = self.cleaned_data.get("profile_image")
        if not image or "profile_image" not in self.files:
            raise forms.ValidationError(_("Choose an image to upload."))
        if image.size > PROFILE_IMAGE_MAX_BYTES:
            raise forms.ValidationError(_("The image must be 2 MB or smaller."))
        if getattr(image, "content_type", None) not in PROFILE_IMAGE_CONTENT_TYPES:
            raise forms.ValidationError(_("The image must be a PNG, JPEG, GIF or WebP file."))
        return image


class ProfileImageView(SmarterAuthenticatedNeverCachedWebView):
    """
    Upload or remove the signed-in user's own profile image.

    Route: ``/api/web/account/profile-image/``. ``POST`` takes a multipart form with a ``profile_image`` file, which
    replaces any earlier upload. ``DELETE`` removes the upload, and the console shows the image of the user's OAuth
    provider instead or, without one, the default image.

    Both answer ``{"profile_image_url": "..."}``, with the URL of the image that is now shown. ``POST`` answers
    ``400``, with the form's errors by field, for a file that is refused.
    """

    def own_user_profile(self, request) -> UserProfile:
        """
        Return the user profile whose image the request changes, read from the database because it will be saved.

        It is the profile that the user chose in the user menu for this session, or their newest if they haven't
        chosen one. See :mod:`smarter.apps.core.account.session.profile_selection`. The view's setup has already
        refused a user who has no profile.

        :param request: The request.
        :returns: The profile.
        """
        user_profiles = UserProfile.objects.filter(user=request.user)
        profile_id = selected_user_profile_id.get()
        selected = user_profiles.filter(pk=profile_id).first() if profile_id else None
        return selected or user_profiles.order_by("-pk").first()  # type: ignore[return-value]

    def _response(self, request, user_profile: UserProfile) -> http.JsonResponse:
        """
        Invalidate the caches that contain the user's image, and return the URL of the image that is now shown.

        :param request: The request.
        :param user_profile: The profile whose image changed.
        :returns: ``{"profile_image_url": "..."}``, as JSON.
        """
        UserProfile.get_cached_object(invalidate=True, user=request.user, account=user_profile.account)
        UserProfile.get_cached_object(invalidate=True, pk=user_profile.pk)
        url = get_cached_avatar_url(user_id=request.user.id, invalidate=True)
        return http.JsonResponse(status=HTTPStatus.OK.value, data={"profile_image_url": url})

    def post(self, request, *args, **kwargs):
        """
        Save an uploaded profile image, and delete the previous one from storage.

        :param request: The request, whose files contain ``profile_image``.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The URL of the new image, as JSON; or the form's errors, with ``400``.
        """
        user_profile = self.own_user_profile(request)
        previous = user_profile.profile_image.name if user_profile.profile_image else None
        form = ProfileImageForm(request.POST, request.FILES, instance=user_profile)
        if not form.is_valid():
            logger.warning(
                "rejected a profile image from user %s: %s",
                request.user,
                form.errors.as_json(),
            )
            return http.JsonResponse(status=HTTPStatus.BAD_REQUEST.value, data=form.errors)
        form.save()
        if previous:
            user_profile.profile_image.storage.delete(previous)
        logger.info("saved a profile image for user %s", request.user)
        return self._response(request, user_profile)

    def delete(self, request, *args, **kwargs):
        """
        Delete the user's uploaded profile image, if there is one, from the profile and from storage.

        :param request: The request.
        :param args: Unused.
        :param kwargs: Unused.
        :returns: The URL of the image that is now shown, as JSON.
        """
        user_profile = self.own_user_profile(request)
        if user_profile.profile_image:
            user_profile.profile_image.delete(save=True)
            logger.info("removed the profile image of user %s", request.user)
        return self._response(request, user_profile)
