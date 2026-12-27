# pylint: disable=C0115,W0212
"""
Django admin: the pages on which staff inspect and correct Secrets.

Users manage their credentials with manifests and the web console. An operator who supports them sometimes has to look
at the database row itself, for example to see whose Secret it is, or whether its value is the one that the user
expects. The admin pages are for that.

:class:`SecretAdmin` shows the Secrets that a staff user has ownership permission for, and :class:`SecretAdminForm`
handles the plain text of a value, which is not a field of the model. The module registers the page with Smarter's
restricted admin site.

**Security**

The change page displays the decrypted value to a user who has ownership permission for the Secret, and a masked one
to anyone else (:meth:`SecretAdmin.display_value`). The log contains only masked values and the names of the submitted
fields.
"""

from typing import Optional

from django import forms
from django.contrib import admin
from django.http.request import HttpRequest
from django.utils.safestring import mark_safe

from smarter.apps.core.account.admin.site import (
    SmarterCustomerModelAdmin,
    smarter_restricted_admin_site,
)
from smarter.apps.core.account.models import User, get_resolved_user
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging

from .models import Secret

logger = logging.getSmarterLogger(__name__)

VIEWER_ATTRIBUTE = "_admin_viewer"
"""The attribute of a Secret in which :meth:`SecretAdmin.get_object` stores the user who opened its page."""


class SecretAdminForm(forms.ModelForm):
    """
    The form of the Secret admin page, which adds a ``value`` field for the plain text of the credential.

    ``value`` is not a field of the model, which stores only the ciphertext. The form never contains the stored value:
    for an existing Secret, the field's initial value is ``********``. :meth:`SecretAdmin.save_model` encrypts what
    the user submits.

    :class:`SecretAdmin` creates the form for each request, and passes the ``user``. Without an authenticated user,
    every field is disabled.
    """

    value = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=True),
        help_text="Put your secret here...",
    )

    model = Secret
    list_display = ["name", "user_profile", "description", "expires_at", "value"]

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)  # Expecting the user to be passed in via kwargs
        # args and kwargs hold the submitted form data, with the secret's value, so only their keys are logged.
        logger.debug(
            "Initializing SecretAdminForm for user %s with %d args and kwargs keys: %s",
            self.user,
            len(args),
            sorted(kwargs),
        )
        super().__init__(*args, **kwargs)
        if not self.user or not isinstance(self.user, User) or not self.user.is_authenticated:
            logger.error(
                "SecretAdminForm initialized without an authenticated user. All fields will be read-only.",
            )
            for field in self.fields.values():
                field.disabled = True
            return

        def has_all_permission():
            """Return False: the form never reveals a stored value, whoever the user is."""
            return False

        if self.instance and self.instance.pk:
            logger.debug(
                "Initializing SecretAdminForm for existing Secret: %s",
                self.instance,
            )
            try:
                if has_all_permission():
                    instance: Secret = self.instance
                    self.fields["value"].initial = instance.get_secret(update_last_accessed=False)
                else:
                    logger.debug(
                        "User %s does not have permission to view the Secret value. Setting 'value' field to '********'.",
                        self.user,
                    )
                    self.fields["value"].initial = "********"
            # pylint: disable=broad-except
            except Exception as e:
                logger.exception(
                    "Failed to initialize 'value' field for Secret with id %s. Got the following error: %s",
                    self.instance.pk,
                    e,
                )
                self.fields["value"].initial = None

    def clean(self):
        """
        Check that the submitted data includes the ``value`` field, which may be blank.

        :returns: The cleaned data.
        :raises forms.ValidationError: If ``value`` is missing, e.g. because :meth:`clean_value` rejected it.
        """
        cleaned_data = super().clean()
        if not cleaned_data or "value" not in cleaned_data:
            raise forms.ValidationError("The 'value' field is required.")
        return cleaned_data

    def clean_value(self):
        """
        Check that the submitted value, if any, is a string.

        :returns: The value.
        :raises forms.ValidationError: If the value is not a string.
        """
        value = self.cleaned_data.get("value")
        if value and not isinstance(value, str):
            raise forms.ValidationError("The value must be a string.")
        return value


