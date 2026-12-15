Build
=====

Smarter is a native Docker application. Every build, on your computer or in the pipeline, uses the same
`Dockerfile <https://github.com/smarter-sh/smarter/blob/main/Dockerfile>`__, which is known to work for
AMD64 and ARM64 architectures.

Local
-----

To build Smarter locally, run the following command in your terminal:

.. code-block:: console

  make build

See `Makefile <https://github.com/smarter-sh/smarter/blob/main/Makefile#L39>`__ for additional build targets and options.

The release build
-----------------

The pipeline's `Build workflow <https://github.com/smarter-sh/smarter/blob/main/.github/workflows/build.yml>`__
builds one image per release, for both AMD64 and ARM64, pushes it to
`Docker Hub <https://hub.docker.com/r/mcdaniel0073/smarter>`__, signs it with cosign and publishes its SBOM
(see :doc:`ci-cd`). Every installation runs that same image.

A first build takes about 30 minutes, because of the two architectures. Later builds are faster thanks to
the build cache, usually under 5 minutes. The image is about 850 MB, in layers of no more than 225 MB each,
so that it downloads efficiently.

.. raw:: html

   <img src="https://cdn.smarter.sh/images/github-actions-build.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter GitHub Actions Build"/>
