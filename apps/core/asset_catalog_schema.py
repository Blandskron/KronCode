from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


def relative_path(path):
    if {"..", "."}.intersection(path.split("/")):
        raise ValueError("La ruta debe estar normalizada respecto de la raíz del repositorio.")
    return path


RepoPath = Annotated[str, StringConstraints(pattern=r"^[^/\\:]+(?:/[^/\\:]+)*$"), AfterValidator(relative_path)]
TaskId = Annotated[str, StringConstraints(pattern=r"^KC-\d{2}-T\d{2}$")]


class CatalogRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class FileRecord(CatalogRecord):
    path: RepoPath


class NamedAsset(FileRecord):
    id: str


class AppAsset(NamedAsset):
    status: str
    roadmap_action: str


class ModelAsset(FileRecord):
    app: str
    name: str


class ToolAsset(FileRecord):
    name: str
    mutating: bool
    risk_level: str = Field(pattern=r"^R[0-5]$")
    requires_approval: bool | None = None


class SkillAsset(NamedAsset):
    name: str


class DecisionAsset(NamedAsset):
    title: str


class TestAsset(FileRecord):
    effective_test_count: int = Field(ge=0)


class VendorAssets(CatalogRecord):
    manifest: RepoPath
    scripts: list[RepoPath]


class Assets(CatalogRecord):
    apps: list[AppAsset]
    models: list[ModelAsset]
    services: list[NamedAsset]
    tools: list[ToolAsset]
    skills: list[SkillAsset]
    commands: list[NamedAsset]
    configurations: list[NamedAsset]
    vendor: VendorAssets
    forms: list[NamedAsset]
    branding: list[NamedAsset]
    scripts: list[RepoPath]
    templates: list[RepoPath]
    migrations: list[RepoPath]
    tests: list[TestAsset]
    decisions: list[DecisionAsset]
    documents: list[NamedAsset]


class AssetCatalog(CatalogRecord):
    project: str
    slogan: str
    version: str
    current_phase: str
    next_executable_task: TaskId
    last_updated: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
    assets: Assets
