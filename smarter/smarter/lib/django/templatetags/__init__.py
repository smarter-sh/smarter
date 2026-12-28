"""
The support code of the template tag that adds a React app to a Django template.

Vite, which builds the React app, gives each file a name that contains a hash of its content, and lists the names in
``manifest.json``. :mod:`~smarter.lib.django.templatetags.smarter_react_contract` models that file, and
:mod:`~smarter.lib.django.templatetags.smarter_react_templatetag_manager` finds the files that a page must load.
"""
