"""Enforce inward dependencies and portability of the source/host split."""
import ast
from graphlib import TopologicalSorter
from importlib.util import resolve_name
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "src" / "tabetai"


def dependencies(path):
    root = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(root):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if (ROOT / "src" / Path(*node.module.split("."))).is_dir():
                yield from (f"{node.module}.{name.name}" for name in node.names)
            else:
                yield node.module
        elif isinstance(node, ast.Import):
            yield from (name.name for name in node.names)


class ArchitectureTest(TestCase):
    def test_package_imports_are_acyclic(self):
        # Include function-local imports and resolve package attributes that are submodules.
        modules = {".".join(p.relative_to(ROOT / "src").with_suffix("").parts).removesuffix(".__init__"): p
                   for p in PKG.rglob("*.py")}
        graph = TopologicalSorter()
        for name, path in modules.items():
            package = name if path.name == "__init__.py" else name.rpartition(".")[0]
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom):
                    base = resolve_name("." * node.level + (node.module or ""), package)
                    imports = [f"{base}.{item.name}" if f"{base}.{item.name}" in modules else base
                               for item in node.names]
                elif isinstance(node, ast.Import):
                    imports = [item.name for item in node.names]
                else:
                    continue
                graph.add(name, *(target for target in imports if target in modules and target != name))
        graph.prepare()  # CycleError includes the path for the next contributor.

    def test_dependency_directions(self):
        rules = {
            "domain": {"domain", "knowledge"},
            "ports": {"ports"},
            "application": {"application", "domain", "ports", "localization", "storage", "knowledge"},
            "providers": {"providers", "ports", "domain", "knowledge"},
            "presentation": {"presentation", "localization", "domain", "storage", "knowledge"},
            "localization": {"localization", "knowledge", "private_json"},
            "commands": {"commands", "providers", "presentation", "application", "storage", "domain", "ports", "localization", "knowledge"},
            "storage": {"storage", "knowledge", "private_json"},
            "knowledge": {"knowledge"},
        }
        for layer, allowed in rules.items():
            for file in (PKG/layer).rglob("*.py"):
                for dep in dependencies(file):
                    with self.subTest(file=file.relative_to(ROOT), dependency=dep):
                        if dep.startswith("tabetai."):
                            self.assertIn(dep.split(".")[1],allowed)

    def test_knowledge_catalog_is_a_stdlib_read_only_leaf(self):
        # Runtime SQL and manifest I/O must not import provider, domain,
        # commands, model SDKs, or editorial modules. The neutral data leaf
        # is available to existing layers without a new dependency cycle.
        for path in (PKG / "knowledge").glob("*.py"):
            for dep in dependencies(path):
                with self.subTest(path=path.name, dependency=dep):
                    self.assertTrue(dep.startswith("tabetai.knowledge.") or dep.split(".")[0] in sys.stdlib_module_names,
                                    dep)

    def test_private_json_is_a_neutral_stdlib_leaf(self):
        for dep in dependencies(PKG / "private_json.py"):
            self.assertIn(dep.split(".")[0], sys.stdlib_module_names, dep)

    def test_platform_clients_stay_below_adapters_and_apart(self):
        """A client talks to one platform. Shared words and formats get a module of their own."""
        providers = PKG / "providers"
        platforms = {p.stem for p in (providers / "adapters").glob("*.py")} - {"__init__"}
        self.assertEqual(platforms & {p.stem for p in providers.glob("*.py")}, set(),
                         "put a platform's network client in providers/clients/")
        for file in (providers / "clients").glob("*.py"):
            for dep in dependencies(file):
                if not dep.startswith("tabetai.providers"):
                    continue
                with self.subTest(file=file.name, dependency=dep):
                    part, _, name = dep.removeprefix("tabetai.providers.").partition(".")
                    self.assertIn(part, {"clients", "geography", "transport"})
                    self.assertFalse(part == "clients" and name.split(".")[0] in platforms, "one platform per client")

    def test_bundle_runs_outside_the_repository(self):
        with TemporaryDirectory() as tmp:
            install = Path(tmp) / "installed"
            result = subprocess.run([sys.executable, str(ROOT/"tools"/"build_muse_bundle.py"), str(install)],
                                    cwd=tmp, capture_output=True, text=True, check=True)
            self.assertEqual(result.stderr, "")
            paths = ["bin/tabelog.py", "SKILL.md", "FLOW.md", "DESIGN.md",
                     "lib/tabetai/knowledge/food.db", "lib/tabetai/knowledge/food-manifest.json",
                     "references/food-guide.md", "references/booking.md", "references/recommendation.md", "references/place.md", "references/platforms.md", "references/errors.md", "references/itinerary.md",
                     "lib/tabetai/presentation/muse/card.css",
                     "lib/tabetai/presentation/muse/templates/recommendation.html",
                     "lib/tabetai/localization/locale/strings.json"]
            for name in paths:
                self.assertTrue((install/name).is_file(), name)
            self.assertFalse((install/"bin"/"tabetai").exists())
            self.assertFalse((install/"bin"/"calendar_feed.py").exists())
            self.assertEqual([p.relative_to(install).as_posix() for p in install.rglob("*.db")],
                             ["lib/tabetai/knowledge/food.db"])
            for old in ("FOOD-KNOWLEDGE.md", "FOOD-TOPOLOGY.md", "FOOD-TOPOLOGY.json",
                        "lib/tabetai/knowledge/food_names.json", "lib/tabetai/knowledge/food-v2.json",
                        "lib/tabetai/knowledge/regional-profiles.json"):
                self.assertFalse((install / old).exists(), old)
            for script in ["tabelog.py"]:
                subprocess.run([sys.executable,str(install/"bin"/script),"--help"], cwd=tmp,
                               capture_output=True, text=True, check=True)
            self.assertEqual([p.name for p in install.rglob("*draft*") if p.suffix != ".py"], [], "draft knowledge stays in the repository")
            food = [sys.executable, str(install/"bin"/"tabelog.py"), "food"]
            found = subprocess.run([*food, "resolve", "--allow-draft", "--term", "焙茶"], cwd=tmp, capture_output=True, text=True, check=True)
            self.assertIn("beverage:hojicha", found.stdout)
            context = Path(tmp)/"context.json"
            context.write_text("{}")
            missing = subprocess.run([*food, "retrieve", "--allow-draft", "--context", str(context)], cwd=tmp, capture_output=True, text=True)
            self.assertIn('"corpus_missing"', missing.stdout + missing.stderr)
            self.assertIn('"recommend"', missing.stdout + missing.stderr)
            second = subprocess.run([sys.executable, str(ROOT/"tools"/"build_muse_bundle.py"), str(install)],
                                    cwd=tmp, capture_output=True, text=True)
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("new directory", second.stderr)


