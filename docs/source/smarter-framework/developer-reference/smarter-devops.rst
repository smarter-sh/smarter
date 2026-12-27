Smarter Devops Guide
=======================

These pages describe the Smarter Project's own pipeline: how a contributor builds and tests Smarter, and how a merge into
``main`` becomes a release.

- :doc:`Build <devops/build>`: one Dockerfile builds every image, on your computer and in the pipeline, for AMD64 and
  ARM64.
- :doc:`Unit testing <devops/test>`: how to run the tests, and the coverage that the project expects.
- :doc:`CI/CD <devops/ci-cd>`: the GitHub Actions workflows that test each pull request and publish each release, as one
  Docker image and one Helm chart.

The pipeline deploys nothing. Installing, updating and operating a platform of your own is covered in the
:doc:`Platform Administration Guide </smarter-platform>`.

.. toctree::
   :maxdepth: 1

   devops/build
   devops/test
   devops/ci-cd