# @admin.register(Secret)
class SecretAdmin(SmarterCustomerModelAdmin, SmarterHelperMixin):
    """
    The admin page of Secrets.

    A Secret is an owned resource, so its visibility depends on ownership and role: a superuser sees every Secret, and
    a staff user their own and the shared ones of their account (:meth:`get_queryset`).
    :class:`~smarter.apps.core.account.admin.site.SmarterCustomerModelAdmin` applies the same permission to changing
    and deleting one.

    :meth:`display_value` shows the decrypted value on the change page. It needs to know the user, but Django passes
    only the Secret to a display method. :meth:`get_object` therefore stores the user on the Secret. One SecretAdmin
    serves every request, so it must never store anything about a request in its own attributes.
    """

    model = Secret

    form = SecretAdminForm
    readonly_fields = (
        "created_at",
        "updated_at",
        "last_accessed",
        "display_value",
    )
    fields = (
        "name",
        "user_profile",
        "description",
        "expires_at",
        "display_value",
    )
    list_display = ("user_profile", "name", "description", "created_at", "updated_at", "last_accessed", "expires_at")

    def get_object(self, request: HttpRequest, object_id: str, from_field: Optional[str] = None) -> Optional[Secret]:
        """
        Load the Secret of the page, and store the user who is looking at it on the Secret itself.

        Each request loads a Secret of its own, whereas all requests share this admin object. Storing the user on the
        Secret therefore keeps two people who open the page at the same time apart.

        :param request: The admin request.
        :param object_id: The Secret's id.
        :param from_field: The field that ``object_id`` refers to, if it isn't the primary key.
        :returns: The Secret, or None if it doesn't exist or the user has no ownership permission for it.
        """
        secret = super().get_object(request, object_id, from_field)
        if secret is not None:
            setattr(secret, VIEWER_ATTRIBUTE, request.user)
        return secret

    @admin.display(description="Value")
    def display_value(self, obj: Secret):
        """
        Return the value of a Secret as the user who opened the page may see it.

        The value is decrypted, without changing ``last_accessed``, before the permission is checked, so displaying
        the page sends ``secret_accessed`` in either case.

        :param obj: The Secret.
        :returns: The plain text if the user has ownership permission for the Secret. Otherwise the masked value, of
            which only the last characters are visible, or ``********`` if the user or the Secret cannot be
            determined.
        :raises SmarterValueError: If the value cannot be decrypted.
        """

        def has_all_permission(user: User) -> bool:
            """
            Return whether the user has ownership permission for the Secret, and may see its value.

            :returns: True for a superuser, the Secret's owner, and an administrator of the owner's account if the
                Secret is shared.
            """
            if Secret.objects.filter(pk=obj.pk).with_ownership_permission_for(user=user).exists():
                return True
            return False

        logger.debug("called for Secret: %s", str(obj))
        if not isinstance(obj, Secret):
            logger.error(
                "called with an object that is not a Secret instance: %s",
                obj,
            )
            return "********"

        viewer = getattr(obj, VIEWER_ATTRIBUTE, None)
        user = get_resolved_user(viewer) if viewer is not None else None
        if not isinstance(user, User):
            logger.error(
                "called without a user. Cannot determine permissions to display Secret value.",
            )
            return "********"

        retval = obj.get_secret(update_last_accessed=False)
        logger.debug(
            "Retrieved secret value for Secret %s. Checking permissions for user %s. Actual value: %s",
            str(obj),
            user,
            self.mask_string(retval),
        )

        if has_all_permission(user):
            logger.debug(
                "User %s has permission to view the Secret value. Displaying actual value.",
                user,
            )
            return retval

        logger.debug(
            "User %s does not have permission to view the Secret value. Displaying masked value.",
            user,
        )

        return self.mask_string(retval)

    def get_form(self, request, obj=None, change=False, **kwargs):
        """
        Return the class of the admin form, extended to receive the user of the request.

        :param request: The admin request.
        :param obj: The Secret that is being changed, or None if a new one is being added.
        :param change: True if an existing Secret is being changed.
        :param kwargs: Keyword arguments of Django's ``get_form()``.
        :returns: The form class.
        """
        # Get the base form class
        form = super().get_form(request, obj, change=change, **kwargs)

        # Create a dynamic subclass to inject the request/user at initialization
        # a class built from the form class that get_form() returned, which mypy can't use as a base.
        class CustomForm(form):  # type: ignore[misc,valid-type]
            def __init__(self, *args, **kwargs):
                # Inject custom kwargs here
                kwargs["user"] = request.user
                super().__init__(*args, **kwargs)

        return CustomForm

    def save_model(self, request: HttpRequest, obj: Secret, form: SecretAdminForm, change):
        """
        Encrypt the submitted value, if there is one, and save the Secret.

        A blank value leaves the stored one unchanged.

        :param request: The admin request.
        :param obj: The Secret.
        :param form: The submitted form.
        :param change: True if an existing Secret is being changed.
        :raises SmarterValueError: If a new Secret has no value.
        """
        value = form.cleaned_data.get("value")
        if value:
            obj.encrypted_value = Secret.encrypt(value=value)
        super().save_model(request, obj, form, change)

    def get_queryset(self, request: HttpRequest):
        """
        Return the Secrets that the user of the request has ownership permission for.

        :param request: The admin request.
        :returns: The Secrets, or an empty queryset if the request has no authenticated user.
        """
        user = get_resolved_user(request.user)  # type: ignore
        qs = super().get_queryset(request)
        if not isinstance(user, User):
            return qs.none()
        return Secret.objects.with_ownership_permission_for(user=user).filter(id__in=qs)


class CustomPasswordWidget(forms.Widget):
    """
    A form widget that displays a link to a "change password" page in place of a password.

    It renders no input, so a form that contains it never submits or reveals the password. The link is relative to the
    change page of a user in the Django admin, ``../password/``.
    """

    def render(self, name, value, attrs=None, renderer=None):
        """
        Return the link to the "change password" page.

        The arguments, which Django passes to every widget, are ignored.

        :param name: The name of the form field.
        :param value: The value of the form field.
        :param attrs: The HTML attributes of the widget.
        :param renderer: The form renderer.
        :returns: The HTML of the link.
        """
        url = "../password/"  # relative to the change page, works in Django admin
        return mark_safe(f'<a href="{url}" style="color: blue;">CHANGE PASSWORD</a>')  # nosec


smarter_restricted_admin_site.register(Secret, SecretAdmin)
