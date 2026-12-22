# Environment ApplicationSet

The environment chart lives in `helm/charts/environments`. The existing
`secure-gitops-app` Application continues to use `helm/charts/app`. Changes
to this chart do not change the legacy production Application's desired chart.

The legacy chart already references missing Helm helpers on the current
main branch. Its repair and live reconciliation status need a separate
production review.

The list generator selects only entries with `enabled: "true"`. All environments
start disabled until a verified image digest is configured. Dev uses automated
sync with self-healing. Staging and production require an operator to sync.
Generated Applications use their own names as Helm release names. Shared
resource syncs are blocked, and deleting the ApplicationSet preserves child
resources.

## Verify and promote an image

1. On a configured `main` run, find the candidate digest in the CI job summary.
   The job scans the pushed image by digest. A pull request run only builds and
   scans locally and cannot publish a candidate.
2. Review the successful dependency audit and image scan. The Trivy gate covers
   OS packages. The npm audit gate covers the locked application dependencies.
3. Set the approved `image.digest` in the environment chart's `values.yaml`
   or the relevant environment override in a reviewed change. Set each desired
   environment's `enabled` flag to `"true"` in the ApplicationSet. Production
   requires its own digest in `values-production.yaml` and an approved handover
   reference in `production-handover.yaml`.
4. Merge the reviewed promotion change after CI passes. Applying the
   ApplicationSet remains a separate operational action.

The validation job uses a synthetic digest for disabled environments without
a configured digest. It renders the chart and evaluates the Go template
expressions with Helm's `tpl`. It checks selectors, ServiceAccounts, HPA
targets and the intended sync policies. It does not run an Argo CD controller.

## Production ownership handover

The existing `secure-gitops-app` targets `app-prod` with automated sync and
pruning. Before enabling production, inventory the live Application, its
tracked resources and their selectors, and agree on a rollback and ownership
transfer with the platform owner. Suspend the legacy Application's automated
reconciliation through an approved operational change. Check the rendered
resource names and immutable selectors against the live workloads and resolve
any differences before transfer. Preserve workloads and review finalizers
before retiring any Application. Verify that only one Application owns each
resource before resuming sync. Record the approved change reference in
`production-handover.yaml` after the handover is approved.

The shared-resource guard can block a sync while another Application owns a
resource. It cannot detect differently named duplicate workloads. Review
Argo CD RBAC for manual production sync and verify HPA metrics availability
in the target cluster. No cluster changes are performed by the CI checks.
