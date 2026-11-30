import unittest

from buildtrace import PlanError, plan


class PlannerTests(unittest.TestCase):
    def test_dependencies_run_before_consumers(self):
        graph = {"tasks": [
            {"name": "pack", "needs": ["mesh", "texture"]},
            {"name": "texture", "needs": ["source"]},
            {"name": "source"},
            {"name": "mesh", "needs": ["source"]},
        ]}
        self.assertEqual(plan(graph), ["source", "mesh", "texture", "pack"])

    def test_order_does_not_depend_on_manifest_order(self):
        tasks = [{"name": "b"}, {"name": "a"}, {"name": "c", "needs": ["a", "b"]}]
        self.assertEqual(plan({"tasks": tasks}), plan({"tasks": list(reversed(tasks))}))

    def test_cycles_and_self_dependencies_are_rejected(self):
        for tasks in (
            [{"name": "a", "needs": ["a"]}],
            [{"name": "a", "needs": ["b"]}, {"name": "b", "needs": ["a"]}],
        ):
            with self.subTest(tasks=tasks), self.assertRaisesRegex(PlanError, "cycle"):
                plan({"tasks": tasks})

    def test_missing_dependencies_are_rejected(self):
        with self.assertRaisesRegex(PlanError, "Unknown dependencies"):
            plan({"tasks": [{"name": "pack", "needs": ["missing"]}]})

    def test_invalid_manifest_and_duplicate_names(self):
        invalid = [None, {}, {"tasks": {}}, {"tasks": [None]}, {"tasks": [{}]},
                   {"tasks": [{"name": " x"}]}, {"tasks": [{"name": "x", "needs": "y"}]},
                   {"tasks": [{"name": "x", "needs": [None]}]},
                   {"tasks": [{"name": "x", "command": "ignored"}]},
                   {"tasks": [{"name": "x"}, {"name": "x"}]},
                   {"tasks": [{"name": "x", "needs": ["y", "y"]}, {"name": "y"}]}]
        for manifest in invalid:
            with self.subTest(manifest=manifest), self.assertRaises(PlanError):
                plan(manifest)

    def test_empty_graph(self):
        self.assertEqual(plan({"tasks": []}), [])


if __name__ == "__main__":
    unittest.main()
