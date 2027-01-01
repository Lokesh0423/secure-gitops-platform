# secure-gitops-platform
Production-grade GitOps platform combining Platform Engineering, DevSecOps, and GitOps best practices . 

**Stack**: Kubernetes (AKS), ArgoCD, Helm, Terraform, GitHub Actions, Trivy, OPA Gatekeeper, Prometheus, Grafana
## Architecture

Git Push (main)
│
▼
GitHub Actions CI Pipeline
├─ Lint & Test (Jest, ESLint)
├─ Gatekeeper policy tests (Gator; required before image build)
├─ Build & Security Scan (Trivy)
├─ SARIF report upload
└─ Push image to registry (conditional)
│
▼
ArgoCD Controller (watches Helm values)
│
├─ Pull image from registry
├─ Apply Helm chart
└─ Deploy to AKS (staging → production)
│
▼
OPA Gatekeeper (policy enforcement)
└─ Validate workload security constraints
Prometheus + Grafana (observability)
└─ Scrape application metrics at /metrics endpoint

## Repository Structure
secure-gitops-platform/
├── .github/workflows/
│   └── ci-cd.yaml              # Multi-job GitHub Actions pipeline
├── app/
│   ├── src/index.js            # Express Node.js app with health & metrics endpoints
│   ├── Dockerfile              # Multi-stage build, non-root user, npm --omit=dev
│   ├── tests/                  # Jest tests with 100% coverage
│   └── package.json
├── helm/charts/app/
│   ├── values.yaml             # Parameterized deployment config
│   ├── templates/              # K8s manifests (deployment, service, configmap)
│   └── Chart.yaml
├── argocd/
│   └── application.yaml        # ArgoCD Application resource for auto-sync
├── infrastructure/terraform/
│   ├── environments/dev/       # Dev environment Terraform
│   ├── modules/                # Reusable modules (AKS, networking, ACR)
│   └── README.md               # Infrastructure setup guide
├── monitoring/prometheus/
│   ├── prometheus.yaml         # Scrape config, retention policy
│   └── alerts.yaml             # AlertManager rules (optional)
├── security/
│   └── opa-policies/           # Gatekeeper templates and constraints
└── README.md

## Key Features

- **Shift-Left Security**: Trivy vulnerability scanning fails the pipeline on CRITICAL/HIGH OS-level CVEs
- **GitOps Automation**: ArgoCD syncs from Git to AKS automatically
- **Infrastructure as Code**: Terraform provisions AKS, networking, ACR end-to-end
- **Policy as Code**: OPA Gatekeeper enforces security and resource constraints
- **Observability**: Prometheus metrics, health checks, readiness probes, structured logging
- **Zero-Downtime Deployments**: Rolling updates with maxUnavailable: 0
- **Production-Ready**: Non-root containers, resource limits, RBAC, network policies

## Pipeline Features

- **CI**: Lint (ESLint), Test (Jest, 100% coverage), security scan (Trivy)
- **CD**: Conditional Docker push and Helm value updates only when scan passes
- **Artifact Upload**: Test coverage reports, Trivy SARIF for GitHub Security dashboard
- **Branch Strategy**: main branch triggers full production deployment

## Known Limitations

**Trivy node-pkg scanning:** Node.js dependency scanning currently hits an upstream trivy-action crash in this CI environment. The pipeline is scoped to OS-level (Alpine) vulnerability scanning as a pragmatic mitigation, while dependency-level checks run via `npm audit` in the test job 

## Setup

### Prerequisites
- Kubernetes cluster (AKS, EKS, or local Minikube)
- ArgoCD installed (argocd CLI + namespace)
- Terraform installed (v1.5.0+)
- kubectl configured to access your cluster

### Quick Start

1. Clone the repo:
   git clone https://github.com/Lokesh0423/secure-gitops-platform.git
   cd secure-gitops-platform

2. Deploy infrastructure (optional, for AKS):
   cd infrastructure/terraform/environments/dev
   terraform init && terraform plan && terraform apply

3. Install ArgoCD:
   kubectl create namespace argocd
   kubectl apply -n argocd -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml

4. Create ArgoCD Application (watches this repo):
   kubectl apply -f argocd/application.yaml

5. Deploy Prometheus (observability):
   kubectl apply -f monitoring/prometheus/prometheus.yaml

6. Push to main to trigger the full pipeline:
   git push origin main

## Local Development

### Run Tests Locally
cd app
npm install
npm test

### Build Docker Image
docker build -t secure-gitops-app:latest ./app
docker run -p 3000:3000 secure-gitops-app:latest

### Run Trivy Scan Locally
trivy image --severity CRITICAL,HIGH secure-gitops-app:latest

