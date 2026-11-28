# The Smarter Project Helm Chart

A Helm chart for deploying [Smarter](https://smarter.sh), a platform for building governed, production AI
applications without code, and for teaching AI. It installs the web console, the REST API, the Celery
workers and the platform's own MariaDB, Redis and log store into one Kubernetes namespace.

- **Website:** [https://smarter.sh](https://smarter.sh)
- **Docs:** [https://docs.smarter.sh/](https://docs.smarter.sh/)
- **Chart:** [https://artifacthub.io/packages/helm/project-smarter/smarter](https://artifacthub.io/packages/helm/project-smarter/smarter)
- **Image:** [https://hub.docker.com/r/mcdaniel0073/smarter](https://hub.docker.com/r/mcdaniel0073/smarter)

## Quickstart

On a cluster that [smarter-infrastructure](https://github.com/smarter-sh/smarter-infrastructure)
built, install into the environment's namespace, e.g. `smarter-platform-prod`:

```bash
helm upgrade --install smarter oci://ghcr.io/smarter-sh/charts/smarter \
  --version <chart-version> \
  --timeout 900s \
  --namespace smarter-platform-prod \
  --values my-values.yaml
```

Replace `<chart-version>` with a version from
[Artifact Hub](https://artifacthub.io/packages/helm/project-smarter/smarter). The same command upgrades.

## What it deploys

One kind of pod per job, each with only the credentials, permissions and network access that its job needs
([ADR-038](https://docs.smarter.sh/adr/038-tool-isolation-and-egress.html)):

| Pod | What it does | Values |
| --- | --- | --- |
| `smarter-api` | the web console and the APIs (uvicorn), behind a HorizontalPodAutoscaler and a PodDisruptionBudget | `api`, `hpa` |
| `smarter-worker` | the operational Celery queue: LLM calls, indexing, data exports, email | `worker` |
| `smarter-worker-infrastructure` | the infrastructure queue: every change to the cluster, DNS, certificates and node groups | `workerInfrastructure` |
| `smarter-beat` | Celery Beat, the schedule. Run exactly one | `beat` |
| `smarter-worker-tools`, `smarter-worker-extensions` | the tool calls and the Extensions' calls, with no database and no credential of the platform's. Off by default | `workerTools` |
| `smarter-egress-proxy` | Smokescreen, the egress proxy, which logs, and later limits, the hosts that the other pods contact. Off by default | `egressProxy` |
| the init Job | `manage.py initialize_platform`, after each install and upgrade | `databaseInit` |
| the migrate Job | the database's migrations, before each upgrade | |
| `smarter-mysql-backup` | the nightly database backup to S3 | `databaseScheduledBackup` |
| `smarter-bastion` | an administrator's shell, with the MariaDB client and kubectl | |

With `keda.enabled`, every Celery worker scales on the length of its own queue as well as on CPU, with a KEDA
ScaledObject, once smarter-infrastructure has installed KEDA (`keda` in values.yaml).

And the subcharts: MariaDB (`mariadb`, or `mysql`, or an external database), Redis (`redis`), Loki and Grafana
Alloy (`loki`, `alloy`: 72 hours of the pods' logs, with credentials redacted), and optionally Prometheus,
Grafana and the Slack bot (`prometheus`, `grafana`, `slackBot`).

## Credentials

- **The cluster's Kubernetes Secrets.** The chart reads the database, administrator, email, Django and
  Redis credentials from the Secrets that smarter-infrastructure creates in the namespace
  (`infrastructureSecrets` in values.yaml), so they are never copied into a values file. On another
  cluster, set the database's `env.SMARTER_SUBSYSTEM_SQL_*` values and `env.DJANGO_SECRET_KEY` instead.
- **A Secret per kind of pod.** The chart stores `env` in
  [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/), one per kind of pod,
  `<global.appName>-env-<pod>`, and each pod reads its own with `envFrom`, so passwords and API keys
  aren't written into the pod specs. Each holds only the credentials that its kind of pod uses, as
  `files/credentials.json` says, and the bastion, the backup and migrate Jobs and Celery Beat get only the
  settings they read (`smarter.podKeys` in `templates/_helpers.tpl`). The tool and Extension workers have
  Secrets of their own, with no credential but their own Redis user's, from the Secret `smarter-redis-users`.
  A changed value rolls the Deployments whose Secret holds it.
- **Bootstrap secrets.** The LLM providers' and services' API keys go in `bootstrapSecrets`, by the name of
  the Smarter Secret they become, e.g. `openai_api_key`. The chart puts them in the Secret
  `smarter-bootstrap-secrets`, which only the init Job mounts, as files; it turns each into a Smarter Secret,
  encrypted in the database, which every service reads. No pod's environment holds them.
- **Identities.** Each kind of pod runs as its own ServiceAccount, `<global.appName>-<pod>`, with its own
  Kubernetes Role (`templates/rbac.yaml`) and, on EKS, its own IAM role (`serviceAccount.awsRoleArns`, or
  `serviceAccount.awsRoleArn` as the naming base). Only the infrastructure worker may change the cluster
  or read its Secrets. The tool workers, Beat and the migrate Job mount no token.
- **Docker Hub.** `env.DOCKERHUB_USERNAME` and `env.DOCKERHUB_PAT` reach the image-pull Secret only, never a
  pod.

Keep your values file out of source control, or supply its secrets with `--set` from your CI's secret store.

## Configuration

See [values.yaml](https://github.com/smarter-sh/smarter/blob/main/helm/charts/smarter/values.yaml) for
every option, each described where it is set. Your values file sets the domain, the environment, the
cluster, the IAM roles, `bootstrapSecrets`, and the components to turn on. `env` holds the platform's
settings, the `SMARTER_*` environment variables that the
[configuration guide](https://docs.smarter.sh/smarter-platform/configuration.html) describes; a value left
at its `SET-ME` placeholder is left out of the pods' environment, so Smarter's own default applies.
`DJANGO_*` keys in `env` override Django's settings
([overrides](https://docs.smarter.sh/smarter-platform/overrides.html)). The chart derives the settings
module, the Celery broker, the namespace and the S3 bucket.

Turn the tool workers on after smarter-infrastructure's network policies for `smarter-tools` and its
Secret `smarter-redis-users` exist, and the egress proxy after its network policies for `smarter-egress`:
without them, those pods can't reach what they need.

## Prerequisites

- Kubernetes 1.30 or later (`kubeVersion` in Chart.yaml)
- Helm 3.8 or later, for OCI registries

## Uninstalling

```bash
helm uninstall smarter --namespace your-namespace
```

The database's and Loki's volumes are PersistentVolumeClaims, which outlive the release: delete them
yourself if you mean to.

## Tests

The chart's own tests render it with `helm template` and check what it produces: each pod's Secret and
credentials, RBAC, the tool workers, the egress proxy, the bootstrap secrets and the deploy action's values.
From the repository's root:

```bash
python -m unittest discover -s helm/charts/smarter/tests
```
