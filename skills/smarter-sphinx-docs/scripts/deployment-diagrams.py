#!/usr/bin/env python3
"""
Draw the two diagrams of how Smarter is released, deployed and hosted on AWS.

Usage: deployment-diagrams.py [output folder]   (default: docs/source/_static/deployment, from the repository root)

- release-and-deploy.svg: the three repositories and who runs what. smarter-sh/smarter releases one image
  and one Helm chart for everyone; your copy of smarter-infrastructure builds the clusters and the
  environments, with Terraform; your copy of smarter-deploy deploys each release to every environment. It is
  drawn for any operator, with made-up names: the example.com domain, the installation ``acme`` and two
  regions.
- aws-request-path.svg: what a request meets inside AWS, from Route53 to the pods: the delegated hosted
  zones and their records, CloudFront and S3 for static files, the Network Load Balancer, Traefik, the
  certificates from cert-manager, the environment's Ingresses, and the pods behind them.

They describe smarter-infrastructure (aws/regions, aws/terraform/smarter, route53, kubernetes_ingress),
smarter-deploy (installations/, the Deploy workflow), this repository's Build workflow and deploy action, and
the Helm chart: keep them true when any of those changes. Edit a function, run the script, and render the
result to check it: rsvg-convert -w 1875 <svg> -o <scratchpad>/<name>.png. It reuses the Diagram class of
security-diagrams.py, so they have the same look.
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
diagrams.OUT_DIR = (
    sys.argv[1] if len(sys.argv) > 1 else os.path.join(diagrams.REPO_ROOT, "docs/source/_static/deployment")
)

Diagram = diagrams.Diagram
WIDTH = 1250


# ---------------------------------------------------------------------------------------------------------------
# release-and-deploy.svg
# ---------------------------------------------------------------------------------------------------------------
def release_and_deploy():
    """The upstream release, your infrastructure and your deployments, and what each one hands the next."""
    d = Diagram(
        "release-and-deploy",
        WIDTH,
        1060,
        "How Smarter is released and deployed",
        "one image and one chart for everyone; your own infrastructure and deployments",
        "The smarter-sh/smarter repository releases Smarter: its Tests workflow runs on every pull request, its "
        "Build workflow runs semantic-release on every merge into main, pushes one signed Docker image to Docker "
        "Hub and one signed Helm chart to GHCR, and its Publish workflow publishes the documentation. Every "
        "installation in the world runs that same image. Your copy of smarter-infrastructure, which you apply with "
        "Terragrunt when the infrastructure changes, builds one EKS cluster per AWS region, with its VPC, Traefik, "
        "cert-manager and an ECR pull-through cache, and one Kubernetes namespace per environment, with its DNS "
        "zones, certificates, email, buckets, IAM roles and Kubernetes Secrets, including the Fernet key. "
        "Your copy of smarter-deploy holds one settings file per environment, named for its host, and a Deploy "
        "workflow that, for a release's tag, checks out smarter at that tag and runs its deploy action against "
        "every environment: it reads the environment's Kubernetes Secrets and runs helm upgrade with the "
        "release's chart. The pods pull the image from Docker Hub through the cluster's ECR pull-through cache. "
        "The example shows two kinds of installation: a dedicated one, acme.example.com, with its "
        "alpha.acme.example.com, and a multi-tenant console in each region, such as us-west-2.console.example.com.",
    )

    # 1: the upstream project
    d.heading(28, 92, 1194, "1 · smarter-sh/smarter releases Smarter, for everyone")
    y = 116
    d.box(
        "tests",
        28,
        y,
        250,
        "Tests",
        ["every pull request to main", "Python suite in shards,", "chart and script tests"],
        code="test.yml",
    )
    d.box(
        "publish",
        28,
        y + 126,
        250,
        "Publish",
        ["after Build", "the docs, to docs.smarter.sh"],
        code="publish.yml",
    )
    d.box(
        "build",
        318,
        y,
        330,
        "Build",
        [
            "every merge into main",
            "semantic-release: version, tag, notes",
            "one image, signed with cosign, and SBOM",
            "one Helm chart, signed",
        ],
        kind="core",
        code="build.yml",
    )
    d.box(
        "dockerhub",
        688,
        y,
        300,
        "Docker Hub",
        ["one image for every installation", "tags: 1.7.0, 1.7, 1, latest"],
        kind="data",
        code="mcdaniel0073/smarter:1.7.0",
    )
    d.box(
        "ghcr",
        688,
        y + 110,
        300,
        "GHCR",
        ["the release's Helm chart"],
        kind="data",
        code="ghcr.io/smarter-sh/charts/smarter",
    )
    d.arrow([d.right("tests"), d.left("build", dy=-40)], kind="blue")
    bx, by, bw, bh = d.boxes["build"]
    d.arrow([(bx, by + bh - 20), (300, by + bh - 20), (300, 290), (278, 290)], kind="blue")
    d.arrow([d.right("build", dy=-30), d.left("dockerhub", dy=-30 + (bh - d.boxes["dockerhub"][3]) / 2)], kind="blue")
    gx, gy, gw, gh = d.boxes["ghcr"]
    d.arrow([(bx + bw, by + bh - 16), (668, by + bh - 16), (668, gy + gh / 2), (686, gy + gh / 2)], kind="blue")
    d.text(
        1008,
        y + 124,
        "smarter-sh/smarter deploys nothing.",
        size=11.5,
        weight="bold",
        fill=diagrams.MUTED,
    )
    for i, line in enumerate(
        [
            "It holds the deploy action, because",
            "the action must match each release's",
            "chart; your smarter-deploy runs it.",
        ]
    ):
        d.text(1008, y + 144 + 18 * i, line, size=11, fill=diagrams.MUTED, italic=True)

    # 2 and 3: what you run
    top = 360
    d.heading(28, top, 560, "2 · your smarter-infrastructure, when infrastructure changes")
    d.heading(632, top, 590, "3 · your smarter-deploy, on every release")

    y = top + 26
    h_stack = d.box(
        "stack",
        28,
        y,
        560,
        "One cluster per region",
        [
            "VPC, EKS and its node groups, Calico network policies",
            "Traefik and its Network Load Balancer, cert-manager",
            "ECR pull-through cache for Docker Hub, KEDA",
        ],
        kind="plain",
        code="aws/regions/<region>/stack/",
    )
    d.box(
        "env",
        28,
        y + h_stack + 16,
        560,
        "One namespace per environment",
        [
            "Route53 zones, cert-manager issuers, Ingresses",
            "SES, S3 buckets, CloudFront, IAM roles (IRSA)",
            "Kubernetes Secrets: database, admin, Django, Fernet key",
        ],
        kind="plain",
        code="aws/regions/<region>/<installation>/<environment>/",
    )
    d.arrow([d.bottom("stack"), d.top("env")])

    h_settings = d.box(
        "settings",
        632,
        y,
        590,
        "One settings file per environment",
        [
            "region, domain, namespace, replicas, features",
            "secrets in a GitHub Environment of the same name",
        ],
        code="installations/acme.example.com.env",
    )
    d.box(
        "deploy",
        632,
        y + h_settings + 16,
        590,
        "Deploy, for every environment",
        [
            "checks out smarter at the release's tag",
            "runs its deploy action: reads the namespace's Secrets,",
            "then helm upgrade with that release's chart",
        ],
        kind="core",
        code="started by a release event, or by hand with a tag",
    )
    d.arrow([d.bottom("settings"), d.top("deploy")])

    # the release reaches smarter-deploy
    d.arrow(
        [(bx + 165, by + bh), (bx + 165, 330), (1100, 330), (1100, y - 4)],
        kind="blue",
        dashed=True,
        label="release event, with the tag",
        label_at=(700, 324),
    )

    # 4: your AWS account
    region_top = 690
    d.heading(28, region_top, 1194, "4 · your AWS account: any number of regions, each with one cluster")
    ry = region_top + 22
    d.region(28, ry, 640, 236, "EKS cluster in us-west-2", fill="#FFFFFF")
    d.region(690, ry, 532, 236, "EKS cluster in eu-west-1", fill="#FFFFFF")
    ny = ry + 36
    d.box(
        "ns-acme",
        44,
        ny,
        196,
        "acme.example.com",
        ["dedicated, one customer", "prod environment"],
        kind="data",
        code="smarter-acme-prod",
    )
    d.box(
        "ns-acme-alpha",
        252,
        ny,
        196,
        "alpha.acme.example.com",
        ["the same customer's", "test environment"],
        kind="data",
        code="smarter-acme-alpha",
    )
    d.box(
        "ns-console-a",
        460,
        ny,
        196,
        "us-west-2.console…",
        ["multi-tenant, many", "accounts, prod"],
        kind="data",
        code="smarter-console-prod",
    )
    d.box(
        "ns-console-b",
        706,
        ny,
        220,
        "eu-west-1.console…",
        ["multi-tenant, many", "accounts, prod"],
        kind="data",
        code="smarter-console-prod",
    )
    d.box(
        "ns-beta",
        940,
        ny,
        266,
        "beta.example.org",
        ["another dedicated installation,", "placed near its customer"],
        kind="data",
        code="smarter-beta-prod",
    )
    d.box(
        "cache-a",
        44,
        ny + 118,
        612,
        "ECR pull-through cache",
        ["every pod pulls the one Docker Hub image through its own region's cache"],
        kind="outside",
    )
    d.box(
        "cache-b",
        706,
        ny + 118,
        500,
        "ECR pull-through cache",
        ["the same image, cached in this region"],
        kind="outside",
    )

    # what each repository writes into the clusters
    ex, ey, ew, eh = d.boxes["env"]
    d.arrow(
        [(ex + 500, ey + eh), (ex + 500, ny - 2)],
        label="terragrunt apply, by you",
        label_at=(ex + 510, ey + eh + 22),
        label_anchor="start",
    )
    dx, dy, dw, dh = d.boxes["deploy"]
    d.arrow(
        [(dx + 300, dy + dh), (dx + 300, ny - 2)],
        kind="blue",
        label="helm upgrade, per environment",
        label_at=(dx + 310, dy + dh + 22),
        label_anchor="start",
    )
    # Docker Hub feeds both caches
    hx, hy, hw, hh = d.boxes["dockerhub"]
    d.arrow(
        [(hx + hw, hy + hh - 14), (1000, hy + hh - 14), (1000, 200), (1236, 200), (1236, ny + 150), (1208, ny + 150)],
        kind="green",
        dashed=True,
    )
    d.text(1232, ry - 8, "image pulls", size=10.5, fill=diagrams.GREEN, anchor="end", italic=True)

    d.legend(
        990,
        [
            ("blue", False, "release and deployment"),
            ("grey", False, "infrastructure, applied by you"),
            ("green", True, "image pull"),
            (None, False, "cluster"),
        ],
    )
    d.save()


# ---------------------------------------------------------------------------------------------------------------
# aws-request-path.svg
# ---------------------------------------------------------------------------------------------------------------
def aws_request_path():
    """From a host name to a pod: the hosted zones, the edge, the ingress and the namespace."""
    d = Diagram(
        "aws-request-path",
        WIDTH,
        1180,
        "Inside AWS: from DNS to the pods",
        "one environment of a dedicated installation, acme.example.com; a multi-tenant console is the same",
        "Your root domain's hosted zone, example.com, delegates the environment's zone, acme.example.com, with an "
        "NS record; that zone delegates the api zone, api.acme.example.com. smarter-infrastructure creates both "
        "zones. The platform host and the api host are alias A records to the cluster's Network Load Balancer; "
        "cdn.acme.example.com is an alias to a CloudFront distribution, which serves static files from a private "
        "S3 bucket with an ACM certificate from us-east-1; the zone also holds SES's verification, DKIM and DMARC "
        "records. Each deployed LLMClient gets its own A record in the api zone, created by the "
        "smarter-worker-infrastructure pod. The root domain's own A record points to the marketing site, never to "
        "the platform. A multi-tenant installation's zone, such as us-west-2.console.example.com, is delegated in "
        "the same way from a shared zone, console.example.com. Inside the VPC, the Network Load Balancer in the "
        "public subnets sends traffic to Traefik, in its own namespace, which terminates TLS with certificates "
        "that cert-manager gets from Let's Encrypt with a DNS-01 challenge in Route53, and routes by host to the "
        "environment's Ingresses: the platform host, the api host and each LLMClient's host. They all reach the "
        "smarter-api Service and its pods, which use MariaDB and Redis in the namespace and queue work for the "
        "Celery workers. Outbound traffic leaves through the egress proxy and the NAT gateway; S3 is reached "
        "through a gateway endpoint; email goes out through SES.",
    )

    # 1: DNS
    d.heading(28, 92, 1194, "1 · Route53: each zone delegates the next")
    y = 118
    d.box(
        "root",
        28,
        y,
        300,
        "example.com",
        ["your root domain's zone, made by you", "NS → acme.example.com", "A → your marketing site, not Smarter"],
        kind="outside",
        code="hosted zone",
    )
    d.box(
        "platform-zone",
        368,
        y,
        420,
        "acme.example.com",
        [
            "A (alias) acme.example.com → load balancer",
            "A (alias) cdn.acme.example.com → CloudFront",
            "NS → api.acme.example.com",
            "TXT, CNAME: SES verification, DKIM, DMARC",
        ],
        kind="role",
        code="hosted zone, one per environment",
    )
    d.box(
        "api-zone",
        828,
        y,
        394,
        "api.acme.example.com",
        [
            "A (alias) api.acme.example.com → load balancer",
            "A <llmclient>.<account>.api.acme.example.com",
            "    one per deployed LLMClient, made by",
            "    smarter-worker-infrastructure",
        ],
        kind="role",
        code="hosted zone, one per environment",
    )
    d.arrow([d.right("root"), d.left("platform-zone")], label="NS", label_at=(348, y + 60))
    d.arrow([d.right("platform-zone"), d.left("api-zone")], label="NS", label_at=(808, y + 60))
    for i, line in enumerate(
        [
            "A multi-tenant console is delegated the same way:",
            "console.example.com → us-west-2.console.example.com",
            "→ api.us-west-2.console.example.com",
        ]
    ):
        d.text(28, y + 134 + 16 * i, line, size=11, fill=diagrams.MUTED, italic=True)

    # 2: the edge, outside the VPC
    edge_top = 318
    d.heading(28, edge_top, 1194, "2 · the edge")
    ey = edge_top + 26
    d.box(
        "cloudfront",
        28,
        ey,
        240,
        "CloudFront",
        ["cdn.acme.example.com", "ACM certificate, from us-east-1"],
        kind="outside",
    )
    d.box(
        "s3",
        28,
        ey + 104,
        240,
        "S3: static files",
        ["the console's build, CSS, images", "read only by CloudFront"],
        kind="data",
    )
    d.arrow([d.bottom("cloudfront"), d.top("s3")])
    d.box(
        "nlb",
        300,
        ey,
        922,
        "Network Load Balancer",
        ["in the VPC's public subnets; one per cluster, shared by every environment and installation on it"],
        kind="outside",
        code="created by Traefik's Service",
    )

    # DNS answers
    pz = d.boxes["platform-zone"]
    d.arrow([(pz[0] + 60, pz[1] + pz[3]), (pz[0] + 60, 300), (148, 300), (148, ey - 2)], dashed=True)
    d.arrow([(pz[0] + 200, pz[1] + pz[3]), (pz[0] + 200, ey - 2)], dashed=True)
    az = d.boxes["api-zone"]
    d.arrow([(az[0] + 200, az[1] + az[3]), (az[0] + 200, ey - 2)], dashed=True)

    # 3: the cluster
    k_top = 548
    d.region(28, k_top, 1194, 548, "EKS cluster, in the VPC's private subnets", fill="#FFFFFF")
    d.region(48, k_top + 40, 360, 300, "namespace traefik", note="shared by every environment")
    tx = 64
    d.box(
        "traefik",
        tx,
        k_top + 90,
        328,
        "Traefik",
        ["terminates TLS", "routes each request by its host"],
        kind="core",
    )
    d.box(
        "certmanager",
        tx,
        k_top + 210,
        328,
        "cert-manager",
        ["a ClusterIssuer per zone", "Let's Encrypt, DNS-01 in Route53"],
        kind="plain",
    )
    d.arrow([d.top("certmanager"), d.bottom("traefik")], label="certificates", label_at=(tx + 240, k_top + 200))
    nb = d.boxes["nlb"]
    d.arrow([(tx + 276, nb[1] + nb[3]), (tx + 276, k_top + 88)], kind="blue")

    ns_x = 430
    d.region(ns_x, k_top + 40, 772, 488, "namespace smarter-acme-prod", note="one per environment, from the Helm chart")
    d.box(
        "ingresses",
        ns_x + 16,
        k_top + 90,
        740,
        "Ingresses",
        [
            "acme.example.com, api.acme.example.com: made by smarter-infrastructure",
            "each LLMClient's host, and each custom domain's: made by smarter-worker-infrastructure",
        ],
        kind="role",
    )
    d.arrow([d.right("traefik"), (ns_x + 14, k_top + 130)], kind="blue")
    d.box(
        "api",
        ns_x + 16,
        k_top + 210,
        360,
        "smarter-api",
        ["the Service and its pods: Django on uvicorn", "the web console, the api, each LLMClient"],
        kind="core",
    )
    d.box(
        "workers",
        ns_x + 396,
        k_top + 210,
        360,
        "Celery workers and beat",
        ["smarter-worker, -infrastructure,", "-tools, -extensions; smarter-beat"],
        kind="plain",
    )
    d.arrow([d.bottom("ingresses", dx=-190), d.top("api")], kind="blue")
    d.box(
        "mariadb",
        ns_x + 16,
        k_top + 330,
        236,
        "MariaDB",
        ["the database", "backed up nightly to S3"],
        kind="data",
    )
    d.box(
        "redis",
        ns_x + 268,
        k_top + 330,
        220,
        "Redis",
        ["cache and Celery's queues"],
        kind="data",
    )
    d.box(
        "egress",
        ns_x + 504,
        k_top + 330,
        252,
        "egress proxy",
        ["the only way out for", "tool calls and LLM requests"],
        kind="warn",
    )
    d.arrow([d.right("api"), d.left("workers")], label="tasks", label_at=(ns_x + 386, k_top + 202))
    a = d.boxes["api"]
    d.arrow([(a[0] + 80, a[1] + a[3]), (a[0] + 80, k_top + 328)])
    d.arrow([(a[0] + 300, a[1] + a[3]), (a[0] + 300, k_top + 328)])
    w = d.boxes["workers"]
    d.arrow([(w[0] + 200, w[1] + w[3]), (w[0] + 200, k_top + 328)])
    d.text(
        ns_x + 16,
        k_top + 470,
        "Out of the VPC: the egress proxy through the NAT gateway to LLM providers and the web; S3 through a",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )
    d.text(
        ns_x + 16,
        k_top + 488,
        "gateway endpoint; email through SES. The pods sign in to AWS with their own IAM roles (IRSA).",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )
    d.text(
        64,
        k_top + 400,
        "Other environments and installations on",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )
    d.text(
        64,
        k_top + 418,
        "this cluster have their own namespaces,",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )
    d.text(
        64,
        k_top + 436,
        "zones and Ingresses, behind the same",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )
    d.text(
        64,
        k_top + 454,
        "load balancer and Traefik.",
        size=11,
        fill=diagrams.MUTED,
        italic=True,
    )

    d.legend(
        1116,
        [
            ("blue", False, "a request"),
            ("grey", True, "DNS answer"),
            ("grey", False, "inside the platform"),
            (None, False, "boundary: cluster or namespace"),
        ],
    )
    d.save()


if __name__ == "__main__":
    release_and_deploy()
    aws_request_path()
