Installation
============

There are two ways to install Smarter. Choose the one that best suits your needs. [#development]_

1. **Quick Start: Docker**

   The quickest way to get Smarter up and running, either on your own computer or on a
   cloud-hosted virtual server. A Docker Compose-based deployment runs all components of
   the platform in Docker containers on one machine. This method is ideal for evaluating the
   platform, and for personal use. Follow the :doc:`Quick Start Guide <installation/quick-start>`,
   or watch `Up and Running in Less Than 10 Minutes <https://youtu.be/El8L6zgGyRU>`__.

2. **Production: Kubernetes**

   Deploy Smarter to a production environment using Kubernetes, in your own cloud account or
   in your own data center. This method is ideal for organizations that run Smarter in a
   production setting, and who have the requisite technical skills to manage a large Kubernetes
   deployment like Smarter.
   Follow the :doc:`Production Deployment guide <installation/production-deployment>`.

.. admonition:: Caution: Hosting Smarter in production is complex and skills intensive
   :class: caution

   A production deployment involves sophisticated cloud infrastructure including a Kubernetes
   cluster, a database server, networking and Internet security. It also requires configuring
   data backups and performing regular software upgrades to the Smarter application as well as
   to the cloud infrastructure itself. If you would rather not do this yourself, a
   `Certified Smarter Cloud Hosting Provider <https://smarter.sh/partners>`__
   can install, host and support a Kubernetes deployment of Smarter for you. See
   `Smarter Hosting Options <https://blog.smarter.sh/2026/12/12/smarter-hosting-options/>`__.

.. toctree::
   :hidden:

   prerequisites
   installation/quick-start
   installation/production-deployment
   installation/developer-installation

.. rubric:: Footnotes

.. [#development] Developers who plan to contribute code to The Smarter Project build and run it from source
   code instead. See the :doc:`Developer Installation Guide <installation/developer-installation>`.
