"""
A Plugin that returns static data stored in the Plugin itself.

.. note::

    This is a complex AI resource that exists within the following class hierarchy

    1. Smarter Static Plugin: The plugin that defines the static data, organized by inquiry type, that it returns to the LLM.
    2. Smarter LLMClient: The prompting resource (LLMClient, Agent, Workflow unit, etcetera) that includes the Static Plugin.

.. note::

    The structure of ``spec.data.staticData`` has semantic meaning. Its keys are the
    *inquiry types* that the LLM can request, and each key's value is the data returned
    for that inquiry type. Keys of nested dicts are inquiry types too. In the example
    manifest below, the LLM can request ``contact``, ``biographical``,
    ``salesPromotions`` or ``couponCodes``.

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
    Implements a plugin that returns a static JSON object stored within the plugin itself.

    This class is intended for use cases where plugin data is immutable at runtime and fully defined in the manifest or configuration. The static data is exposed via the plugin interface and can be accessed through function calls, including those compatible with OpenAI's function calling API.

    Typical uses include providing product details, company contact information, sales promotions, coupon codes, or biographical background. The plugin supports both manifest-based and Django ORM-based initialization for flexible integration.

    **Key Features:**

        - Returns static data defined in the plugin manifest or configuration.
        - Integrates with Django ORM for plugin data persistence.
        - Provides a tool definition compatible with OpenAI function calling.
        - Handles serialization and validation of static data.
        - Emits signals when the plugin is called and when it responds.

    :param manifest: Optional manifest object for plugin initialization.
    :type manifest: Optional[SAMStaticPlugin]
    :param args: Additional positional arguments.
    :type args: tuple
    :param kwargs: Additional keyword arguments.
    :type kwargs: dict

    .. note::

        Signals are emitted on plugin call and response for observability and integration.

    .. seealso::

        :class:`PluginBase`
        :class:`PluginDataStatic`
        :class:`PluginStaticSerializer`
        `OpenAI Function Calling Quickstart <https://platform.openai.com/docs/assistants/tools/function-calling/quickstart>`_

    **Example Use Cases:**

        - Providing static product information for an llmclient.
        - Supplying company contact details or promotional codes.
        - Returning biographical information about a company founder.
    """

    def __init__(
        self,
        *args,
        manifest: Optional[SAMPluginCommon] = None,
        **kwargs,
    ):
        super().__init__(*args, manifest=manifest, **kwargs)
