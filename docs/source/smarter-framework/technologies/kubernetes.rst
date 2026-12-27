Kubernetes
==================

Smarter runs on `Kubernetes <https://kubernetes.io/>`__ in production, and it is also a client of its own cluster. This page
covers both:

- **Installing**: a published Helm chart deploys the platform's pods and what they depend on.
- **Managing resources**: while it runs, Smarter creates and deletes Kubernetes resources for its users, e.g. an Ingress for
  each deployed :doc:`LLMClient </smarter-resources/smarter-llmclient>` and a StatefulSet for each self-hosted
  :doc:`vectorstore </smarter-resources/smarter-vectorstore>`. It does so with ``kubectl``, which works the same way with
  any cluster.

To install a platform, follow :doc:`/smarter-platform/installation/production-deployment`.

The Kubernetes Service
----------------------

Smarter manages the resources of its Kubernetes cluster, for example the Ingress of each
LLMClient, and the StatefulSet of each self-hosted vectorstore, with the Kubernetes service of
the :doc:`infrastructure services <infrastructure>`. It uses
`kubectl <https://kubernetes.io/docs/reference/kubectl/>`__, the command-line tool for
Kubernetes, with the kubeconfig that the cloud provider writes, for example with
``aws eks update-kubeconfig`` for AWS EKS. kubectl works the same with any cluster, so the
service does not depend on the cloud.

.. code-block:: python

  from string import Template
  from smarter.apps.core.infrastructure.services import infrastructure

  with open("k8s/ingress.yaml.tpl", encoding="utf-8") as ingress_template:
      template = Template(ingress_template.read())
      manifest = template.substitute(ingress_values)
  infrastructure.kubernetes.apply_manifest(manifest)

Applying a manifest that provisions billable cloud resources, for example a
PersistentVolumeClaim, which provisions a block storage volume, or a Service of type
LoadBalancer, sends the infrastructure's billable resource signals, and records the resources
in the infrastructure resource ledger.

.. toctree::
   :maxdepth: 1
   :caption: Kubernetes Service Technical Reference

   kubernetes/helper.rst

Helm Chart
----------

The Smarter Framework includes a Helm chart for deploying Smarter on Kubernetes. The chart is published at `ArtifactHUB - Smarter <https://artifacthub.io/packages/helm/project-smarter/smarter>`__.

Installation
~~~~~~~~~~~~~~~

.. code-block:: bash

   helm install my-release oci://ghcr.io/smarter-sh/charts/smarter -f my-values.yaml

Examples
~~~~~~~~~~~~~~~

.. code-block:: yaml

  # Example values.yaml
  global:
    replicaCount: 3        # pods of the api, the workers and the egress proxy, and their autoscalers' minimum: 1 lite, 3 production
  api:
    workers: 1             # uvicorn worker processes per pod, about 290 MB each; scale with pods, not workers
    limitConcurrency: 100  # per worker; uvicorn answers 503 above it
    resources:
      requests:
        cpu: "250m"        # what the scheduler reserves, and what the HPA's CPU target is measured against
        memory: "640Mi"
      limits:
        cpu: "2"
        memory: "2Gi"

Links
~~~~~~~~~~~~

- `Helm Chart Source <https://github.com/smarter-sh/smarter/tree/main/helm/charts/smarter>`_
- `Published Chart on Artifact Hub <https://artifacthub.io/packages/helm/project-smarter/smarter>`_
- `DockerHub Repository <https://hub.docker.com/r/mcdaniel0073/smarter>`_

Configuration
~~~~~~~~~~~~~~~~~~

The chart can be configured using the following values:

.. literalinclude:: ../../../../helm/charts/smarter/values.yaml
   :language: yaml
