"""
The helper for Elastic Kubernetes Service (EKS), Amazon's managed Kubernetes, on which the platform runs.

Amazon operates the control plane of the cluster and can install its add-ons, and it launches the servers of its node
groups. It therefore knows things that Kubernetes itself does not report. This module asks Amazon about the cluster, and
creates the credentials with which kubectl may use it.

**What it provides**

- :class:`AWSEks`: the requests, for :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider`:

  - the credentials: :meth:`AWSEks.get_token` and :meth:`AWSEks.update_kubeconfig`;
  - the description of the cluster, for ``smarter status``: :meth:`AWSEks.get_kubernetes_info`;
  - its health, for the MCPServer's ``eks_status`` tool: :meth:`AWSEks.get_cluster_health`;
  - its resources, for the ledger: :meth:`AWSEks.get_cluster_resources`.
- :func:`health_issues`: the problems in any of EKS's descriptions.

Nothing here changes the cluster. The node groups of self-hosted LLMs are created elsewhere, by
:class:`~smarter.apps.backoffice.llmhost.services.nodegroups.EKSNodeGroupBackend`.
"""

import base64
import subprocess
import time
from typing import Optional

from botocore.exceptions import ClientError
from botocore.signers import RequestSigner

from smarter.apps.core.infrastructure.cluster_health import (
    AddonHealth,
    ClusterHealth,
    ClusterInsight,
    HealthIssue,
    NodeGroupHealth,
    version_key,
)
from smarter.common.conf import smarter_settings
from smarter.common.helpers.console_helpers import SmarterFormattedText
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .base import AWSBase
from .exceptions import AWSNotReadyError, SmarterAWSError

logger = logging.getSmarterLogger(__name__)

EKS_TOKEN_PREFIX = "k8s-aws-v1."
EKS_TOKEN_CLUSTER_HEADER = "x-k8s-aws-id"
EKS_TOKEN_LIFETIME_SECONDS = 600
"""
The time for which a token is used before another is created, in seconds.

EKS accepts a token for 15 minutes. Ten minutes leave a margin for a difference between the clocks of the cluster and
the worker.
"""


def health_issues(resource: SmarterDictType) -> tuple[HealthIssue, ...]:
    """
    Return the problems that EKS reports in its description of a cluster, a node group or an add-on.

    :param resource: The description, e.g. ``describe_nodegroup(...)["nodegroup"]``. Its ``health`` contains the
        ``issues``.
    :returns: The issues, in the order of EKS. The tuple is empty if there are none, or the description has no
        ``health``.
    """
    health = resource.get("health") or {}
    issues = []
    for issue in health.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        resource_ids = issue.get("resourceIds") or []
        issues.append(
            HealthIssue(
                code=str(issue.get("code", "")),
                message=str(issue.get("message", "")),
                resources=tuple(str(resource_id) for resource_id in resource_ids),
            )
        )
    return tuple(issues)


