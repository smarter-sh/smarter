"""
A Plugin that returns static data stored in the Plugin itself.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Static Plugin: The plugin that defines the static data, organized by inquiry type, that it returns to the
       LLM.
    2. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the Static
       Plugin.

.. note::

    The structure of ``spec.data.staticData`` has semantic meaning. Its keys are the *inquiry types* that the LLM can
    request, and each key's value is the data returned for that inquiry type. Keys of nested dicts are inquiry types
    too. In the example manifest below, the LLM can request ``contact``, ``biographical``, ``salesPromotions`` or
    ``couponCodes``.

.. sphinx note: /_example-manifests/ is the clone of smarter-sh/example-manifests that docs/source/conf.py makes.

.. literalinclude:: /_example-manifests/smarter/plugins/static/everlasting-gobstopper.yaml
    :language: yaml
    :caption: 1.) Example Static Plugin Manifest

From `plugins/static/everlasting-gobstopper.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/plugins/static/everlasting-gobstopper.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

.. literalinclude:: /_example-manifests/smarter/llm-clients/llmclient-example.yaml
    :language: yaml
    :caption: 2.) Example LLMClient Manifest

From `llm-clients/llmclient-example.yaml
<https://github.com/smarter-sh/example-manifests/blob/main/smarter/llm-clients/llmclient-example.yaml>`__ in the
:doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.

:class:`StaticPlugin` combines the classes of this package, each of which holds one part of the plugin:

    - ``records``: its manifest and database rows.
    - ``example``: its example manifest.
    - ``inquiry``: its tool's inquiry types, and how the value for each is found in its data.
    - ``tool_calls``: the value that the LLM asked for.
    - ``common``: the logging switch that these modules share.
"""

from typing import Optional

from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.model import (
    SAMPluginCommon,
)

from .example import StaticPluginExample
from .tool_calls import StaticPluginToolCalls


class StaticPlugin(StaticPluginToolCalls, StaticPluginExample):
    """
    A plugin whose tool returns facts that are written in its manifest.

    It suits what changes rarely, e.g. a company's contact details, a price list or a founder's biography. The tool has
    one argument, ``inquiry_type``, whose permitted values are the keys of the data, so that the LLM reads only the part
    that it needs.

    .. code-block:: python

        plugin = StaticPlugin(user_profile=user_profile, name="everlasting_gobstopper")
        plugin.inquiry_types
        # ['contact', 'biographical', 'sales_promotions', 'coupon_codes']
        plugin.tool_call_fetch_plugin_response({"inquiry_type": "contact"})

    :param args: Passed on to :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`.
    :param manifest: The manifest to create or update the plugin from, if any.
    :param kwargs: Passed on to :class:`~smarter.apps.backoffice.llmtool.plugin.base.PluginBase`, e.g. ``user_profile``
        and ``name``.

    See :class:`~smarter.apps.backoffice.llmtool.models.PluginDataStatic`.
    """

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        super().__init__(*args, manifest=manifest, **kwargs)
