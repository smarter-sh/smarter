#------------------------------------------------------------------------------
# This Dockerfile is used to build the following:
# - Smarter application.
# - Smarter Celery worker.
# - Smarter Celery beat.
#
# This image is used for all environments (local, alpha, beta, next and production).
# - It is published to DockerHub as mcdaniel0073/smarter:latest
#   https://hub.docker.com/repository/docker/mcdaniel0073/smarter/general
# - It is also the basis of the Helm chart used to deploy Smarter to production Kubernetes clusters.
#   https://artifacthub.io/packages/helm/project-smarter/smarter
#------------------------------------------------------------------------------

################################## base #######################################
# Use the official Python image as a parent image
# see https://hub.docker.com/_/python
#
# The image is pulled from the Amazon ECR Public Gallery, which mirrors
# Docker Hub's official images, so that builds don't depend on Docker Hub's
# rate limits or the availability of its token service (auth.docker.io).
# see https://gallery.ecr.aws/docker/library/python
#
# 3.14-slim-trixie is an official Docker image tag for Python 3.14 based on
# Debian "Trixie" (the codename for Debian 13).
# The "slim" variant is a minimal image that excludes unnecessary files and packages,
# making it smaller and faster to download and build.
# It is commonly used for production deployments where a lightweight Python environment is preferred.
# This is important because the Smarter container image build exceeds 2.4 GB,
# even when using the slim image as a base.
#
# PYTHON_BASE_IMAGE lets a build pull the same image from somewhere else.
# Anonymous ECR Public pulls have a monthly data quota per source IP, which
# other users of GitHub's shared runner IPs exhaust ("toomanyrequests: Data
# limit exceeded"). The Test workflow has no AWS credentials to authenticate
# its pulls, so it sets this to Docker Hub's python image, where it is logged in.
ARG PYTHON_BASE_IMAGE=public.ecr.aws/docker/library/python:3.14-slim-trixie
FROM ${PYTHON_BASE_IMAGE} AS linux_base

LABEL maintainer="Lawrence McDaniel <lpm0073@gmail.com>" \
  description="Docker image for the Smarter Api and web console" \
  license="GNU AGPL v3" \
  vcs-url="https://github.com/smarter-sh/smarter" \
  org.opencontainers.image.title="Smarter API" \
  org.opencontainers.image.version="9999.9999.9999.dev9999" \
  org.opencontainers.image.authors="Lawrence McDaniel <lpm0073@gmail.com>" \
  org.opencontainers.image.url="https://smarter.sh/" \
  org.opencontainers.image.source="https://github.com/smarter-sh/smarter" \
  org.opencontainers.image.documentation="https://docs.smarter.sh/"


# Environment: local, alpha, beta, next, or production
ARG TARGETPLATFORM
ARG TARGETARCH
ARG SCHEMA=APP

# from .env file. This is used to control which environment we're building the image for, and therefore
# which dependencies we install and which settings are used.
ARG ENVIRONMENT=local
ENV SMARTER_ENVIRONMENT=$ENVIRONMENT


############################## install system packages #################################
# build-essential           needed to compile Python packages with native extensions
# libssl-dev                needed by Python packages that link against OpenSSL
# libffi-dev                needed by Python packages that link against libffi
# python3-dev               provides Python headers for building native extensions
# pkg-config                helps build scripts locate system libraries
# ------
# ca-certificates           enables SSL/TLS certificate validation in HTTP clients
# python-dev-is-python3     ensures the 'python' command resolves to python3
# wget                      used to download build artifacts in later stages
# git                       used by manage.py commands and dependency installs
# curl                      used below in this Dockerfile to download kubectl and AWS CLI
# jq                        command-line JSON processor, for diagnostics and admin tasks
# unzip                     used below in this Dockerfile to install AWS CLI
# procps                    provides the 'ps' command for container health checks
# redis-tools               provides Redis CLI utilities for diagnostics and admin tasks
# libncurses6               runtime library required by terminal-oriented utilities
# groff                     enables formatted 'aws help' output
# less                      pager used by AWS CLI help and other terminal tools
FROM linux_base AS system_packages

