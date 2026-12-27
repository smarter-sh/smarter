Django Settings
===============

Smarter's Django settings are Python modules in ``smarter.settings``: a base that every environment shares, and one module
per environment, such as ``smarter.settings.prod``. The defaults run on AWS without changes when Smarter's Terraform
scripts created the infrastructure.

To change a setting for your own installation, override it instead of editing Smarter's code: see
:doc:`/smarter-platform/overrides`. Values that Smarter itself defines, rather than Django, are attributes of
:doc:`smarter_settings </smarter-framework/developer-reference/smarter-settings>`. Django documents its own settings at
`docs.djangoproject.com <https://docs.djangoproject.com/en/6.0/ref/settings/>`_.

.. toctree::
    :maxdepth: 1

    settings/base
    settings/overrides
    settings/utils
