Amazon Web Services (AWS)
=========================================

Smarter runs on `Amazon Web Services <https://aws.amazon.com/>`_ in production. It uses these services:

- **EKS** runs the platform's containers on Kubernetes.
- **Route 53** holds the DNS records of the platform, of each deployed
  :doc:`LLMClient </smarter-resources/smarter-llmclient>` and of each
  :doc:`custom domain </smarter-resources/smarter-custom-domain>`.
- **Certificate Manager** issues TLS certificates.
- **S3** stores static files and private exports, and **CloudFront** delivers the static files.
- **Simple Email Service** sends the platform's email.

Terraform scripts create all of it. The code calls AWS in one place only, the AWS provider of the
:doc:`infrastructure services <infrastructure>`, which the pages below document.

Terraform
-----------------------------------------

See :doc:`../../smarter-platform/installation/production-deployment` for details on using Terraform scripts
to deploy and manage Smarter infrastructure on AWS.


AWS Provider
-----------------------------------------

The platform reaches AWS only through the :doc:`infrastructure services <infrastructure>`,
which the AWS provider implements with Route53, AWS Certificate Manager and EKS.

.. toctree::
   :maxdepth: 1

   aws/overview
   aws/base
   aws/route53
   aws/acm
   aws/eks
