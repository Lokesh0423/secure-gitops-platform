"""Check rendered environment resources without connecting to a cluster."""

from pathlib import Path
import sys

import yaml


def load_yaml(path):
    return yaml.safe_load(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def main():
    rendered_dir = Path(sys.argv[1])
    spec = load_yaml("argocd/applicationset.yaml")["spec"]
    elements = spec["generators"][0]["list"]["elements"]
    expected = {
        "dev": ("app-dev", True),
        "staging": ("app-staging", False),
        "production": ("app-prod", False),
    }
    require(len(elements) == len(expected), "Unexpected number of environments")
    require(spec["goTemplate"] is True, "Go templates must be enabled")
    patch = spec["templatePatch"]
    require("{{- if .autoSync }}" in patch and "automated:" in patch,
            "Expected conditional automated sync in templatePatch")

    seen = set()
    for element in elements:
        environment = element["environment"]
        require(environment in expected and environment not in seen,
                f"Unexpected or duplicate environment: {environment}")
        seen.add(environment)
        namespace, auto_sync = expected[environment]
        require(element["namespace"] == namespace and element["autoSync"] is auto_sync,
                f"{environment}: incorrect namespace or sync policy")
        values = load_yaml(f"helm/charts/app/values-{environment}.yaml")
        base = load_yaml("helm/charts/app/values.yaml")
        autoscaling = values.get("autoscaling", {}).get(
            "enabled", base["autoscaling"]["enabled"]
        )
        docs = [doc for doc in yaml.safe_load_all(
            (rendered_dir / f"{environment}.yaml").read_text()
        ) if doc]

        def one(kind):
            matches = [doc for doc in docs if doc["kind"] == kind]
            require(len(matches) == 1, f"{environment}: expected one {kind}")
            return matches[0]

        deployment = one("Deployment")
        service = one("Service")
        pod = deployment["spec"]["template"]
        labels = pod["metadata"]["labels"]
        selector = deployment["spec"]["selector"]["matchLabels"]
        require(all(labels.get(key) == value for key, value in selector.items()),
                f"{environment}: Deployment selector does not match Pod labels")
        require(all(labels.get(key) == value for key, value in service["spec"]["selector"].items()),
                f"{environment}: Service selector does not match Pod labels")
        account = pod["spec"]["serviceAccountName"]
        require(any(doc["kind"] == "ServiceAccount" and doc["metadata"]["name"] == account
                    for doc in docs), f"{environment}: ServiceAccount missing")

        hpas = [doc for doc in docs if doc["kind"] == "HorizontalPodAutoscaler"]
        require(len(hpas) == int(autoscaling), f"{environment}: unexpected HPA count")
        if autoscaling:
            target = hpas[0]["spec"]["scaleTargetRef"]
            require(target["kind"] == "Deployment" and
                    target["name"] == deployment["metadata"]["name"],
                    f"{environment}: HPA target does not match Deployment")
            require(hpas[0]["spec"]["minReplicas"] <= hpas[0]["spec"]["maxReplicas"],
                    f"{environment}: invalid HPA bounds")
            require("replicas" not in deployment["spec"],
                    f"{environment}: HPA and Deployment both set replicas")
        print(f"{environment}: selectors, ServiceAccount and HPA verified")


if __name__ == "__main__":
    main()
