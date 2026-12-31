"""The mutation records in mutation/ (skills/mutation, "The records") are whole: a record names its
file and lists no dropped test, a settled one accounts for every survivor its run left and names
its pull request, and an area's survivors are its first run's, one a line.

Run with `python3 tests/test_mutation_records.py` from the repository's root (standard library only).
"""

import json
import pathlib
import unittest

RECORDS = pathlib.Path(__file__).resolve().parent.parent / "mutation"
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


if __name__ == "__main__":
    unittest.main()