class DocumentationTest(TestCase):
    def test_paths_are_classified_indexed_and_have_live_relative_links(self):
        docs = ROOT / "docs"
        index = (docs / "README.md").read_text(encoding="utf-8")
        names = {"architecture","development","integrations","operations","decisions"}
        for path in docs.rglob("*.md"):
            rel = path.relative_to(docs)
            body = path.read_text(encoding="utf-8")
            if rel != Path("README.md"):
                self.assertIn(rel.parts[0], names)
                self.assertEqual(len(rel.parts), 2)
                if path.name != "README.md":
                    pattern = r"[a-z0-9]+(?:-[a-z0-9]+)*\.md"
                    if rel.parts[0]=="decisions":
                        pattern = r"\d{4}-[a-z0-9]+(?:-[a-z0-9]+)*\.md"
                    self.assertRegex(path.name, "^"+pattern+"$")
                self.assertIn(f"]({rel.as_posix()})",index)
            self.assertTrue(body.startswith("# "), rel)
        for path in [*docs.rglob("*.md"),ROOT/"README.md",ROOT/"CONTRIBUTING.md"]:
            body=path.read_text(encoding="utf-8")
            for link in re.findall(r"\]\(([^\s)]+)\)", body):
                if "://" not in link and not link.startswith("#"):
                    self.assertTrue((path.parent/link.split("#",1)[0]).exists(), (path,link))
