"""Validate chart and ApplicationSet templates offline with Helm."""

import re
import subprocess
import tempfile
from pathlib import Path

import yaml


CHART = Path("helm/charts/environments")
TEST_DIGEST = "sha256:" + "0" * 64
DIGEST_PATTERN = re.compile(r"sha256:[a-f0-9]{64}")


def load_yaml(path):
    return yaml.safe_load(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def helm(*args, check=True):
    result = subprocess.run(
        ["helm", *map(str, args)], capture_output=True, text=True
    )
    if check and result.returncode:
        raise RuntimeError(f"Helm failed: {result.stderr} | {result.stdout}")
    return result


def render_appset_template(template, patch, parameters):
    """Evaluate the same Go template expressions with Helm's tpl function."""
    with tempfile.TemporaryDirectory() as directory:
        chart = Path(directory)
        (chart / "templates").mkdir()
        (chart / "Chart.yaml").write_text(
            "apiVersion: v2\nname: appset-check\nversion: 0.1.0\n"
        )
        (chart / "templates" / "check.yaml").write_text(
            """apiVersion: v1
kind: ConfigMap
metadata:
  name: appset-check
data:
  name: {{ tpl .Values.template.metadata.name .Values.parameters | quote }}
  path: {{ tpl .Values.template.spec.source.path .Values.parameters | quote }}
  revision: {{ tpl .Values.template.spec.source.targetRevision .Values.parameters | quote }}
  valueFile: {{ tpl (first .Values.template.spec.source.helm.valueFiles) .Values.parameters | quote }}
  namespace: {{ tpl .Values.template.spec.destination.namespace .Values.parameters | quote }}
  patch: |
{{ tpl .Values.patch .Values.parameters | indent 4 }}
"""
        )
        (chart / "values.yaml").write_text(
            yaml.safe_dump(
                {"template": template, "patch": patch, "parameters": parameters}
            )
        )
        return yaml.safe_load(helm("template", "appset-check", chart).stdout)["data"]


def validate_resources(environment, rendered, autoscaling, image):
    docs = [doc for doc in yaml.safe_load_all(rendered) if doc]

    def one(kind):
        matches = [doc for doc in docs if doc["kind"] == kind]
        require(len(matches) == 1, f"{environment}: expected one {kind}")
        return matches[0]

    deployment = one("Deployment")
    service = one("Service")
    pod = deployment["spec"]["template"]
    labels = pod["metadata"]["labels"]
    for selector in (
        deployment["spec"]["selector"]["matchLabels"],
        service["spec"]["selector"],
    ):
        require(selector and all(labels.get(k) == v for k, v in selector.items()),
                f"{environment}: selector does not match Pod labels")
    account = pod["spec"]["serviceAccountName"]
    require(one("ServiceAccount")["metadata"]["name"] == account,
            f"{environment}: ServiceAccount mismatch")
    containers = pod["spec"]["containers"]
    require(len(containers) == 1 and containers[0]["image"] == image,
            f"{environment}: image is not pinned to the expected digest")
    ports = [p["containerPort"] for p in containers[0]["ports"]]
    require(service["spec"]["ports"][0]["targetPort"] in ports,
            f"{environment}: Service target port mismatch")

    hpas = [doc for doc in docs if doc["kind"] == "HorizontalPodAutoscaler"]
    require(len(hpas) == int(autoscaling), f"{environment}: unexpected HPA count")
    if autoscaling:
        hpa = hpas[0]["spec"]
        target = hpa["scaleTargetRef"]
        require(target["kind"] == "Deployment" and
                target["name"] == deployment["metadata"]["name"],
                f"{environment}: HPA target mismatch")
        require(0 < hpa["minReplicas"] <= hpa["maxReplicas"],
                f"{environment}: invalid HPA bounds")
        require("replicas" not in deployment["spec"],
                f"{environment}: Deployment and HPA both set replicas")


def main():
    spec = load_yaml("argocd/applicationset.yaml")["spec"]
    generator = spec["generators"][0]
    elements = generator["list"]["elements"]
    expected = {"dev": ("app-dev", True), "staging": ("app-staging", False),
                "production": ("app-prod", False)}
    require(spec["goTemplate"] is True, "Go templates must be enabled")
    require(spec["syncPolicy"]["preserveResourcesOnDeletion"] is True,
            "Preserve resources when generated Applications are deleted")
    require(generator["selector"] == {"matchLabels": {"enabled": "true"}},
            "The generator must select only enabled environments")
    require(len(elements) == len(expected), "Unexpected environment count")
    source = spec["template"]["spec"]["source"]
    require(source["repoURL"] == "https://github.com/Lokesh0423/secure-gitops-platform"
            and len(source["helm"]["valueFiles"]) == 1, "Unexpected chart source")
    require("releaseName" not in source["helm"],
            "Use the Application name as the Helm release name")
    handover = load_yaml("argocd/production-handover.yaml")
    base = load_yaml(CHART / "values.yaml")
    seen = set()

    for element in elements:
        env = element["environment"]
        require(env in expected and env not in seen, f"Unexpected environment: {env}")
        seen.add(env)
        namespace, auto_sync = expected[env]
        require(element["namespace"] == namespace and element["autoSync"] is auto_sync,
                f"{env}: incorrect namespace or sync policy")
        require(element["enabled"] in ("true", "false"), f"{env}: invalid enabled flag")
        values_file = CHART / f"values-{env}.yaml"
        values = load_yaml(values_file)
        digest = values.get("image", {}).get("digest", base["image"].get("digest", ""))
        if digest:
            require(DIGEST_PATTERN.fullmatch(digest) and digest != TEST_DIGEST,
                    f"{env}: invalid or test-only configured digest")
        if element["enabled"] == "true":
            require(bool(digest), f"{env}: enabled environment needs an approved digest")
        if env == "production" and element["enabled"] == "true":
            require(bool(values.get("image", {}).get("digest")),
                    "Production needs its own approved digest")
            reference = handover.get("changeReference")
            require(handover.get("approved") is True and isinstance(reference, str)
                    and bool(reference.strip()),
                    "Production requires a recorded ownership handover approval")

        generated = render_appset_template(spec["template"], spec["templatePatch"], element)
        require(generated["name"] == f"secure-gitops-{env}" and
                generated["namespace"] == namespace and
                generated["path"] == str(CHART) and
                generated["revision"] == "main" and
                generated["valueFile"] == f"values-{env}.yaml",
                f"{env}: generated Application source or destination mismatch")
        patch_spec = yaml.safe_load(generated["patch"])["spec"]
        require(set(patch_spec) == {"syncPolicy"}, f"{env}: unexpected template patch")
        policy = patch_spec["syncPolicy"]
        require("FailOnSharedResource=true" in policy["syncOptions"],
                f"{env}: shared-resource guard missing")
        require(("automated" in policy) is auto_sync,
                f"{env}: rendered automated sync mismatch")
        if auto_sync:
            require(policy["automated"].get("selfHeal") is True,
                    f"{env}: self-healing missing")

        # An explicitly synthetic digest allows offline rendering of disabled environments.
        render_digest = digest or TEST_DIGEST
        flags = ["-f", values_file, "--set-string", f"image.digest={render_digest}"]
        helm("lint", CHART, *flags)
        rendered = helm("template", generated["name"], CHART,
                        "--namespace", namespace, *flags).stdout
        autoscaling = values.get("autoscaling", {}).get(
            "enabled", base["autoscaling"]["enabled"]
        )
        repository = values.get("image", {}).get("repository", base["image"]["repository"])
        validate_resources(env, rendered, autoscaling, f"{repository}@{render_digest}")
        print(f"{env}: templates and resources verified; enabled={element['enabled']}")

    rejected = helm("template", "invalid-digest-check", CHART,
                    "--set-string", "image.digest=invalid", check=False)
    require(rejected.returncode != 0 and "image.digest" in rejected.stderr,
            "Invalid image digest must fail rendering")


if __name__ == "__main__":
    main()
