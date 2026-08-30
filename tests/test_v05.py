from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearsay import cli
from hearsay.context import RepoContext
from hearsay.demo import build_demo_repo
from hearsay.mcp_server import serve
from hearsay.score import compare_baseline, compute, load_baseline, save_baseline

from .helpers import git, write


def make_demo(root: Path) -> Path:
    build_demo_repo(root)
    return root


def rpc(messages: list[dict]) -> tuple[list[dict], int]:
    """Run the MCP server over in-memory streams; return parsed responses."""
    stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
    stdout = io.StringIO()
    code = serve(stdin=stdin, stdout=stdout)
    responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line]
    return responses, code


class McpServerTests(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        responses, code = rpc(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            ]
        )
        self.assertEqual(0, code)
        self.assertEqual(2, len(responses))  # notification produces no response
        init = responses[0]
        self.assertEqual("2025-06-18", init["result"]["protocolVersion"])
        self.assertEqual("hearsay", init["result"]["serverInfo"]["name"])
        names = {t["name"] for t in responses[1]["result"]["tools"]}
        self.assertEqual(
            {"hearsay_check", "hearsay_testlint", "hearsay_score",
             "hearsay_clones", "hearsay_template"},
            names,
        )

    def test_tools_call_template(self):
        responses, _ = rpc(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                 "params": {"name": "hearsay_template", "arguments": {}}},
            ]
        )
        text = responses[0]["result"]["content"][0]["text"]
        self.assertIn("[call-sites]", text)

    def test_tools_call_check_on_lying_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_demo(Path(tmp) / "r")
            responses, _ = rpc(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "hearsay_check", "arguments": {
                         "repo": str(repo),
                         "base": "main",
                         "description": "Renamed `greet` to `hello`.",
                     }}},
                ]
            )
            text = responses[0]["result"]["content"][0]["text"]
            self.assertIn("pants-on-fire", text)

    def test_unknown_tool_and_bad_repo_are_tool_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            responses, _ = rpc(
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                     "params": {"name": "nope", "arguments": {}}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": "hearsay_check",
                                "arguments": {"repo": tmp, "description": "x"}}},
                ]
            )
            self.assertIn("error", responses[0])
            self.assertEqual(-32602, responses[0]["error"]["code"])
            self.assertTrue(responses[1]["result"]["isError"])

    def test_unknown_method_errors(self):
        responses, _ = rpc([{"jsonrpc": "2.0", "id": 7, "method": "bogus/thing"}])
        self.assertEqual(-32601, responses[0]["error"]["code"])

    def test_parse_error(self):
        stdin = io.StringIO("not json\n")
        stdout = io.StringIO()
        serve(stdin=stdin, stdout=stdout)
        response = json.loads(stdout.getvalue())
        self.assertEqual(-32700, response["error"]["code"])


class CommitMsgTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "r"
        build_demo_repo(self.repo)
        git(self.repo, "checkout", "main")

    def _stage_and_check(self, message: str, content: str | None = None) -> int:
        write(self.repo, "new_module.py", content or "def brand_new():\n    return 1\n")
        git(self.repo, "add", "-A")
        msg = self.repo / ".git" / "COMMIT_MSG_TEST"
        msg.write_text(message, encoding="utf-8")
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            return cli.main(["commitmsg", "--repo", str(self.repo), str(msg)])

    def test_lying_message_fails(self):
        # pure-addition staged diff + "added tests" claim with no test files
        code = self._stage_and_check("Added tests for `brand_new`.\n")
        self.assertEqual(2, code)

    def test_honest_message_passes(self):
        code = self._stage_and_check("Modified `new_module.py` to add brand_new.\n")
        self.assertEqual(0, code)

    def test_missing_message_file_errors(self):
        with self.assertRaises(SystemExit):
            cli.main(
                ["commitmsg", "--repo", str(self.repo),
                 str(self.repo / "definitely-missing.txt")]
            )


class BaselineRatchetTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "r"
        build_demo_repo(self.repo)  # has tests dir? no — demo has no tests dir.
        # give it a minimal healthy test so score is not N/A
        write(
            self.repo,
            "tests/test_ok.py",
            "from greet import hello\n\n\ndef test_ok():\n    assert hello('a')\n",
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-m", "add test")

    def test_save_load_compare_flow(self):
        ctx = RepoContext(self.repo, "main", "HEAD")
        result = compute(ctx)
        self.assertIsNotNone(result.score)
        assert result.score is not None
        path = save_baseline(self.repo, result)
        self.assertTrue(path.exists())
        baseline = load_baseline(self.repo)
        assert baseline is not None
        self.assertEqual(result.score, baseline["score"])

        # no regression → passes
        passed, msg = compare_baseline(compute(RepoContext(self.repo, "main", "HEAD")), baseline)
        self.assertTrue(passed)
        self.assertIn("matches baseline", msg)

        # make it worse: add a vacuous test → score drops → regression fails
        write(
            self.repo,
            "tests/test_bad.py",
            "from greet import hello\n\n\ndef test_bad():\n    print(hello('b'))\n",
        )
        worse = compute(RepoContext(self.repo, "main", "HEAD"))
        assert worse.score is not None
        self.assertLess(worse.score, result.score)
        passed, msg = compare_baseline(worse, baseline)
        self.assertFalse(passed)
        self.assertIn("regression", msg)

    def test_score_command_baseline_gate(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            cli.main(["score", "--repo", str(self.repo), "--save-baseline"])
        self.assertTrue((self.repo / ".hearsay-baseline.json").exists())

        # worsen the repo
        write(
            self.repo,
            "tests/test_bad2.py",
            "from greet import hello\n\n\ndef test_bad2():\n    x = hello('c')\n    print(x)\n",
        )
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["score", "--repo", str(self.repo)])
        self.assertEqual(1, code)
        self.assertIn("baseline ratchet: regression", buf.getvalue())

        # --ignore-baseline skips the ratchet
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["score", "--repo", str(self.repo), "--ignore-baseline"])
        self.assertEqual(0, code)


class CommitsFlagTests(unittest.TestCase):
    def test_check_commits_audits_branch_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            # branch commit msg: "rename greet to hello (allegedly)"
            repo = make_demo(Path(tmp) / "c")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                code = cli.main(
                    ["check", "--repo", str(repo), "--base", "main",
                     "--commits", "--format", "json", "--no-color"]
                )
            self.assertEqual(0, code)
            payload = json.loads(buf.getvalue())
            texts = " ".join(c["text"] for c in payload["claims"])
            self.assertIn("rename greet to hello", texts)


if __name__ == "__main__":
    unittest.main()
