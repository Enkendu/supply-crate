"""Run all the tests in a shuffled order, so a test that only passes after another one is found at once.

    python3 -m tests.shuffled            a new random order (its seed is printed first)
    python3 -m tests.shuffled --seed 42  the same order again, to repeat a failure

The test modules, the classes in each module and the tests in each class are shuffled; a module's or class's
tests still run together, so `setUpModule` and `setUpClass` run once each, as with `python3 -m unittest`.
"""

import argparse
import random
import sys
import unittest
from collections.abc import Iterator


def all_tests(suite: unittest.TestSuite) -> Iterator[unittest.TestCase]:
    """Every test case in SUITE, in the order unittest found them."""
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from all_tests(item)
        else:
            yield item


def shuffled(tests: list[unittest.TestCase], seed: int) -> list[unittest.TestCase]:
    """TESTS in an order picked by SEED: modules, then classes, then the tests in each class shuffled."""
    rnd = random.Random(seed)  # noqa: S311  # a test order, not security
    groups: dict[str, dict[type, list[unittest.TestCase]]] = {}
    for test in tests:
        groups.setdefault(type(test).__module__, {}).setdefault(type(test), []).append(test)
    modules = list(groups.values())
    rnd.shuffle(modules)
    order: list[unittest.TestCase] = []
    for classes in modules:
        in_module = list(classes.values())
        rnd.shuffle(in_module)
        for in_class in in_module:
            rnd.shuffle(in_class)
            order += in_class
    return order


def main(argv: list[str]) -> int:
    """Find the tests under the current folder, run them shuffled and return the exit code (0 = all passed)."""
    parser = argparse.ArgumentParser(prog="python3 -m tests.shuffled", description=__doc__.split("\n")[0])
    parser.add_argument("--seed", type=int, help="repeat the order of an earlier run")
    parser.add_argument("-v", "--verbose", action="store_true", help="name each test as it runs")
    args = parser.parse_args(argv)
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(1_000_000)
    print(f"Test order seed: {seed} (repeat with: python3 -m tests.shuffled --seed {seed})", file=sys.stderr)
    tests = list(all_tests(unittest.defaultTestLoader.discover(".")))
    runner = unittest.TextTestRunner(verbosity=2 if args.verbose else 1)
    result = runner.run(unittest.TestSuite(shuffled(tests, seed)))
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
