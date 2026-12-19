"""Synthetic checks of the student evidence and package boundary."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from project import frozen_files, includable
from validate import COMPONENTS, load, validate


class SubmissionContractTests(unittest.TestCase):
    def setUp(self):
        stage = TemporaryDirectory()
        self.addCleanup(stage.cleanup)
        self.root = Path(stage.name)
        for name in COMPONENTS | {"fixtures", "tests", "tools"}:
            (self.root / name).mkdir()
        shutil.copytree(ROOT / "template", self.root / "template")
        group = load(ROOT / "template/group.example.yml")
        for name in [*group["paths"]["dependencies"], group["paths"]["compose"],
                     group["runtime"]["probe_fixture"], "fixtures/scenario-cases.yml",
                     "mqtt_connection.py", "registration_client.py",
                     "README.md", "SCENARIO.md", "RUBRIC.md", "STUDENT-GUIDE.md",
                     "AI-EVIDENCE.md", "GITHUB-ACTIONS.md"]:
            shutil.copy(ROOT / name, self.root / name)
        # These checks use the synthetic example roster, which matches the example
        # evidence records; the real Group 7 roster lives in ROOT/group.yml.
        shutil.copy(ROOT / "template/group.example.yml", self.root / "group.yml")
        for stem in ("group-answer", "cost-benefit", "debugging", "run", "runtime", "tests"):
            self.copy_example(stem, f"evidence/{stem}.yml")
        for stem in ("ai-use", "individual-reflections"):
            self.copy_example(stem, f"evidence/{stem}/00000001.yml")

    def copy_example(self, stem, name):
        target = self.root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f"template/{stem}.example.yml", target)

    def replace(self, name, before, after):
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(before, text)
        path.write_text(text.replace(before, after), encoding="utf-8")

    def test_examples_and_authored_fixture(self):
        self.assertEqual(validate(self.root, examples=True)["scenario_id"], "S09")
        # This is a synthetic roster fixture even after placement under evidence/.
        shutil.copy(self.root / "template/group.example.yml", self.root / "group.yml")
        self.assertEqual(validate(self.root, generated=True)["group_id"], "group-demo")

    def test_duplicate_yaml_key_rejected(self):
        self.replace("group.yml", '"scenario_id": "S09",', '"scenario_id": "S09", "scenario_id": "S09",')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            validate(self.root)

    def test_wrong_scenario_rejected(self):
        self.replace("group.yml", '"S09"', '"S99"')
        with self.assertRaisesRegex(ValueError, "S09"):
            validate(self.root)

    def test_wrong_story_rejected(self):
        self.replace("evidence/group-answer.yml", '"US-07"', '"US-08"')
        with self.assertRaisesRegex(ValueError, "US-0"):
            validate(self.root)

    def test_duplicate_story_rejected(self):
        self.replace("evidence/group-answer.yml", '"US-07"', '"US-01"')
        with self.assertRaisesRegex(ValueError, "Duplicate requirement"):
            validate(self.root)

    def test_wrong_cost_requirement_rejected(self):
        self.replace("evidence/cost-benefit.yml", '"S09-R30"', '"US-07"')
        with self.assertRaisesRegex(ValueError, "S09-R30"):
            validate(self.root)

    def test_cost_difference_uses_prototype_minus_baseline(self):
        self.replace("evidence/cost-benefit.yml", '"difference": -20', '"difference": 20')
        with self.assertRaisesRegex(ValueError, "prototype minus baseline"):
            validate(self.root)

    def test_escaping_evidence_path_rejected(self):
        self.replace("evidence/group-answer.yml", "SCENARIO.md", "../SCENARIO.md")
        with self.assertRaisesRegex(ValueError, "Invalid repository path"):
            validate(self.root)

    def test_unquoted_student_id_rejected(self):
        self.replace("group.yml", '"00000001"', "10000001")
        with self.assertRaisesRegex(ValueError, "not of type"):
            validate(self.root)

    def test_additional_individual_record_rejected(self):
        self.copy_example("ai-use", "evidence/ai-use/00000002.yml")
        with self.assertRaisesRegex(ValueError, "expected one YAML"):
            validate(self.root)

    def test_cross_revision_records_rejected(self):
        self.replace("evidence/runtime.yml", "a" * 40, "b" * 40)
        with self.assertRaisesRegex(ValueError, "SHAs differ"):
            validate(self.root, generated=True)

    def test_zip_uses_committed_blobs_despite_export_and_line_endings(self):
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, check=True,
                                  stdout=subprocess.PIPE).stdout

        git("init")
        git("config", "core.autocrlf", "true")
        git("config", "core.eol", "crlf")
        (self.root / ".gitattributes").write_bytes(
            b"*.txt text eol=crlf\nignored.txt export-ignore\nsubstituted.txt export-subst\n")
        expected = {"ignored.txt": b"retained\n", "substituted.txt": b"$Format:%H$\n"}
        for name, data in expected.items():
            (self.root / name).write_bytes(data)
        git("add", ".gitattributes", *expected)
        git("-c", "user.name=Fixture", "-c", "user.email=synthetic@example.invalid",
            "commit", "-m", "Synthetic export fixture")
        blobs = dict(frozen_files("HEAD", self.root))
        self.assertEqual({name: blobs[name] for name in expected}, expected)

    def test_zip_exclusion_policy(self):
        for name in ("internals/SETUP.md", ".github/workflows/check-project.yml",
                     "evidence/observation.txt", "evidence/ai-use/example.yml",
                     "staff/fixture.json", "debug.log", "private/notes.yml",
                     "backend-api/.env", "node_modules/dependency/package.json"):
            with self.subTest(name=name):
                self.assertFalse(includable(name))
        for name in ("group.yml", "evidence/group-answer.yml", "evidence/ai-use/00000001.yml",
                     "backend-api/Dockerfile", "fixtures/baseline-temperature.json"):
            with self.subTest(name=name):
                self.assertTrue(includable(name))


if __name__ == "__main__":
    unittest.main()
