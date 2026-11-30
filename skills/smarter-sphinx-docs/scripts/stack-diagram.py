#!/usr/bin/env python3
"""
Draw docs/source/_static/smarter-stack.svg, the diagram of docs/source/smarter-platform.rst.

Usage: stack-diagram.py [output folder]   (default: docs/source/_static, from the repository root)

The complete stack of a deployed Smarter platform, from the application's pods down to the AWS VPC: the pods
of the Helm chart, the environment's subsystems (the chart's dependencies), the cluster's subsystems, the EKS
cluster's node groups and add-ons, the VPC, and the AWS services outside it. It describes the Helm chart
(helm/charts/smarter) and smarter-infrastructure (aws/terraform/vpc, kubernetes, kubernetes_ingress,
kubernetes_cert_manager, kubernetes_descheduler and smarter): keep it true when either changes. Edit the
function, run the script, and render the result to check it:
rsvg-convert -w 1875 <svg> -o <scratchpad>/smarter-stack.png. It reuses the Diagram class of
security-diagrams.py, so the two have the same look.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("security_diagrams", os.path.join(HERE, "security-diagrams.py"))
if _spec is None or _spec.loader is None:
    raise ImportError("security-diagrams.py not found")
diagrams = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(diagrams)
diagrams.OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(diagrams.REPO_ROOT, "docs/source/_static")

Diagram = diagrams.Diagram
WIDTH = 1250


def row(d, y, x0, width, gap, boxes):
    """Boxes side by side, from ``x0``, each ``width`` wide (or its own width), top-aligned at ``y``.

    Each box is (key, title, lines, kind, code) or (key, title, lines, kind, code, width).
    Returns the tallest box's height.
    """
    x = x0
    tallest = 0
    for spec in boxes:
        key, title, lines, kind, code = spec[:5]
        w = spec[5] if len(spec) > 5 else width
        tallest = max(tallest, d.box(key, x, y, w, title, lines, kind, code=code))
        x += w + gap
    return tallest


def smarter_stack():
    """The layers of a deployed Smarter platform, each inside the one that hosts it."""
    d = Diagram(
        "smarter-stack",
        WIDTH,
        1290,
        "The Smarter platform's complete stack",
        "the application's pods and its subsystems, on Kubernetes, in an AWS VPC",
        "An AWS VPC holds one Amazon EKS cluster. In the cluster, each environment of the platform has a namespace, "
        "installed by the smarter Helm chart, which runs Smarter's pods: smarter-api (Django on uvicorn), the Celery "
        "workers smarter-worker, smarter-worker-infrastructure, smarter-worker-tools and smarter-worker-extensions, "
        "Celery beat, the Smokescreen egress proxy, the bastion and the database backup CronJob; and the "
        "environment's subsystems, the chart's dependencies: MariaDB, Redis, Loki, Alloy, the optional Slack bot, and "
        "the optional Prometheus and Grafana. The cluster's subsystems, shared by every environment and installed by "
        "smarter-infrastructure, are Traefik, cert-manager, Calico (the Tigera operator), KEDA, the cluster "
        "autoscaler, metrics-server and the descheduler. The cluster runs on two managed node groups: smarter "
        "(spot) and stateful (one on-demand node for MariaDB, Redis and Loki), with the EKS "
        "add-ons CoreDNS, kube-proxy, the VPC CNI, the EKS Pod Identity Agent and the EBS CSI driver. The VPC's "
        "public subnets hold the Network Load Balancer and the NAT gateway; its private subnets hold the nodes; an "
        "S3 gateway endpoint keeps S3 traffic inside AWS. Outside the VPC, the platform uses Route53, SES, S3, ECR, "
        "CloudFront, IAM and CloudWatch.",
    )
    inner_x = 76
    inner_w = WIDTH - 2 * inner_x

    # the VPC, the cluster in it, and the environment's namespace in the cluster
    d.region(28, 76, WIDTH - 56, 1040, "AWS VPC · 192.168.0.0/20", fill="#FFFFFF")
    d.region(
        44,
        112,
        WIDTH - 88,
        868,
        "Amazon EKS cluster · Kubernetes 1.36",
        note="smarter-infrastructure (Terraform) creates everything below the namespace",
    )
    d.region(
        60,
        160,
        WIDTH - 120,
        470,
        "namespace smarter-platform-<environment>",
        note="the smarter Helm chart, one release per environment · Calico: default deny",
        fill="#F6F8FA",
    )

    # 1. Smarter's pods
    d.heading(inner_x, 222, inner_w, "Smarter's pods")
    gap = 12
    w6 = (inner_w - 5 * gap) / 6
    h = row(
        d,
        240,
        inner_x,
        w6,
        gap,
        [
            (
                "api",
                "smarter-api",
                ["the web console and", "REST, chat, cli api", "scaled by an HPA"],
                "core",
                "Django · uvicorn",
            ),
            ("worker", "smarter-worker", ["LLM calls and", "background tasks", "scaled by KEDA"], "core", "Celery"),
            ("worker_infra", "worker-infrastructure", ["DNS, certificates,", "Kubernetes, email"], "core", "Celery"),
            (
                "worker_tools",
                "worker-tools",
                ["LLM tool calls, away", "from the credentials"],
                "core",
                "Celery · no database",
            ),
            ("worker_ext", "worker-extensions", ["Extensions'", "tool calls"], "core", "Celery · no database"),
            ("beat", "smarter-beat", ["the schedule of the", "periodic tasks"], "core", "Celery beat"),
        ],
    )
    y = 240 + h + gap
    row(
        d,
        y,
        inner_x,
        w6,
        gap,
        [
            ("egress", "Egress proxy", ["logs every host that", "the pods contact"], "plain", "Smokescreen"),
            ("bastion", "Bastion", ["an operator's shell", "in the namespace"], "plain", "Debian"),
            ("job_backup", "Database backup", ["a daily dump of", "MariaDB, to S3"], "plain", "CronJob"),
        ],
    )

    # 2. the environment's subsystems
    d.heading(inner_x, 494, inner_w, "The environment's subsystems · the chart's dependencies")
    row(
        d,
        512,
        inner_x,
        w6,
        gap,
        [
            ("mariadb", "MariaDB", ["the platform's", "database"], "data", "Bitnami · :3306"),
            ("redis", "Redis", ["cache, sessions,", "Celery's broker"], "data", "Bitnami · :6379"),
            ("loki", "Loki", ["stores the pods'", "logs"], "data", "Grafana"),
            ("alloy", "Alloy", ["collects the logs,", "sends them to Loki"], "data", "Grafana"),
            ("slackbot", "Slack bot", ["asks a deployed", "LLMClient"], "data", "optional"),
            ("prometheus", "Prometheus, Grafana", ["metrics and", "dashboards"], "data", "optional · off"),
        ],
    )

    # 3. the cluster's subsystems
    d.region(60, 646, WIDTH - 120, 148, "The cluster's subsystems", note="shared by every environment")
    w7 = (inner_w - 6 * gap) / 7
    row(
        d,
        686,
        inner_x,
        w7,
        gap,
        [
            ("traefik", "Traefik", ["ingress controller,", "terminates TLS"], "plain", "ingress"),
            ("certmanager", "cert-manager", ["Let's Encrypt", "certificates"], "plain", "DNS-01"),
            ("calico", "Calico", ["network policies,", "on every node"], "plain", "tigera-operator"),
            ("keda", "KEDA", ["scales the workers", "on queue length"], "plain", "autoscaling"),
            ("autoscaler", "Autoscaler", ["adds and removes", "spot nodes"], "plain", "cluster-autoscaler"),
            ("metrics", "metrics-server", ["CPU and memory", "for the HPAs"], "plain", "kube-system"),
            ("descheduler", "Descheduler", ["rebalances pods", "across the nodes"], "plain", "descheduler"),
        ],
    )

    # 4. Kubernetes: the control plane, the managed node groups and the EKS add-ons
    d.region(60, 812, WIDTH - 120, 152, "Kubernetes", note="managed node groups in the private subnets")
    row(
        d,
        852,
        inner_x,
        0,
        gap,
        [
            ("control", "Control plane", ["managed by AWS", "IRSA: pod IAM roles"], "role", "Amazon EKS", 220),
            (
                "ng_smarter",
                "Node group smarter",
                ["the pods, 3 to 15", "t3.large, m5a.large ..."],
                "role",
                "SPOT",
                260,
            ),
            (
                "ng_stateful",
                "Node group stateful",
                ["MariaDB, Redis, Loki", "one t3.medium, tainted"],
                "role",
                "ON_DEMAND",
                260,
            ),
            (
                "addons",
                "EKS add-ons",
                ["CoreDNS · kube-proxy · VPC CNI", "Pod Identity · EBS CSI driver"],
                "role",
                "managed by AWS",
                inner_w - 220 - 260 - 260 - 3 * gap,
            ),
        ],
    )

    # 5. the VPC's own parts
    w4 = (WIDTH - 88 - 3 * gap) / 4
    row(
        d,
        996,
        44,
        w4,
        gap,
        [
            ("nlb", "Network Load Balancer", ["ports 80 and 443,", "to Traefik"], "plain", "public subnets"),
            ("nat", "NAT gateway", ["the nodes' only way", "out to the internet"], "plain", "public subnets"),
            ("private", "Private subnets", ["the nodes, no public IP", "one per availability zone"], "plain", "nodes"),
            ("s3endpoint", "S3 gateway endpoint", ["S3 and image pulls", "stay inside AWS"], "plain", "free"),
        ],
    )

    # outside the VPC: the AWS services the platform uses
    d.heading(28, 1150, WIDTH - 56, "AWS services, outside the VPC")
    w7 = (WIDTH - 56 - 6 * gap) / 7
    row(
        d,
        1168,
        28,
        w7,
        gap,
        [
            ("route53", "Route53", ["one record per host,", "uptime checks"], "outside", "DNS"),
            ("ses", "SES", ["the platform's", "email"], "outside", "email"),
            ("s3", "S3", ["static files,", "backups, exports"], "outside", "storage"),
            ("ecr", "ECR", ["images, and a pull-", "through cache"], "outside", "registry"),
            ("cloudfront", "CloudFront", ["serves the static", "files"], "outside", "CDN"),
            ("iam", "IAM", ["a role per pod", "through IRSA"], "outside", "identity"),
            ("cloudwatch", "CloudWatch", ["alarms and", "uptime alerts"], "outside", "monitoring"),
        ],
    )
    d.save()


if __name__ == "__main__":
    smarter_stack()
