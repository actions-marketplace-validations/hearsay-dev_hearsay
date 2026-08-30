from __future__ import annotations

import textwrap
import unittest

from hearsay import pyanalysis as pa


def reasons_of(source: str) -> list[str]:
    tree = pa.parse_source(textwrap.dedent(source))
    assert tree is not None
    fns = pa.test_functions(tree)
    assert len(fns) == 1, f"expected 1 test fn, got {len(fns)}"
    return pa.vacuous_reasons(fns[0])


class VacuousTestDetection(unittest.TestCase):
    def test_healthy_assert(self):
        src = """
        def test_ok():
            x = 1 + 1
            assert x == 2
        """
        self.assertEqual([], reasons_of(src))

    def test_no_assertions(self):
        src = """
        def test_silent():
            x = compute()
            logger.info(x)
        """
        self.assertTrue(any("no assertions" in r for r in reasons_of(src)))

    def test_assert_true(self):
        src = """
        def test_always():
            assert True
        """
        self.assertTrue(any("assert True" in r for r in reasons_of(src)))

    def test_self_comparison(self):
        src = """
        def test_tautology():
            x = f()
            assert x == x
        """
        self.assertTrue(any("itself" in r for r in reasons_of(src)))

    def test_empty_loop(self):
        src = """
        def test_loopy():
            for case in ():
                assert case is not None
        """
        self.assertTrue(any("empty literal" in r for r in reasons_of(src)))

    def test_bare_except_swallow(self):
        src = """
        def test_swallowed():
            try:
                assert risky() == 1
            except Exception:
                pass
        """
        self.assertTrue(any("swallows" in r for r in reasons_of(src)))

    def test_unittest_assert_counts(self):
        src = """
        import unittest

        class T(unittest.TestCase):
            def test_unit(self):
                self.assertEqual(add(1, 2), 3)
        """
        self.assertEqual([], reasons_of(src))

    def test_unittest_missing_assert(self):
        src = """
        import unittest

        class T(unittest.TestCase):
            def test_unit(self):
                result = run()
                print(result)
        """
        self.assertTrue(any("no assertions" in r for r in reasons_of(src)))

    def test_pytest_raises_counts(self):
        src = """
        import pytest

        def test_raises():
            with pytest.raises(ValueError):
                parse("nonsense")
        """
        self.assertEqual([], reasons_of(src))

    def test_test_functions_finding(self):
        src = textwrap.dedent(
            """
        def helper():
            return 1

        def test_a():
            assert helper() == 1
        """
        )
        tree = pa.parse_source(src)
        self.assertIsNotNone(tree)
        names = [fn.name for fn in pa.test_functions(tree)]
        self.assertEqual(["test_a"], names)


if __name__ == "__main__":
    unittest.main()
