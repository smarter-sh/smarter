"""An SqlPlugin's example manifest."""

from datetime import datetime
from typing import Optional

from smarter_types import SAMPluginClasses

from smarter.apps.backoffice.llmtool.manifest.enum import (
    SAMPluginCommonSpecSelectorKeyDirectiveValues,
)
from smarter.apps.backoffice.llmtool.manifest.models.common import (
    Parameter,
    ParameterType,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.metadata import (
    SAMPluginCommonMetadata,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.spec import (
    SAMPluginCommonSpecPrompt,
    SAMPluginCommonSpecSelector,
)
from smarter.apps.backoffice.llmtool.manifest.models.common.plugin.status import (
    SAMPluginCommonStatus,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.const import (
    MANIFEST_KIND,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model import (
    SAMSqlPlugin,
)
from smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.spec import (
    SAMSqlPluginSpec,
    SqlData,
    TestValue,
)
from smarter.common.api import SmarterApiVersions
from smarter.common.conf import smarter_settings
from smarter.lib import json
from smarter.lib.typing import SmarterDictType

from .records import SqlPluginRecords


class SqlPluginExample(SqlPluginRecords):
    """An SqlPlugin's example manifest."""

    @classmethod
    def example_manifest(cls, kwargs: Optional[SmarterDictType] = None) -> SmarterDictType:
        """
        Use Pydantic models to generate an example manifest for SqlPlugin.

        This class method creates a sample manifest dictionary for the SqlPlugin,
        illustrating the required structure and fields. The example manifest includes
        metadata, specification, and SQL query details, demonstrating how to configure
        the plugin for use within the Smarter platform.

        :param kwargs: Optional dictionary of additional fields to include in the manifest.
        :returns: A dictionary representing the example manifest for the SqlPlugin.
        :rtype: dict

        See Also:

        - :py:class:`smarter.lib.manifest.enum.SAMKeys`
        - :py:class:`smarter.lib.manifest.enum.SAMMetadataKeys`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.sql_plugin.model.SAMSqlPlugin`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginClasses`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecSelectorKeyDirectiveValues`
        - :py:class:`smarter.apps.backoffice.llmtool.manifest.models.common.plugin.enum.SAMPluginCommonSpecPromptKeys`
        """
        # build out the sub-models first
        metadata = SAMPluginCommonMetadata(
            name="sql_example",
            pluginClass=SAMPluginClasses.SQL.value,
            description="Get additional information about courses available at Stackademy.",
            version="0.1.0",
            tags=["db", "sql", "database"],
            annotations={
                "smarter.sh/created_by": "smarter_sql_plugin_broker",
                "smarter.sh/plugin": "sql_example",
            },
        )
        selector = SAMPluginCommonSpecSelector(
            directive=SAMPluginCommonSpecSelectorKeyDirectiveValues.SEARCHTERMS.value,
            searchTerms=[
                "smarter",
                "users",
                smarter_settings.platform_admin_username,
            ],
        )
        prompt = SAMPluginCommonSpecPrompt(
            provider=smarter_settings.llm_default_provider,
            systemRole="You are a helpful sales agent for Stackademy. You can provide information about courses available at Stackademy.\n",
            model=smarter_settings.llm_default_model,
            temperature=smarter_settings.llm_default_temperature,
            maxTokens=smarter_settings.llm_default_max_tokens,
        )
        connection = "example_connection"
        sql_data = SqlData(
            sqlQuery="SELECT c.course_code, c.course_name, c.description, c.cost, prerequisite.course_code AS prerequisite_course_code, prerequisite.course_name AS prerequisite_course_name FROM courses c LEFT JOIN courses prerequisite ON c.prerequisite_id = prerequisite.course_id WHERE ((c.description LIKE CONCAT('%', {description}, '%')) OR ({description} IS NULL)) AND (c.cost <= {max_cost} OR {max_cost} IS NULL) ORDER BY c.prerequisite_id;\n",
            parameters=[
                Parameter(
                    name="max_cost",
                    type=ParameterType.NUMBER,
                    description="the maximum cost that a student is willing to pay for a course.",
                    required=False,
                    enum=None,
                    default=None,
                ),
                Parameter(
                    name="description",
                    type=ParameterType.STRING,
                    description="areas of specialization for courses in the catalogue.",
                    required=False,
                    enum=["AI", "mobile", "web", "database", "network", "neural networks"],
                    default=None,
                ),
            ],
            testValues=[
                TestValue(
                    name="description",
                    value="AI",
                ),
                TestValue(
                    name="max_cost",
                    value="500",
                ),
            ],
            limit=10,
        )

        spec = SAMSqlPluginSpec(
            selector=selector,
            prompt=prompt,
            connection=connection,
            sqlData=sql_data,
        )
        status = SAMPluginCommonStatus(
            accountNumber="0123456789",
            username=smarter_settings.platform_admin_username,
            recordLocator="example_record_locator",
            created=datetime(2024, 1, 1, 0, 0, 0),
            modified=datetime(2024, 1, 1, 0, 0, 0),
        )

        # build the full Pydantic model from the sub-models
        sam_sql_plugin = SAMSqlPlugin(
            apiVersion=SmarterApiVersions.V1,
            kind=MANIFEST_KIND,
            metadata=metadata,
            spec=spec,
            status=status,
        )

        return json.loads(sam_sql_plugin.model_dump_json())
