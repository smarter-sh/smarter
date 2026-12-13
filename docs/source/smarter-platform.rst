Platform Administration Guide
===============================

The Smarter platform is a batteries-included solution
that is designed to provide large organizations with a robust and scalable foundation
for deploying and managing :doc:`AI applications <smarter-resources>` in production environments.

Smarter runs natively on :doc:`Kubernetes <smarter-framework/technologies/kubernetes>` in
the cloud at :doc:`Amazon Web Services (AWS) <smarter-framework/technologies/aws>`.
It provides the necessary :doc:`infrastructure <smarter-platform/cloud-infrastructure>` and services to host and manage
:doc:`AI-driven workflows, agents and llmclients <smarter-resources/smarter-llmclient>` that
are :doc:`securely integrated <smarter-resources/smarter-llmtool>` to
enterprise data sources and systems.

Organizations that already have AI applications usually install Smarter for its
:doc:`Proxy <smarter-resources/smarter-proxy>` first, which puts those applications under one set of budgets,
guardrails and access controls, with an audit trail, without rebuilding them. See
`Getting Started With Smarter Proxy Service <https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__.

This guide is for whoever runs the platform. That can be your own IT team or a Smarter hosting partner:
see the :ref:`hosting options <smarter-hosting-options>`.

.. image:: _static/smarter-stack.svg
   :alt: The complete stack, each layer inside the one that hosts it. An AWS VPC holds one Amazon EKS
         cluster. Each environment has a namespace, installed by the smarter Helm chart, with Smarter's pods
         (smarter-api, the Celery workers smarter-worker, smarter-worker-infrastructure, smarter-worker-tools
         and smarter-worker-extensions, Celery beat, the egress proxy, the bastion and the database backup
         CronJob) and the environment's subsystems (MariaDB, Redis, Loki, Alloy, the optional Slack bot,
         and the optional Prometheus and Grafana). The cluster's subsystems, shared by every environment, are
         Traefik, cert-manager, Calico, KEDA, the cluster autoscaler, metrics-server and the descheduler. The
         cluster runs on the managed node groups smarter (spot) and stateful (on demand),
         with the EKS add-ons CoreDNS, kube-proxy, the VPC CNI, the Pod Identity Agent and the EBS CSI driver.
         The VPC holds the Network Load Balancer, the NAT gateway, the private subnets and an S3 gateway
         endpoint; outside it, the platform uses Route53, SES, S3, ECR, CloudFront, IAM and CloudWatch.

The Smarter platform's fundamental building blocks to this extent are:

- This documentation. See `Smarter Documentation <https://docs.smarter.sh/>`__
- Managed Docker containers. See `Smarter on DockerHub <https://hub.docker.com/r/mcdaniel0073/smarter>`__
- Managed Helm charts. See `Smarter Helm Chart <https://artifacthub.io/packages/helm/project-smarter/smarter>`__
- Managed cloud infrastructure. See `Smarter Terraforms <https://github.com/smarter-sh/smarter-infrastructure>`__
- Broad support for our developer ecosystem. See `Smarter Developer Resources <https://smarter.sh/>`__

.. toctree::
   :maxdepth: 1
   :caption: Platform Administration Guide

   smarter-platform/installation
   smarter-platform/configuration
   smarter-platform/system-administration
   smarter-platform/trouble-shooting
