"""
The urls of the Connection app's REST api, below ``/api/v1/connections/``.

The list is empty. Connections are managed with the cli api, ``/api/v1/cli/``, like every other SAM resource. The module
exists because the api's url configuration includes one such module for each app.
"""

from typing import Union

from django.urls import URLPattern, URLResolver

from .const import namespace

app_name = namespace

urlpatterns: list[Union[URLPattern, URLResolver]] = []
