import ast
import inspect
import json
import re
from importlib import import_module
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.apps import apps
from django.core.management import get_commands
from django.forms import BaseForm

from apps.core.asset_catalog_schema import AssetCatalog
from apps.tools.registry import registry


CATALOG_PATH = "docs/generated/asset-catalog.json"
METADATA_PATH = "docs/asset-catalog.metadata.json"
_ARTIFACTS = {"__pycache__", ".pytest_cache"}


def _inventory(root, folder, pattern):
    paths = (path.relative_to(root) for path in (root / folder).rglob(pattern)
             if path.is_file() and not path.is_symlink())
    return sorted((path for path in paths if not _ARTIFACTS.intersection(path.parts)), key=Path.as_posix)


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _read_tree(path):
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=path.name)


def _project_apps(root, annotations):
    descriptions = []
    models = []
    for app in sorted(apps.get_app_configs(), key=lambda item: item.name):
        if not app.name.startswith("apps."):
            continue
        descriptions.append({
            "id": app.name,
            "path": Path(app.path).relative_to(root).as_posix(),
            **annotations.get(app.name, {"status": "unclassified", "roadmap_action": "UNCLASSIFIED"}),
        })
        models.extend({
            "app": app.label,
            "name": model.__name__,
            "path": Path(inspect.getfile(model)).relative_to(root).as_posix(),
        } for model in sorted(app.get_models(), key=lambda item: item.__name__))
    return descriptions, models


def _tools(root):
    for name in sorted(item["function"]["name"] for item in registry.get_all_schemas()):
        tool = registry.get_tool(name)
        record = {
            "name": name,
            "path": Path(inspect.getfile(tool["func"])).relative_to(root).as_posix(),
            "mutating": tool["mutating"],
            "risk_level": tool["risk_level"].value,
        }
        if tool["requires_approval"]:
            record["requires_approval"] = True
        yield record


def _heading(path):
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return ""


def _skills(root):
    nested = ((path.parent.name, path) for path in _inventory(root, ".agents/skills", "SKILL.md"))
    legacy = ((path.stem, path) for path in _inventory(root, "skills", "*.md") if path.name != "README.md")
    for key, path in sorted([*nested, *legacy]):
        title = _heading(root / path).removeprefix("Skill: ")
        yield {"id": key, "path": path.as_posix(), "name": title or key}


def _decisions(root):
    for path in _inventory(root, "docs/decisions", "ADR-*.md"):
        key = "-".join(path.stem.split("-")[:2])
        title = _heading(root / path).partition(":")[2].strip()
        if not title:
            raise ValueError(f"{path.as_posix()} no tiene un título de ADR.")
        yield {"id": key, "path": path.as_posix(), "title": title}


def _forms(root, app_paths):
    for app_path in app_paths:
        for path in _inventory(root, app_path, "forms.py"):
            module = import_module(".".join(path.with_suffix("").parts))
            for name, cls in inspect.getmembers(module, inspect.isclass):
                if cls.__module__ == module.__name__ and issubclass(cls, BaseForm):
                    yield {"id": name, "path": path.as_posix()}


def _tests(root, app_paths, standalone):
    sources = []
    for folder in [*app_paths, "tests"]:
        for path in _inventory(root, folder, "*.py"):
            if path.name == "tests.py" or path.stem.startswith("test_") or "tests" in path.parts[1:-1]:
                sources.append(path)
    runners = _inventory(root, "tests/browser", "*.mjs") + _inventory(root, "tests/smoke", "*.py")
    results = {path.as_posix(): standalone.get(path.as_posix(), 1)
               for path in runners if not path.stem.startswith("_")}
    for path in sources:
        candidates = _read_tree(root / path).body
        definitions = [node for node in candidates if not isinstance(node, ast.ClassDef)]
        definitions.extend(node for cls in candidates if isinstance(cls, ast.ClassDef) for node in cls.body)
        count = sum(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
            for node in definitions
        )
        if count:
            results[path.as_posix()] = count
    return [{"path": path, "effective_test_count": count} for path, count in sorted(results.items())]


def _named_paths(root, entries):
    for name, path in sorted(entries.items()):
        candidate = root / path
        if not candidate.is_file() or not candidate.resolve().is_relative_to(root):
            raise ValueError(f"Ruta editorial inválida: {path}")
        yield {"id": name, "path": path}


def _roadmap(root):
    text = (root / "docs/roadmap/ROADMAP.md").read_text(encoding="utf-8")
    phase = re.search(r"^> \*\*Etapa Actual:\*\* \*\*([^*]+)\*\*", text, re.M)
    task = re.search(r"^> \*\*Siguiente tarea ejecutable:\*\* \*\*`(KC-\d{2}-T\d{2})`", text, re.M)
    if phase is None or task is None:
        raise ValueError("El roadmap debe indicar la etapa actual y la siguiente tarea ejecutable.")
    return {"current_phase": phase[1].replace("`", ""), "next_executable_task": task[1]}


def render_catalog(root):
    root = root.resolve()
    metadata = _read_json(root / METADATA_PATH)
    applications, models = _project_apps(root, metadata["applications"])
    app_paths = [record["path"] for record in applications]
    vendor_manifest = Path("static/vendor/manifest.json")
    vendor_libraries = _read_json(root / vendor_manifest)["libraries"]
    document_ids = metadata["documents"]
    documents = {
        document_ids.get(path.as_posix(), path.with_suffix("").as_posix()): path.as_posix()
        for path in _inventory(root, "docs", "*.md")
    }
    documents.update({name: path for path, name in document_ids.items() if not path.startswith("docs/")})
    commands = {
        name: f"{app.replace('.', '/')}/management/commands/{name}.py"
        for name, app in get_commands().items() if app.replace(".", "/") in app_paths
    }
    migrations = []
    templates = _inventory(root, "templates", "*.html")
    for path in app_paths:
        migrations.extend(file.as_posix() for file in _inventory(root, f"{path}/migrations", "[0-9]*.py"))
        templates.extend(_inventory(root, f"{path}/templates", "*.html"))
    result = {
        **{key: metadata[key] for key in ("project", "slogan", "version", "last_updated")},
        **_roadmap(root),
        "assets": {
            "apps": applications,
            "models": models,
            "services": list(_named_paths(root, metadata["services"])),
            "tools": list(_tools(root)),
            "skills": list(_skills(root)),
            "commands": list(_named_paths(root, commands)),
            "configurations": [{
                "id": f"django_{path.stem}", "path": path.as_posix(),
            } for path in _inventory(root, "config", "*.py") if not path.stem.startswith("_")],
            "vendor": {
                "manifest": vendor_manifest.as_posix(),
                "scripts": sorted(
                    (vendor_manifest.parent / filename).as_posix() for library in vendor_libraries
                    for filename in library["files"] if filename.endswith((".js", ".mjs"))
                ),
            },
            "forms": sorted(_forms(root, app_paths), key=lambda form: (form["id"], form["path"])),
            "branding": list(_named_paths(root, metadata["branding"])),
            "scripts": [path.as_posix() for path in _inventory(root, "static/js", "*.js")],
            "templates": sorted(path.as_posix() for path in templates),
            "migrations": sorted(migrations),
            "tests": _tests(root, app_paths, metadata["standalone_tests"]),
            "decisions": list(_decisions(root)),
            "documents": list(_named_paths(root, documents)),
        },
    }
    AssetCatalog.model_validate(result)
    return (json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def write_catalog(path, content):
    file = NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False)
    temporary = Path(file.name)
    try:
        with file:
            file.write(content)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
