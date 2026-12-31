"""The mutation records in mutation/ (skills/mutation, "The records") are whole: a record names its
file and lists no dropped test, a settled one accounts for every survivor its run left and names
its pull request, and an area's survivors are its first run's, one a line. And mutation.toml, this
repository's config for the skill's mutate.py, is valid and names what the records do.

Run with `python3 tests/test_mutation_records.py` from the repository's root (standard library only).
"""

import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RECORDS = ROOT / "mutation"
sys.path.insert(0, str(ROOT / "skills" / "mutation"))
import mutate  # noqa: E402
OUTCOMES = ("killed", "timeout", "survived", "no tests", "crashed", "not run")


class MutationRecords(unittest.TestCase):
    def test_a_record_names_its_file_lists_no_dropped_test_and_its_files_add_up(self):
        records = sorted(RECORDS.glob("*.json"))
        self.assertTrue(records)
        for path in records:
            with self.subTest(record=path.name):
                record = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(record["name"], path.stem)
                self.assertEqual(record["dropped"], [], "a dropped test is settled before its record is committed")
                self.assertEqual(sorted(record["first"]["files"]), record["modules"])
                for run in ("first", "last"):
                    if run in record:
                        for outcome in OUTCOMES:
                            by_file = sum(f[outcome] for f in record[run]["files"].values())
                            self.assertEqual(record[run][outcome], by_file, f"{run}: {outcome}")

    def test_a_settled_record_gives_each_survivor_its_run_left_as_an_equivalent_with_why(self):
        for path in sorted(RECORDS.glob("*.json")):
            record = json.loads(path.read_text(encoding="utf-8"))
            if "last" not in record:
                continue
            with self.subTest(record=path.name):
                self.assertEqual(record["last"]["no tests"] + record["last"]["not run"] + record["last"]["crashed"], 0)
                self.assertEqual(record["last"]["survived"], record["equivalent"])
                self.assertEqual(len(record["equivalents"]), record["equivalent"])
                self.assertEqual(len({e["name"] for e in record["equivalents"]}), record["equivalent"])
                for e in record["equivalents"]:
                    self.assertTrue(e["why"].strip() and e["removed"] and e["added"], e["name"])
                self.assertEqual(sorted(record["content"]), record["modules"])
                # mutate.py counts a run as settled, and its modules as current, by this number
                self.assertIs(type(record["pr"]), int, "a settled run names the pull request that settled it")
                self.assertGreater(record["pr"], 0)

    def test_an_areas_survivors_are_its_first_runs_one_a_line(self):
        for path in sorted(RECORDS.glob("survivors/*.json")):
            with self.subTest(area=path.stem):
                text = path.read_text(encoding="utf-8")
                survivors = json.loads(text)
                self.assertEqual(text.count("\n"), len(survivors) + 2, "one survivor a line, between the brackets")
                first = json.loads((RECORDS / f"baseline-{path.stem}.json").read_text(encoding="utf-8"))["first"]
                self.assertEqual(len(survivors), first["survived"])
                self.assertEqual(len({s["name"] for s in survivors}), len(survivors))
                for s in survivors:
                    self.assertEqual(sorted(s), ["added", "function", "line", "module", "name", "removed"])


class MutationConfig(unittest.TestCase):
    """mutation.toml: what `python3 skills/mutation/mutate.py <command>` reads here."""

    def setUp(self):
        mutate.setup(ROOT / "mutation.toml")  # refused, naming the field, if it doesn't match the schema

    def test_the_config_is_valid_and_its_one_module_is_the_one_the_records_name(self):
        self.assertEqual((mutate.PROJECT, mutate.RECORDS), (ROOT / "messages", RECORDS))
        self.assertEqual(sorted(mutate.project_modules()), ["messages.py"])
        self.assertEqual(mutate.area_of("messages.py"), "messages")
        for path in sorted(RECORDS.glob("*.json")):
            with self.subTest(record=path.name):
                record = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(record["modules"], ["messages.py"])
                self.assertEqual(record["area"], "messages")
        for path in sorted(RECORDS.glob("survivors/*.json")):
            self.assertEqual(path.stem, "messages")
            modules = {s["module"] for s in json.loads(path.read_text(encoding="utf-8"))}
            self.assertEqual(modules, {"messages.py"})

    def test_a_runs_tree_gets_every_file_of_the_folder_the_code_the_tests_and_what_they_read(self):
        """A file added to messages/ is the package's, a test's, or named in `also_copy`: one in
        none of them would be missing where a run's tests look for it."""
        project = mutate.PROJECT
        copied = {*mutate.source_paths(project), *mutate.test_paths(project)}
        tracked = {p.name for p in project.iterdir() if p.name not in ("__pycache__", "mutants", ".venv")}
        self.assertEqual(copied, tracked)
        self.assertEqual([mutate.test_name(f) for f in mutate.fast_tests()], ["test_messages.py"])

    def test_the_trees_install_is_pinned_line_by_line(self):
        [venv, pip] = mutate.INSTALL
        self.assertEqual(venv[1:], ["-m", "venv", ".venv"])
        pins = (project_file := mutate.PROJECT / pip[-1]).resolve()
        self.assertEqual(pins, ROOT / "ci" / "mutation-requirements.txt", project_file)
        lines = [x for x in pins.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        self.assertTrue(any(x.startswith("mutmut==") for x in lines))
        self.assertTrue(any(x.startswith("pytest==") for x in lines))
        for line in lines:
            self.assertRegex(line, r"^[A-Za-z0-9_.-]+==[0-9][0-9A-Za-z.]*$")
        # the tests' own tools, as the workflow that runs every test here pins them
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        for line in lines:
            name = line.split("==")[0]
            if f" {name}==" in workflow:
                self.assertIn(f" {line}", workflow + " ", f"{name} is pinned differently in tests.yml")


if __name__ == "__main__":
    unittest.main()
