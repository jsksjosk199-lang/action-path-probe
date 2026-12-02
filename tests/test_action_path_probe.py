import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from action_path_probe import compile_rules, evaluate, git_files, matches, tokenize

ROOT = Path(__file__).resolve().parents[1]


class MatchingTests(unittest.TestCase):
    def test_globstar_across_directories_and_root(self):
        rule = tokenize("**/src/**/test-*.py")
        for path in ["src/test-a.py", "core/src/pkg/test-a.py"]:
            self.assertTrue(matches(rule, path))
        for path in ["src/test-dir/a.py", "core/src/test-a.pyx", "SRC/test-a.py"]:
            self.assertFalse(matches(rule, path))

    def test_ranges_quantifiers_and_escape(self):
        rule = tokenize(r"pkg/v[0-9]+x?/set\+up.md")
        self.assertTrue(matches(rule, "pkg/v123x/set+up.md"))
        self.assertTrue(matches(rule, "pkg/v1/set+up.md"))
        self.assertFalse(matches(rule, "pkg/v/set+up.md"))
        self.assertFalse(matches(rule, "pkg/v1xx/set+up.md"))

    def test_reinclude_after_exclusion(self):
        rules = compile_rules("paths", ["web/**", "!web/docs/**", "**/preview.png"])
        result = evaluate("paths", rules, ["web/docs/preview.png", "web/docs/setup.md", "misc.txt"])
        files = {item["file"]: item for item in result["files"]}
        self.assertTrue(result["runs_on_paths"])
        self.assertEqual([1, 2, 3], [match["rule"] for match in files["web/docs/preview.png"]["matches"]])
        self.assertFalse(files["web/docs/setup.md"]["included"])
        self.assertFalse(files["misc.txt"]["included"])

    def test_paths_ignore_and_empty_input(self):
        rules = compile_rules("paths-ignore", ["**/*.md"])
        for paths in [[], ["README.md", "guide/release.md"]]:
            self.assertFalse(evaluate("paths-ignore", rules, paths)["runs_on_paths"])
        self.assertTrue(evaluate("paths-ignore", rules, ["README.md", "src/main.py"])["runs_on_paths"])

    def test_rejects_unsupported_filter_or_paths(self):
        for pattern in ["!docs/**", "[A-z].md", "path/+file", "[]", "!"]:
            with self.subTest(pattern=pattern), self.assertRaises(ValueError):
                compile_rules("paths", [pattern])
        with self.assertRaises(ValueError):
            evaluate("paths", compile_rules("paths", ["**"]), ["../doc.md"])

    def test_demo_cli_and_assertion_failure(self):
        script = ROOT / "action_path_probe.py"
        sample = ROOT / "examples/monorepo.json"
        command = [sys.executable, str(script), "--cases", str(sample), "--format", "json"]
        result = subprocess.run(command, capture_output=True, check=True)
        self.assertTrue(json.loads(result.stdout)["passed"])
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "failure.json"
            fixture.write_text('{"patterns":["x"],"cases":[{"name":"mismatch","files":["docs"],"expect":true}]}',
                               encoding="utf-8")
            command[3] = str(fixture)
            failure = subprocess.run(command, capture_output=True)
            self.assertEqual(1, failure.returncode)
            self.assertFalse(json.loads(failure.stdout)["passed"])

    @unittest.skipUnless(shutil.which("git"), "Git is unavailable")
    def test_pr_and_push_compare_different_local_file_sets(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def git(*args):
                return subprocess.run(["git", "-C", folder, *args], capture_output=True, check=True)

            git("init", "-b", "base")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            (root / "old name.md").touch()
            git("add", ".")
            git("commit", "-m", "Initial")
            git("branch", "topic")
            (root / "base.txt").touch()
            git("add", ".")
            git("commit", "-m", "Base changed")
            git("switch", "topic")
            git("mv", "old name.md", "new name.md")
            git("commit", "-m", "Renamed")
            self.assertEqual(sorted(git_files(folder, "base", "topic", "pr")), ["new name.md", "old name.md"])
            self.assertEqual(sorted(git_files(folder, "base", "topic", "push")),
                             ["base.txt", "new name.md", "old name.md"])


if __name__ == "__main__":
    unittest.main()
