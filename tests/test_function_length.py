"""No function in the shipped Python code is longer than 60 lines (ruff limits branches and statements, not lines)."""

import ast

from supply_crate import REPO_DIR

from .support import CheckCase

MAX_LINES = 60


class FunctionLengthTest(CheckCase):
    """Long functions are split into named steps (ROADMAP step D21); this keeps them that way."""

    def test_no_function_is_longer_than_the_limit(self) -> None:
        too_long = []
        for path in sorted((REPO_DIR / "supply_crate").rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    lines = (node.end_lineno or node.lineno) - node.lineno + 1
                    if lines > MAX_LINES:
                        too_long.append(f"{path.relative_to(REPO_DIR)}:{node.lineno} {node.name} ({lines} lines)")
        self.check(f"functions over {MAX_LINES} lines", not too_long, "\n".join(too_long))
