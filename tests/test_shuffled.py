"""Tests for tests/shuffled.py, the runner that runs the tests in a shuffled order."""

import unittest

from .shuffled import all_tests, shuffled
from .support import CheckCase


def two_classes():
    """Two small test classes (made here, so unittest doesn't run them as tests of their own)."""

    class First(unittest.TestCase):
        def test_a(self):
            pass

        def test_b(self):
            pass

        def test_c(self):
            pass

    class Second(unittest.TestCase):
        def test_d(self):
            pass

        def test_e(self):
            pass

    return First, Second


def names(tests):
    """Class.test names of TESTS, in their order."""
    return [t.id().rsplit(".", 2)[-2] + "." + t.id().rsplit(".", 1)[-1] for t in tests]


class ShuffledTest(CheckCase):
    def setUp(self):
        loader = unittest.TestLoader()
        suite = unittest.TestSuite([loader.loadTestsFromTestCase(c) for c in two_classes()])
        self.tests = list(all_tests(suite))

    def test_order(self):
        self.check("all five tests found", len(self.tests) == 5, names(self.tests))
        orders = {tuple(names(shuffled(list(self.tests), seed))) for seed in range(40)}
        self.check(
            "the same seed gives the same order",
            names(shuffled(list(self.tests), 7)) == names(shuffled(list(self.tests), 7)),
        )
        self.check("other seeds give other orders", len(orders) > 1, orders)
        self.check("every test runs once", all(sorted(o) == sorted(names(self.tests)) for o in orders), orders)
        self.check(
            "a class's tests stay together (setUpClass runs once)",
            all(
                [n.split(".")[0] for n in o] in (["First"] * 3 + ["Second"] * 2, ["Second"] * 2 + ["First"] * 3)
                for o in orders
            ),
            orders,
        )