### Apply Helm Chart Locally (Minikube)
helm install app helm/charts/app --namespace default
kubectl port-forward svc/app 3000:3000

## Application Endpoints

- GET / — Service info (name, version, status, timestamp)
- GET /health — Liveness probe (returns status: healthy)
- GET /ready — Readiness probe (returns status: ready)
- GET /metrics — Prometheus metrics (scrape target for monitoring)

## Security Practices

✓ Non-root container user (UID 1001)
✓ Multi-stage Docker build (minimal final image size)
✓ No devDependencies in production (npm ci --omit=dev)
✓ Resource limits enforced via Helm values
✓ OPA Gatekeeper policies for pod security
✓ Trivy scanning in CI (shift-left security)
✓ SARIF reports for GitHub Security dashboard

## Related Repositories

- terraform-azure-infra: AKS, networking, ACR modules
- azure-cicd-pipeline: Azure DevOps multi-stage pipeline


## Gatekeeper policy-as-code

The first three deny constraints under `security/opa-policies/constraints/` validate Pods and the Pod templates of Deployments, StatefulSets, DaemonSets, ReplicaSets, ReplicationControllers, Jobs and CronJobs.

| Constraint | Rejection criteria |
|---|---|
| `deny-privileged-containers` | `securityContext.privileged: true`, including init and ephemeral containers |
| `deny-latest-image-tags` | Explicit `:latest` (even with a digest) or an omitted tag without a digest; an explicit non-latest tag or digest-only reference passes |
| `require-resource-limits` | Missing/empty CPU or memory limit on regular or init containers; ephemeral containers are intentionally excluded because Kubernetes does not permit their resource requirements |

All four constraints exempt the control-plane and platform namespaces `kube-system`, `kube-public`, `kube-node-lease`, `gatekeeper-system`, `argocd` and `monitoring`. Review these exceptions before using the rules on another cluster. These are presence/tag checks, not a complete Pod security baseline; explicit version tags can still be mutable.

The `require-pod-labels` constraint requires non-empty `app.kubernetes.io/name` and `app.kubernetes.io/instance` values on Pods. It checks Pod admission, including Pods created by a controller. Put the labels in the workload’s Pod template. An unlabeled Deployment can be admitted, then fail to create its Pods.

### Run offline policy tests

Install [Gator v3.16.3](https://github.com/open-policy-agent/gatekeeper/releases/tag/v3.16.3) for your platform, then from the repository root:

```sh
gator verify security/policy-tests/suite.yaml
```

The test suite uses real ConstraintTemplates and Constraints, with 34 positive and negative cases, including registry ports, digest pinning, init/ephemeral containers, workload templates and namespace exceptions. GitHub Actions runs it on pull requests and pushes to main; the image build and scan job depends on successful policy tests. Offline tests do not prove admission behavior in a running Kubernetes cluster.

### Apply to a disposable Kubernetes cluster

Install Gatekeeper v3.16.3 (or a compatible release) first, wait for its controller and admission webhook to be ready, then register the four templates before their constraints:

```sh
kubectl apply -f security/opa-policies/deny-privileged-containers.yaml
kubectl apply -f security/opa-policies/deny-latest-image-tags.yaml
kubectl apply -f security/opa-policies/require-resource-limits.yaml
kubectl apply -f security/opa-policies/require-pod-labels.yaml
kubectl wait --for=condition=Established --timeout=120s crd/k8sdenyprivilegedcontainers.constraints.gatekeeper.sh crd/k8sdenylatestimagetags.constraints.gatekeeper.sh crd/k8srequiredresourcelimits.constraints.gatekeeper.sh crd/k8srequiredpodlabels.constraints.gatekeeper.sh
kubectl apply -f security/opa-policies/constraints/
kubectl create namespace app-prod --dry-run=client -o yaml | kubectl apply -f -
kubectl apply --dry-run=server -f security/policy-tests/fixtures/labeled-pod.json
# Expected to be denied by the required-label policy:
kubectl apply --dry-run=server -f security/policy-tests/fixtures/compliant.json
# Negative fixtures for the other policies can also trigger label denials:
kubectl apply --dry-run=server -f security/policy-tests/fixtures/privileged.json
kubectl apply --dry-run=server -f security/policy-tests/fixtures/latest.json
kubectl apply --dry-run=server -f security/policy-tests/fixtures/no-limits.json
```

The separate legacy `restrict-root-containers.yaml` is unchanged and outside this new suite. Install the four tested policies using the explicit commands above, not a recursive apply of the entire legacy directory. The Argo CD application currently tracks the application Helm chart only; policy installation is a separate cluster bootstrap step, not an automatic production deployment.
