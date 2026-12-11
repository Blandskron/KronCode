import ast
import os
import tokenize
from pathlib import Path
from textwrap import dedent

from django.conf import settings
from django.core.management import call_command
from django.test import SimpleTestCase


_SUBPROCESS_CALLS = {"call", "check_call", "check_output", "Popen", "run"}
_DYNAMIC_EXECUTION = {"eval", "builtins.eval", "os.system"}
_EXCLUDED = {
    ".git", ".venv", "venv", ".tox", ".nox", "__pycache__", ".pytest_cache",
    "build", "dist", "node_modules", "site-packages",
}


def imports_in(tree):
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for item in node.names:
                bound = item.name.split(".")[0]
                aliases[item.asname or bound] = item.name if item.asname else bound
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for item in node.names:
                aliases[item.asname or item.name] = f"{node.module}.{item.name}"
    return aliases


def qualified_name(expression, aliases):
    if isinstance(expression, ast.Name):
        return aliases.get(expression.id, expression.id)
    if isinstance(expression, ast.Attribute):
        parent = qualified_name(expression.value, aliases)
        if parent:
            return f"{parent}.{expression.attr}"
    return ""


def shell_arguments(call):
    # These subprocess entry points use Popen's positional arguments.
    yield from call.args[8:9]
    for item in call.keywords:
        if item.arg == "shell":
            yield item.value
        elif item.arg is None and isinstance(item.value, ast.Dict):
            for key, value in zip(item.value.keys, item.value.values):
                if isinstance(key, ast.Constant) and key.value == "shell":
                    yield value


def static_violations(source, filename="<fragmento>"):
    tree = ast.parse(source, filename=filename)
    aliases = imports_in(tree)
    violations = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = qualified_name(node.func, aliases)
        if name in _DYNAMIC_EXECUTION:
            violations.append((node.lineno, name))
        elif name.startswith("subprocess.") and name.removeprefix("subprocess.") in _SUBPROCESS_CALLS:
            if any(not isinstance(value, ast.Constant) or value.value is not False
                   for value in shell_arguments(node)):
                violations.append((node.lineno, "subprocess: shell debe ser False"))
    return sorted(violations)


def python_sources(root):
    for current, dirs, files in os.walk(root):
        directory = Path(current)
        dirs[:] = sorted(
            name for name in dirs
            if name not in _EXCLUDED
            and not (directory / name).is_symlink()
            and not (directory / name).is_junction()
            and not (directory / name / "pyvenv.cfg").is_file()
        )
        for name in sorted(files):
            path = directory / name
            if path.suffix == ".py" and not path.is_symlink():
                yield path


class StaticSecurityGateTests(SimpleTestCase):
    def test_repository_has_no_forbidden_python_calls(self):
        root = settings.BASE_DIR
        findings = []
        for path in python_sources(root):
            filename = path.relative_to(root).as_posix()
            with tokenize.open(path) as source:
                findings.extend(f"{filename}:{line}: {rule}"
                                for line, rule in static_violations(source.read(), filename))
        self.assertFalse(findings, "\n".join(findings))

    def test_scanner_detects_direct_calls_and_import_aliases_without_executing_them(self):
        cases = [
            ("import subprocess\nsubprocess.run(args, shell=True)", "subprocess: shell debe ser False"),
            ("import subprocess as proc\nproc.Popen(args, shell=True)", "subprocess: shell debe ser False"),
            ("from subprocess import check_output as output\noutput(args, **{'shell': True})",
             "subprocess: shell debe ser False"),
            ("from os import system as runner\nrunner(value)", "os.system"),
            ("import os as system_api\nsystem_api.system(value)", "os.system"),
            ("eval(value)", "eval"),
            ("from builtins import eval as evaluate\nevaluate(value)", "builtins.eval"),
        ]
        for fragment, rule in cases:
            with self.subTest(rule=rule, fragment=fragment):
                self.assertEqual(static_violations(fragment), [(len(fragment.splitlines()), rule)])

    def test_scanner_accepts_safe_calls_and_comments(self):
        source = dedent("""
            import ast
            from subprocess import run as launch

            # subprocess.run(args, shell=True)
            launch(args)
            launch(args, shell=False)
            ast.literal_eval(value)
        """)
        self.assertEqual(static_violations(source), [])

    def test_asset_catalog_matches_the_repository(self):
        call_command("generate_asset_catalog", check=True, verbosity=0)