class AWSEks(AWSBase):
    """
    The platform's Kubernetes cluster, as Amazon sees it.

    The operator creates the cluster, normally with Terraform, and gives its name to Smarter in
    ``SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME``. Several environments of Smarter can share the cluster.

    The cluster is optional. Without its name, the platform runs, but cannot deploy LLMClients and self-hosted LLMs. The
    first attempt to use the cluster then logs an error that explains how to configure it.

    :class:`~smarter.apps.core.infrastructure.providers.aws.provider.AWSProvider` creates one instance when it is first
    used. The methods let the exceptions of boto3 through, and the provider translates them.
    """

    _client = None
    _client_type: str = "eks"
    _cluster_name_warned: bool = False
    """
    Whether the error about the missing cluster name was logged.

    All instances share the value, so it is logged once.
    """

    @property
    def eks(self):
        """
        The boto3 client of EKS.

        :raises AWSNotReadyError: If AWS does not accept the credentials.
        """
        client = self.client
        if not self.ready or not client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS EKS.")
        return client

    def cluster_name_is_set(self) -> bool:
        """
        Return whether the operator has configured the name of the cluster.

        If not, an error that explains how to configure it is logged, once for each Python process.

        :returns: True if ``smarter_settings.subsystem_k8s_cluster_name`` is set.
        """
        if smarter_settings.subsystem_k8s_cluster_name:
            return True
        if not AWSEks._cluster_name_warned:
            AWSEks._cluster_name_warned = True
            logger.error(
                SmarterFormattedText.banner(
                    "[KUBERNETES DISABLED] SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME is not set.",
                    "The platform runs without it, but LLMClients and LLMHosts are not deployed to Kubernetes.",
                    "To deploy them, add the name of your AWS EKS cluster to .env, and restart the platform:",
                    "",
                    "    SMARTER_SUBSYSTEM_K8S_CLUSTER_NAME=<your EKS cluster>",
                    "",
                    "The AWS credentials (AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION) must be able to",
                    "describe the cluster. See https://github.com/smarter-sh/smarter-infrastructure",
                )
            )
        return False

    def get_kubernetes_info(self) -> SmarterDictType:
        """
        Describe the cluster, for the ``smarter status`` command.

        :returns: A dict with the keys ``health``, ``platformVersion``, ``status`` and ``version``.
        :raises AWSNotReadyError: If AWS does not accept the credentials, or the name of the cluster is not configured.
        :raises botocore.exceptions.ClientError: If EKS cannot describe the cluster.
        """
        logger.debug("called")
        if not self.ready or not self.client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS EKS.")
        if not self.cluster_name_is_set():
            raise AWSNotReadyError(f"{self.formatted_class_name} k8s_cluster_name is not set.")
        response = self.client.describe_cluster(name=smarter_settings.subsystem_k8s_cluster_name)["cluster"]
        return {
            "health": response.get("health"),
            "platformVersion": response.get("platformVersion"),
            "status": response.get("status"),
            "version": response.get("version"),
        }

    def get_cluster_resources(self) -> dict[str, list[dict[str, str]]]:
        """
        Return the names and ARNs of the cluster, its add-ons and its node groups, for the inventory.

        :returns: Three lists, under the keys ``cluster``, ``addons`` and ``nodegroups``. Each item has a ``name`` and
            an ``arn``.
        :raises AWSNotReadyError: If AWS does not accept the credentials, or the name of the cluster is not configured.
        :raises botocore.exceptions.ClientError: If any of them cannot be read.
        """
        logger.debug("called")
        if not self.ready or not self.client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS EKS.")
        if not self.cluster_name_is_set():
            raise AWSNotReadyError(f"{self.formatted_class_name} k8s_cluster_name is not set.")
        cluster_name = smarter_settings.subsystem_k8s_cluster_name
        cluster = self.client.describe_cluster(name=cluster_name)["cluster"]
        addon_pages = self.client.get_paginator("list_addons").paginate(clusterName=cluster_name)
        addons = []
        for page in addon_pages:
            for name in page.get("addons", []):
                response = self.client.describe_addon(clusterName=cluster_name, addonName=name)
                addons.append(response["addon"])
        nodegroup_pages = self.client.get_paginator("list_nodegroups").paginate(clusterName=cluster_name)
        nodegroups = []
        for page in nodegroup_pages:
            for name in page.get("nodegroups", []):
                response = self.client.describe_nodegroup(clusterName=cluster_name, nodegroupName=name)
                nodegroups.append(response["nodegroup"])
        cluster_items = [{"name": cluster.get("name", cluster_name), "arn": cluster.get("arn", "")}]
        addon_items = [{"name": addon.get("addonName", ""), "arn": addon.get("addonArn", "")} for addon in addons]
        nodegroup_items = [
            {"name": nodegroup.get("nodegroupName", ""), "arn": nodegroup.get("nodegroupArn", "")}
            for nodegroup in nodegroups
        ]
        resources = {
            "cluster": cluster_items,
            "addons": addon_items,
            "nodegroups": nodegroup_items,
        }
        return resources

    def get_cluster_health(self) -> ClusterHealth:
        """
        Describe the health of the cluster: its control plane, node groups, add-ons and insights.

        The node groups, the add-ons and the insights are read separately. If one of them cannot be read, e.g. because
        the credentials do not permit ``eks:ListInsights``, it is named in ``ClusterHealth.errors`` with the error code
        of AWS, and the others are still returned.

        The method only reads. It calls ``DescribeCluster``, ``ListNodegroups``, ``DescribeNodegroup``, ``ListAddons``,
        ``DescribeAddon``, ``DescribeAddonVersions`` and ``ListInsights``.

        :returns: The health of the cluster.
        :raises AWSNotReadyError: If AWS does not accept the credentials, or the name of the cluster is not configured.
        :raises botocore.exceptions.ClientError: If the cluster itself cannot be described.
        """
        if not self.ready or not self.client:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to interact with AWS EKS.")
        if not self.cluster_name_is_set():
            raise AWSNotReadyError(f"{self.formatted_class_name} k8s_cluster_name is not set.")
        cluster_name = smarter_settings.subsystem_k8s_cluster_name
        if not cluster_name:
            raise AWSNotReadyError(f"{self.formatted_class_name} k8s_cluster_name is not set.")
        cluster = self.client.describe_cluster(name=cluster_name)["cluster"]
        health = ClusterHealth(
            name=str(cluster.get("name", cluster_name)),
            status=str(cluster.get("status", "")),
            version=str(cluster.get("version", "")),
            platform_version=str(cluster.get("platformVersion", "")),
            issues=health_issues(cluster),
        )

        try:
            health.nodegroups = self._nodegroups(cluster_name)
        except ClientError as e:
            health.errors.append(self._part_error("nodegroups", e))
        try:
            health.addons = self._addons(cluster_name, health.version)
        except ClientError as e:
            health.errors.append(self._part_error("addons", e))
        try:
            health.insights = self._insights(cluster_name)
        except ClientError as e:
            health.errors.append(self._part_error("insights", e))
        return health

    def _part_error(self, part: str, error: ClientError) -> str:
        """
        Log that a part of the cluster's health could not be read, and return a description of the error.

        :param part: The part, e.g. ``insights``.
        :param error: The error of AWS.
        :returns: The part and the error code, e.g. ``insights: AccessDeniedException``.
        """
        details = error.response.get("Error", {})
        code = details.get("Code", "ClientError")
        logger.warning("could not read %s: %s", part, code)
        return f"{part}: {code}"

    def _nodegroups(self, cluster_name: str) -> list[NodeGroupHealth]:
        """
        Describe every managed node group of the cluster, with one request for each.

        :param cluster_name: The name of the cluster.
        :returns: The node groups, in the order of EKS.
        :raises botocore.exceptions.ClientError: If they cannot be listed or described.
        """
        nodegroups = []
        paginator = self.eks.get_paginator("list_nodegroups")
        for page in paginator.paginate(clusterName=cluster_name):
            for name in page.get("nodegroups", []):
                response = self.eks.describe_nodegroup(clusterName=cluster_name, nodegroupName=name)
                nodegroup = response["nodegroup"]
                scaling = nodegroup.get("scalingConfig") or {}
                instance_types = nodegroup.get("instanceTypes") or []
                health = NodeGroupHealth(
                    name=str(nodegroup.get("nodegroupName", name)),
                    status=str(nodegroup.get("status", "")),
                    desired_size=scaling.get("desiredSize"),
                    min_size=scaling.get("minSize"),
                    max_size=scaling.get("maxSize"),
                    instance_types=tuple(instance_types),
                    capacity_type=str(nodegroup.get("capacityType", "")),
                    release_version=str(nodegroup.get("releaseVersion", "")),
                    issues=health_issues(nodegroup),
                )
                nodegroups.append(health)
        return nodegroups

    def _addons(self, cluster_name: str, kubernetes_version: str) -> list[AddonHealth]:
        """
        Describe every add-on of the cluster, with the newest version that is available for it.

        Two requests are sent for each add-on.

        :param cluster_name: The name of the cluster.
        :param kubernetes_version: The Kubernetes version of the cluster, e.g. ``1.33``, with which the newest version
            must be compatible.
        :returns: The add-ons, in the order of EKS.
        :raises botocore.exceptions.ClientError: If they cannot be listed or described.
        """
        addons = []
        paginator = self.eks.get_paginator("list_addons")
        for page in paginator.paginate(clusterName=cluster_name):
            for name in page.get("addons", []):
                response = self.eks.describe_addon(clusterName=cluster_name, addonName=name)
                addon = response["addon"]
                health = AddonHealth(
                    name=str(addon.get("addonName", name)),
                    version=str(addon.get("addonVersion", "")),
                    status=str(addon.get("status", "")),
                    latest_version=self._latest_addon_version(name, kubernetes_version),
                    issues=health_issues(addon),
                )
                addons.append(health)
        return addons

    def _latest_addon_version(self, name: str, kubernetes_version: str) -> Optional[str]:
        """
        Return the newest version of an add-on that EKS offers for a Kubernetes version.

        EKS does not document the order of its list, so the versions are compared by their numbers
        (:func:`~smarter.apps.core.infrastructure.cluster_health.version_key`). A failure is logged and not raised, so
        that the add-on is still described.

        :param name: The name of the add-on, e.g. ``coredns``.
        :param kubernetes_version: The Kubernetes version, e.g. ``1.33``.
        :returns: The newest version, e.g. ``v1.11.4-eksbuild.2``, or None if EKS offers none or it cannot be read, e.g.
            without the permission ``eks:DescribeAddonVersions``.
        """
        try:
            response = self.eks.describe_addon_versions(addonName=name, kubernetesVersion=kubernetes_version)
        except ClientError as e:
            logger.debug(
                "could not read the versions of %s: %s",
                name,
                e,
            )
            return None
        versions = []
        for addon in response.get("addons", []):
            for version in addon.get("addonVersions", []):
                versions.append(str(version.get("addonVersion", "")))
        if not versions:
            return None
        return max(versions, key=version_key)

    def _insights(self, cluster_name: str) -> list[ClusterInsight]:
        """
        Return the insights of EKS about the cluster, e.g. whether it is ready for the next Kubernetes version.

        :param cluster_name: The name of the cluster.
        :returns: The insights, in the order of EKS.
        :raises botocore.exceptions.ClientError: If they cannot be listed, e.g. without the permission
            ``eks:ListInsights``.
        """
        insights = []
        arguments: SmarterDictType = {"clusterName": cluster_name}
        while True:
            response = self.eks.list_insights(**arguments)
            for insight in response.get("insights", []):
                status = insight.get("insightStatus") or {}
                result = ClusterInsight(
                    name=str(insight.get("name", "")),
                    category=str(insight.get("category", "")),
                    status=str(status.get("status", "")),
                    reason=str(status.get("reason", "")),
                    kubernetes_version=str(insight.get("kubernetesVersion", "")),
                )
                insights.append(result)
            next_token = response.get("nextToken")
            if not next_token:
                return insights
            arguments["nextToken"] = next_token

    def update_kubeconfig(self) -> bool:
        """
        Write the kubeconfig file of the cluster, by running ``aws eks update-kubeconfig``.

        The output of the command is discarded, because it contains the number of the AWS account.

        :returns: True if the file was written. False if the name of the cluster or the AWS region is not configured, or
            the command failed, which is logged.
        """
        if not self.cluster_name_is_set():
            return False
        cluster_name = smarter_settings.subsystem_k8s_cluster_name
        region = smarter_settings.aws_region
        if not cluster_name or not region:
            logger.error(
                "k8s_cluster_name and aws_region must be set to update the kubeconfig.",
            )
            return False
        command = ["aws", "eks", "update-kubeconfig", "--region", region, "--name", cluster_name]
        try:
            # The aws cli prints "Added new context <cluster arn>", and the arn holds the AWS
            # account id, which the rest of the log masks. Errors still go to stderr.
            subprocess.check_call(command, stdout=subprocess.DEVNULL)  # nosec B603 B607
        except (subprocess.CalledProcessError, OSError) as e:
            logger.error("failed to update the kubeconfig: %s", e)
            return False
        logger.info(
            "kubectl is configured: it authenticates with the AWS credentials, through the kubeconfig of the EKS "
            "cluster %s in %s.",
            cluster_name,
            region,
        )
        return True

    def get_token(self) -> tuple[str, float]:
        """
        Create a token with which kubectl authenticates with the cluster, as ``aws eks get-token`` does.

        The token is a URL that asks AWS "as whom am I known?", signed in advance with the platform's credentials. The
        cluster opens the URL, and learns the identity of the caller from the answer. The signature is computed locally,
        so the method takes milliseconds, whereas the AWS command takes seconds to start.

        :returns: The token, and the time after which it should not be used, as :func:`time.time` expresses it.
        :raises AWSNotReadyError: If AWS does not accept the credentials, or the name of the cluster or the region is
            not configured.
        :raises SmarterAWSError: If the URL cannot be signed.
        """
        cluster_name = smarter_settings.subsystem_k8s_cluster_name
        region = self.aws_region
        if not self.ready or not self.aws_session or not cluster_name or not region:
            raise AWSNotReadyError(f"{self.formatted_class_name} is not ready to create an EKS token.")
        sts = self.aws_session.client("sts", region_name=region)
        signer = RequestSigner(
            sts.meta.service_model.service_id,
            region,
            "sts",
            "v4",
            self.aws_session.get_credentials(),
            self.aws_session.events,
        )
        url = signer.generate_presigned_url(
            {
                "method": "GET",
                "url": f"https://sts.{region}.amazonaws.com/?Action=GetCallerIdentity&Version=2011-06-15",
                "body": {},
                "headers": {EKS_TOKEN_CLUSTER_HEADER: cluster_name},
                "context": {},
            },
            region_name=region,
            expires_in=60,
            operation_name="",
        )
        if url is None:
            raise SmarterAWSError(f"{self.formatted_class_name} could not presign the EKS token url.")
        token = EKS_TOKEN_PREFIX + base64.urlsafe_b64encode(url.encode("utf-8")).decode("utf-8").rstrip("=")
        return token, time.time() + EKS_TOKEN_LIFETIME_SECONDS


__all__ = ["AWSEks"]