# Install system packages
# The Python slim trixie image is based on Debian and is a limited installation. Most of these packages
# would ordinarily be included in a full Debian installation, but are missing from the slim image and
# we therefore need to "add these back in" as part of our Dockerfile.
RUN DEBIAN_FRONTEND=noninteractive apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get upgrade -y && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential \
    libssl-dev \
    libffi-dev \
    python3-dev \
    pkg-config \
    ca-certificates \
    python-dev-is-python3 \
    wget \
    git \
    curl \
    jq \
    unzip \
    procps \
    redis-tools \
    libncurses6 \
    groff \
    gettext \
    less && \
    update-ca-certificates && \
    rm -rf /var/lib/apt/lists/*

FROM system_packages AS kubectl

# Install kubectl, required for smarter/common/helpers/k8s_helpers.py used for LLMClient/Agent
# deployments in which dedicated Kubernetes ingress and TLS certificates are created. There
# are Kubernetes builds for both amd64 and arm64 architectures (we build both for DockerHub
# multi-arch support).
RUN if [ "$TARGETARCH" = "arm64" ]; then \
      KUBECTL_ARCH="arm64"; \
    else \
      KUBECTL_ARCH="amd64"; \
    fi && \
    curl -LO "https://storage.googleapis.com/kubernetes-release/release/$(curl -s https://storage.googleapis.com/kubernetes-release/release/stable.txt)/bin/linux/${KUBECTL_ARCH}/kubectl" && \
    chmod +x ./kubectl && \
    mv ./kubectl /usr/local/bin/kubectl

FROM kubectl AS mariadb_connector

# Install MariaDB.
# installs libmariadb-dev libmariadb-dev-compat mariadb-client, Connector/C and mariadb_config.
# See
# - https://mariadb.com/docs/connectors/mariadb-connector-c/install-mariadb-connector-c
# - https://mariadb.com/downloads/

ARG MARIADB_VERSION=12.3
ENV MARIADB_CONFIG=/usr/bin/mariadb_config
ENV MARIADB_CONFIG_ALTERNATIVE=/usr/local/bin/mariadb_config
RUN curl -LsS -o mariadb_repo_setup https://downloads.mariadb.com/MariaDB/mariadb_repo_setup && \
    chmod +x mariadb_repo_setup && \
    ./mariadb_repo_setup --mariadb-server-version="${MARIADB_VERSION}" --skip-maxscale && \
    apt-get update && \
    apt-get install -y --no-install-recommends libmariadb-dev libmariadb-dev-compat mariadb-client && \
    test -x "$MARIADB_CONFIG" || (echo "mariadb_config not found at $MARIADB_CONFIG" && exit 1) && \
    ln -sf "$MARIADB_CONFIG" "$MARIADB_CONFIG_ALTERNATIVE" && \
    rm -f mariadb_repo_setup && \
    rm -rf /var/lib/apt/lists/*


FROM mariadb_connector AS aws_cli

# install aws cli, required for smarter/common/helpers/aws/
# We rely extensively on AWS support, for Route53, S3, Simple Email Service,
# Elastic Kubernetes Service, etc. There are AWS CLI builds for both
# amd64 and arm64 architectures (we build both for DockerHub multi-arch support).
RUN if [ "$TARGETARCH" = "arm64" ]; then \
      curl "https://awscli.amazonaws.com/awscli-exe-linux-aarch64.zip" -o "awscliv2.zip"; \
    else \
      curl "https://d1vvhvl2y92vvt.cloudfront.net/awscli-exe-linux-x86_64.zip" -o "awscliv2.zip"; \
    fi && \
    unzip awscliv2.zip && \
    ./aws/install && \
    rm -rf awscliv2.zip aws


############################## create app user #################################
FROM aws_cli AS user_setup


# Create a non-root user to run the application
RUN adduser --disabled-password --gecos '' smarter_user

# create a data directory for the smarter_user that
# the application can use to store data.
# - add a .kube directory and an empty config file
# - add a celery directory for celerybeat to use to store its schedule.
RUN mkdir -p /home/smarter_user/data/.kube && touch /home/smarter_user/data/.kube/config && \
  mkdir -p /home/smarter_user/data/celery && \
  mkdir -p /home/smarter_user/data/media        # fallback Django storage when not using S3 or other external storage.

# Set the KUBECONFIG environment variable
ENV KUBECONFIG=/home/smarter_user/data/.kube/config

# ensure that the smarter_user owns everything in the /smarter directory.
RUN chown -R smarter_user:smarter_user /home/smarter_user/

# so that the Docker file system matches up with the local file system.
WORKDIR /smarter

# Switch to non-root user
USER smarter_user

############################## python setup #################################
FROM user_setup AS venv
# Create and activate a virtual environment in the user's home directory
RUN python -m venv /home/smarter_user/venv
ENV PATH="/home/smarter_user/venv/bin:$PATH"

# Add all Python package dependencies.
# We do this before adding the application code so that we can take advantage
# of Docker's caching mechanism. If the requirements files do not change,
# Docker will use the cached layer and not reinstall the packages.
#
# mcdaniel jan-2026: adding local requirements.txt back in because of the
# https://github.com/smarter-sh/smarter-deploy repo that is used to deploy
# smarter locally for non-developers.
#
# The lockfiles pin each package's version and the sha256 of each of its files
# (make python-hashes). --require-hashes fails the build on a file
# whose hash isn't in the lockfile, e.g. one replaced on PyPI or on the way
# from it, and on a lockfile written without hashes. See
# docs/source/smarter-platform/system-administration/security/supply-chain.rst.
COPY ./smarter/requirements requirements
RUN pip install --upgrade pip
RUN pip install setuptools wheel pip-tools && \
  pip install --no-cache-dir --require-hashes -r requirements/docker.txt

# Install Python dependencies for the local environment for cases where
# we're going to run python unit tests in the Docker container.
RUN if [ "$ENVIRONMENT" = "local" ] ; then pip install --require-hashes -r requirements/local.txt ; fi

# The WordNet thesaurus, which smarter.apps.backoffice.llmtool.nlp uses to match plugin selector
# search terms by synonym. NLTK looks for it in ~/nltk_data, among other places.
RUN python -m nltk.downloader -q -d /home/smarter_user/nltk_data wordnet

############################## application ##################################
FROM venv AS application
# do this last so that we can take advantage of Docker's caching mechanism.
#
# The web console must be in smarter/smarter/static/react/ before the Docker
# build: the release that smarter-console-version.txt pins, which `make
# console` and CI install with scripts/fetch_console.py. That folder is
# ignored by git, and is copied into the image with the rest of ./smarter.
WORKDIR /home/smarter_user/
COPY --chown=smarter_user:smarter_user ./smarter ./smarter
# Smarter's own guidance for AI agents, and its documentation, which App Builder reads and defers to
# (ADR-052): smarter/apps/frontoffice/appbuilder/assistant/references.py.
COPY --chown=smarter_user:smarter_user ./CLAUDE.md ./reference/CLAUDE.md
COPY --chown=smarter_user:smarter_user ./skills ./reference/skills
COPY --chown=smarter_user:smarter_user ./docs/source ./reference/docs/source
RUN mkdir -p /home/smarter_user/smarter/staticfiles
# the output folder of manage.py generate_example_manifests. The built-in manifests are read from
# the apps' data/ folders, in ./smarter, so they are not copied here.
RUN mkdir -p /home/smarter_user/data/manifests/example_manifests

# Compile the web console's translations, smarter/locale/<language>/LC_MESSAGES/*.po, to the
# .mo files that Django reads. Only the .po files are committed, and .dockerignore leaves out
# any .mo files on the host. This must run before the permissions stage, which makes every
# directory read-only outside of the local environment, so compilemessages could not write the
# .mo files there. compilemessages loads the Django settings, which refuse to start outside of
# the local environment without SECRET_KEY or Redis's password, so it gets throwaway random ones
# that exist only for this RUN step, as collectstatic does below. It connects to neither.
WORKDIR /home/smarter_user/smarter
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
    SMARTER_SUBSYSTEM_REDIS_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(16))')" \
      python manage.py compilemessages --ignore=react --ignore=node_modules --ignore=static --ignore=staticfiles
WORKDIR /home/smarter_user/

################################# permissions #######################################
# This stage is for setting file permissions for the smarter_user. We want to approach
# a no-trust permissions model in which smarter_user has only the bare minimum
# permissions needed to run the application.
#
# Outside the local environment, root owns /home/smarter_user, and smarter_user reads
# it through its group. A file's owner can always chmod it back to writable, so if
# smarter_user owned the code, anything that runs as smarter_user could change the
# code, the virtualenv or the migrations. smarter_user owns only the directories that
# the application writes at runtime. Nobody else can read anything.
#
# code, venv, nltk_data:  root:smarter_user  files r--r----- (440), directories r-xr-x--- (550)
# venv/bin/*, manage.py:  root:smarter_user  r-xr-x--- (550), so that smarter_user can run them
# data:                   smarter_user       rwx------: the kubeconfig, celery beat's schedule,
#                                            media, and generated example manifests
# .cache:                 smarter_user       rwx------: python packages' caches, e.g. tldextract
# staticfiles:            smarter_user       until collect_assets fills it, then read-only too
#
# Python can't write __pycache__ into read-only directories, so the application's
# bytecode is compiled here, once, instead of in memory by every process at startup.
# The local environment keeps the files that smarter_user owns, for development.
FROM application AS permissions

USER root

RUN if [ "$ENVIRONMENT" != "local" ] ; then \
  python -m compileall -q /home/smarter_user/smarter/smarter && \
  chown -R root:smarter_user /home/smarter_user/ && \
  find /home/smarter_user/ -type f -exec chmod 440 {} + && \
  find /home/smarter_user/ -type d -exec chmod 550 {} + && \
  find /home/smarter_user/venv/bin/ -type f -exec chmod 550 {} + && \
  chmod 550 /home/smarter_user/smarter/manage.py && \
  chown -R smarter_user:smarter_user /home/smarter_user/data /home/smarter_user/.cache /home/smarter_user/smarter/staticfiles && \
  chmod -R u=rwX,go= /home/smarter_user/data /home/smarter_user/.cache /home/smarter_user/smarter/staticfiles ; fi

################################# data #################################
FROM permissions AS data
WORKDIR /home/smarter_user/

############################## collect_assets ##################################
# This is a Django application, so we need to collect static assets.
# We do this in a separate stage so that if the application code changes
# but the static assets do not change, we can take advantage of Docker's
# caching mechanism.
#
# Separately, we also need to verify that the React component assets, which are
# built outside of this Dockerfile, are in the smarter/static/react directory.
FROM data AS collect_assets

USER smarter_user

# from .env file. This is used to control whether we collect static files during the build process.
ARG DOCKER_COLLECT_STATIC_FILES=true

WORKDIR /home/smarter_user/smarter
ENV DOCKER_COLLECT_STATIC_FILES=${DOCKER_COLLECT_STATIC_FILES}

# collectstatic loads the full Django settings, which refuse to start outside of
# the local environment without SECRET_KEY or Redis's password. collectstatic signs
# nothing and doesn't use Redis, so it gets throwaway random ones that exist only for
# this RUN step and are never written to the image. The real ones are supplied at runtime.

RUN if [ "$DOCKER_COLLECT_STATIC_FILES" = "true" ]; then \
      if [ ! -d "smarter/static/react" ] || [ -z "$(ls -A smarter/static/react)" ]; then \
        echo "Error: smarter/static/react is missing or empty" >&2; ls -lha smarter/static; exit 1; \
      fi; \
      DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
      SMARTER_SUBSYSTEM_REDIS_PASSWORD="$(python -c 'import secrets; print(secrets.token_hex(16))')" \
        python manage.py collectstatic --noinput; \
    else \
      echo "Skipping collectstatic"; \
    fi

RUN echo "Inspecting /home/smarter_user/smarter/staticfiles" && \
    ls -lha /home/smarter_user/smarter/staticfiles/react/ || true && \
    if [ ! -d "/home/smarter_user/smarter/staticfiles" ] || [ -z "$(ls -A /home/smarter_user/smarter/staticfiles 2>/dev/null)" ]; then \
      echo "Error: /home/smarter_user/smarter/staticfiles is missing or empty" >&2; exit 1; \
    fi

# collectstatic is done, so the static files become read-only, like the code. See the
# permissions stage.
USER root
RUN if [ "$ENVIRONMENT" != "local" ] ; then \
  chown -R root:smarter_user /home/smarter_user/smarter/staticfiles && \
  find /home/smarter_user/smarter/staticfiles -type f -exec chmod 440 {} + && \
  find /home/smarter_user/smarter/staticfiles -type d -exec chmod 550 {} + ; fi

################################# final #######################################
# This is the final stage that will be used to run the application.
# Uvicorn is used as the application server.
# "smarter.asgi:application" is the ASGI application callable and corresponds
# to the "application" variable in smarter/asgi.py.
# The application will listen on all interfaces (0.0.0.0).
FROM collect_assets AS serve_application

WORKDIR /home/smarter_user/smarter
USER smarter_user
CMD ["uvicorn", "smarter.asgi:application", "--host", "0.0.0.0", "--port", "9357", "--workers", "2", "--lifespan", "off"]
EXPOSE 8000
