"""Exercise the promotion guards using isolated, synthetic fixtures."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]


class PromotionGuardsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for path in ("argocd", "helm/charts/environments", "scripts"):
            shutil.copytree(ROOT / path, self.root / path)

    def validate(self):
        return subprocess.run(
            ["python3", "scripts/validate_applicationset.py"],
            cwd=self.root, env=os.environ.copy(), text=True, capture_output=True,
        )

    def test_production_requires_digest_and_handover(self):
        values_path = self.root / "helm/charts/environments/values-production.yaml"
        values = yaml.safe_load(values_path.read_text())
        values["image"]["digest"] = ""
        values_path.write_text(yaml.safe_dump(values))
        (self.root / "argocd/production-handover.yaml").write_text(
            "approved: false\nchangeReference: ""\n"
        )
        appset = self.root / "argocd/applicationset.yaml"
        manifest = yaml.safe_load(appset.read_text())
        manifest["spec"]["generators"][0]["list"]["elements"][2]["enabled"] = "true"
        appset.write_text(yaml.safe_dump(manifest))
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("enabled environment needs an approved digest", result.stderr)

        values["image"]["digest"] = "sha256:" + "1" * 64
        values_path.write_text(yaml.safe_dump(values))
        result = self.validate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ownership handover approval", result.stderr)

        (self.root / "argocd/production-handover.yaml").write_text(
            "approved: true\nchangeReference: TEST-ONLY\n"
        )
        result = self.validate()
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
