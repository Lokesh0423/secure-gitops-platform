# Review the environment ApplicationSet

The list generator maps dev, staging, and production to separate namespaces on the same cluster. Each Application uses the common Helm chart and its own values override. Dev syncs automatically with self-healing. Staging and production require an operator to initiate sync.

The staging and production Applications track the same image tag from the base chart. Manual sync controls when a revision is deployed. If you need strict promotion of a specific image, pin the approved image tag or digest per environment and restrict sync permissions through Argo CD RBAC.

## Before rollout

- Check that the Argo CD ApplicationSet controller supports Go templates and `templatePatch`.
- Render the chart with each override using `helm template secure-gitops-app helm/charts/app -f helm/charts/app/values-<environment>.yaml`. Confirm that the Deployment selector matches the Pod labels and that the Deployment references the rendered ServiceAccount. The production override enables autoscaling; verify that an HPA targets this Deployment before rollout.
- Review the existing `secure-gitops-app` Application before creating the ApplicationSet. It already targets `app-prod` and uses automated pruning. Plan the ownership handover and preserve workloads. Two Applications should never manage the same production workloads.
- Validate the generated Applications in a test Argo CD instance. Confirm dev auto-syncs and staging and production wait for manual sync.
