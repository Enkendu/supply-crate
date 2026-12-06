"""Tests for editor/build.py: joining the editor's ES modules into the single page."""

import importlib.util
import tempfile
from pathlib import Path

from .support import REPO, CheckCase

spec = importlib.util.spec_from_file_location("editor_build", Path(REPO, "editor", "build.py"))
build = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]  # the file exists
spec.loader.exec_module(build)  # type: ignore[union-attr]  # a source file always has a loader


class ModulesTest(CheckCase):
    """load_modules: the order a browser runs the modules in, and the mistakes it refuses."""

    def modules(self, files: dict[str, str]) -> Path:
        """A temporary js folder holding files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, text in files.items():
            Path(tmp.name, name).write_text(text, encoding="utf-8")
        return Path(tmp.name)

    def refused(self, files: dict[str, str], words: str) -> None:
        """load_modules exits with a message containing words."""
        try:
            build.load_modules("main.js", self.modules(files))
        except SystemExit as e:
            self.check(f"refused: {words}", words in str(e), e)
        else:
            self.check(f"refused: {words}", False, "it was accepted")

    def test_order_and_code(self) -> None:
        """Each module comes after what it imports; import lines and export keywords are gone."""
        js = self.modules(
            {
                "main.js": "import { b } from './b.js';\nimport './c.js';\nb();\n",
                "b.js": "import {\n  a,\n  A2,\n} from './a.js';\nexport function b() {\n  return a() + A2;\n}\n",
                "a.js": "export const A2 = 2;\nexport async function a() {}\nconst hidden = 1;\n",
                "c.js": "import { b } from './b.js';\nexport class C {}\nb();\n",
            }
        )
        mods = build.load_modules("main.js", js)
        self.check("order", [m.name for m in mods] == ["a.js", "b.js", "c.js", "main.js"], [m.name for m in mods])
        code = "\n".join(m.code for m in mods)
        self.check("no import or export left", "import" not in code and "export" not in code, code)
        self.check("declarations kept", "const A2 = 2;" in code and "async function a()" in code, code)
        self.check("exports found", mods[0].exports == {"A2", "a"}, mods[0].exports)

    def test_cycle(self) -> None:
        """An import cycle is fine: the module reached first runs last, as in a browser."""
        js = self.modules(
            {
                "main.js": "import { a } from './a.js';\na();\n",
                "a.js": "import { b } from './b.js';\nexport function a() { b(); }\n",
                "b.js": "import { a } from './a.js';\nexport function b() {}\nexport function c() { a(); }\n",
            }
        )
        names = [m.name for m in build.load_modules("main.js", js)]
        self.check("cycle order", names == ["b.js", "a.js", "main.js"], names)

    def test_mistakes(self) -> None:
        """Missing files and exports, unused modules, shared names and unknown forms are refused."""
        self.refused({"main.js": "import './gone.js';\n"}, "gone.js, which doesn't exist")
        self.refused({"main.js": "import { x } from './a.js';\n", "a.js": "const x = 1;\n"}, "imports x from ./a.js")
        self.refused({"main.js": "", "a.js": ""}, "No module imports a.js")
        self.refused(
            {"main.js": "import './a.js';\nfunction same() {}\n", "a.js": "const same = 1;\n"}, "both declare same"
        )
        self.refused({"main.js": "export default 1;\n"}, "doesn't understand")
        self.refused({"main.js": "import x from './a.js';\n", "a.js": ""}, "doesn't understand")

    def test_built_page(self) -> None:
        """The page holds one module script, with no import or export lines left."""
        page = build.build()
        self.check("one module script", page.count('<script type="module">') == 1)
        self.check("no import lines", "\nimport " not in page and "\nexport " not in page)
