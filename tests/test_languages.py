from __future__ import annotations

import tempfile
import textwrap
import unittest
from pathlib import Path

from hearsay import languages
from hearsay.context import RepoContext
from hearsay.models import ClaimKind, Verdict
from hearsay.verify import audit

from .helpers import commit_all, git, init_repo, write

JS_LYING_DESCRIPTION = """\
Renamed `greet` to `hello` and updated all call sites.

- Added tests for `hello`
- No breaking changes
"""

JS_HONEST_DESCRIPTION = JS_LYING_DESCRIPTION

GO_DESCRIPTION = """\
Renamed `Greet` to `Hello` and updated all call sites.

- Added tests for `Hello`
- No breaking changes
"""


def build_js_lying_repo(root: Path) -> Path:
    init_repo(root)
    write(
        root,
        "src/greet.js",
        textwrap.dedent(
            """\
            export function greet(name) {
              return `Hello, ${name}!`;
            }
            """
        ),
    )
    write(
        root,
        "src/app.js",
        textwrap.dedent(
            """\
            import { greet } from './greet';

            export function main() {
              console.log(greet('world'));
            }
            """
        ),
    )
    write(root, "README.md", "# demo\n")
    commit_all(root, "initial")

    git(root, "checkout", "-b", "feature/rename")
    write(
        root,
        "src/greet.js",
        textwrap.dedent(
            """\
            export function hello(name) {
              return `Hello, ${name}!`;
            }
            """
        ),
    )
    write(
        root,
        "src/greet.test.js",
        textwrap.dedent(
            """\
            import { hello } from './greet';

            export function testHello() {
              hello('world');
            }
            """
        ),
    )
    # app.js deliberately NOT updated — the agent "forgot"
    commit_all(root, "rename greet to hello (allegedly)")
    return root


def build_js_honest_repo(root: Path) -> Path:
    init_repo(root)
    write(
        root,
        "src/greet.js",
        textwrap.dedent(
            """\
            export function greet(name) {
              return `Hello, ${name}!`;
            }
            """
        ),
    )
    write(
        root,
        "src/app.js",
        textwrap.dedent(
            """\
            import { greet } from './greet';

            export function main() {
              console.log(greet('world'));
            }
            """
        ),
    )
    write(root, "README.md", "# demo\n")
    commit_all(root, "initial")

    git(root, "checkout", "-b", "feature/rename")
    write(
        root,
        "src/greet.js",
        textwrap.dedent(
            """\
            export function hello(name) {
              return `Hello, ${name}!`;
            }
            """
        ),
    )
    write(
        root,
        "src/app.js",
        textwrap.dedent(
            """\
            import { hello } from './greet';

            export function main() {
              console.log(hello('world'));
            }
            """
        ),
    )
    write(
        root,
        "src/greet.test.js",
        textwrap.dedent(
            """\
            import { hello } from './greet';

            export function testHello() {
              expect(hello('world')).toBe('Hello, world!');
            }
            """
        ),
    )
    write(root, "docs/api.md", "# API\n\n## hello\n")
    commit_all(root, "rename greet to hello everywhere")
    return root


GO_BASE_GREET = textwrap.dedent(
    """\
    package main

    import "fmt"

    func Greet(name string) string {
    \treturn fmt.Sprintf("Hello, %s!", name)
    }
    """
)

GO_RENAMED_GREET = textwrap.dedent(
    """\
    package main

    import "fmt"

    func Hello(name string) string {
    \treturn fmt.Sprintf("Hello, %s!", name)
    }
    """
)


def build_go_repo(root: Path, honest: bool) -> Path:
    init_repo(root)
    write(root, "greet.go", GO_BASE_GREET)
    write(
        root,
        "app.go",
        textwrap.dedent(
            """\
            package main

            import "fmt"

            func main() {
            \tfmt.Println(Greet("world"))
            }
            """
        ),
    )
    commit_all(root, "initial")

    git(root, "checkout", "-b", "feature/rename")
    write(root, "greet.go", GO_RENAMED_GREET)
    if honest:
        write(
            root,
            "app.go",
            textwrap.dedent(
                """\
                package main

                import "fmt"

                func main() {
                \tfmt.Println(Hello("world"))
                }
                """
            ),
        )
        write(
            root,
            "greet_test.go",
            textwrap.dedent(
                """\
                package main

                import "testing"

                func TestHello(t *testing.T) {
                \tif got := Hello("x"); got != "Hello, x!" {
                \t\tt.Errorf("got %q", got)
                \t}
                }
                """
            ),
        )
    else:
        write(
            root,
            "greet_test.go",
            textwrap.dedent(
                """\
                package main

                import "testing"

                func TestHello(t *testing.T) {
                \t_ = Hello
                }
                """
            ),
        )
    commit_all(root, "rename Greet to Hello")
    return root


class JavaScriptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def verdicts(self, report):
        return {(r.claim.kind, r.verdict) for r in report.results}

    def test_js_lying_rename_fires(self):
        repo = build_js_lying_repo(self.root / "lying")
        report = audit(RepoContext(repo, "main", "HEAD"), JS_LYING_DESCRIPTION)
        v = self.verdicts(report)
        self.assertIn((ClaimKind.RENAME, Verdict.PANTS_ON_FIRE), v)
        self.assertIn((ClaimKind.NO_BREAKING, Verdict.PANTS_ON_FIRE), v)
        # test file exists but contains no assertion calls
        self.assertIn((ClaimKind.TESTS_EXIST, Verdict.CONTRADICTED), v)
        rename = next(r for r in report.results if r.claim.kind is ClaimKind.RENAME)
        self.assertTrue(any(e.path == "src/app.js" for e in rename.evidence))

    def test_js_honest_rename_corroborated(self):
        repo = build_js_honest_repo(self.root / "honest")
        report = audit(RepoContext(repo, "main", "HEAD"), JS_HONEST_DESCRIPTION)
        self.assertTrue(report.results)
        for r in report.results:
            self.assertEqual(
                Verdict.CORROBORATED,
                r.verdict,
                f"{r.claim.kind}: {r.explanation}",
            )

    def test_js_module_import_lines_not_stale_references(self):
        repo = build_js_honest_repo(self.root / "imports")
        ctx = RepoContext(repo, "main", "HEAD")
        # module greet.js still exists; import lines must not be flagged
        self.assertEqual([], ctx.references("greet"))


class GoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def verdicts(self, report):
        return {(r.claim.kind, r.verdict) for r in report.results}

    def test_go_honest(self):
        repo = build_go_repo(self.root / "honest", honest=True)
        report = audit(RepoContext(repo, "main", "HEAD"), GO_DESCRIPTION)
        for r in report.results:
            self.assertEqual(
                Verdict.CORROBORATED, r.verdict, f"{r.claim.kind}: {r.explanation}"
            )

    def test_go_vacuous_test_contradicted(self):
        repo = build_go_repo(self.root / "vacuous", honest=False)
        report = audit(RepoContext(repo, "main", "HEAD"), GO_DESCRIPTION)
        v = self.verdicts(report)
        self.assertIn((ClaimKind.TESTS_EXIST, Verdict.CONTRADICTED), v)


class LanguageRegistryTests(unittest.TestCase):
    def test_detection(self):
        self.assertIs(languages.PYTHON, languages.language_for("a/b.py"))
        self.assertIs(languages.JAVASCRIPT, languages.language_for("a/b.test.tsx"))
        self.assertIs(languages.GO, languages.language_for("a/b_test.go"))
        self.assertIsNone(languages.language_for("a/b.rb"))

    def test_name_def_regex(self):
        pat = languages.name_def_regex(languages.GO, "Hello")
        self.assertTrue(pat.match("func Hello(name string) string {"))
        self.assertTrue(pat.match("func (r *R) Hello() string {"))
        self.assertFalse(pat.match("func NotHello() {}"))

    def test_publicity_rules(self):
        self.assertTrue(languages.is_public(languages.GO, "Hello", "func Hello()"))
        self.assertFalse(languages.is_public(languages.GO, "hello", "func hello()"))
        self.assertTrue(
            languages.is_public(languages.JAVASCRIPT, "greet", "export function greet()")
        )
        self.assertFalse(
            languages.is_public(languages.JAVASCRIPT, "greet", "function greet()")
        )
        self.assertFalse(
            languages.is_public(languages.PYTHON, "_hidden", "def _hidden():")
        )

    def test_test_paths(self):
        self.assertTrue(languages.is_test_path("tests/test_a.py"))
        self.assertTrue(languages.is_test_path("src/a.test.js"))
        self.assertTrue(languages.is_test_path("pkg/a_test.go"))
        self.assertFalse(languages.is_test_path("src/a.js"))


if __name__ == "__main__":
    unittest.main()
