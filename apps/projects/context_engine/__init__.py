"""Context Engine de KronCode (`ADR-0009`): escaneo seguro, `PrivacyGuard` y perfilado de proyectos."""

from .project_analyzer import (
    CodeConventions,
    LanguageStat,
    PrivacyBlockedItem,
    PrivacyReport,
    WorkspaceProfile,
    analyze_workspace,
    build_profile_from_scan,
)
from .scanner import (
    ALWAYS_EXCLUDED_DIRS,
    MAX_INDEX_FILE_BYTES,
    MAX_SCAN_FILES,
    ExcludedFile,
    PrivacyDecision,
    PrivacyGuard,
    ScanResult,
    ScanStats,
    ScannedFile,
    WorkspaceScanner,
    detect_language,
    shannon_entropy,
)

__all__ = [
    "ALWAYS_EXCLUDED_DIRS",
    "MAX_INDEX_FILE_BYTES",
    "MAX_SCAN_FILES",
    "CodeConventions",
    "ExcludedFile",
    "LanguageStat",
    "PrivacyBlockedItem",
    "PrivacyDecision",
    "PrivacyGuard",
    "PrivacyReport",
    "ScanResult",
    "ScanStats",
    "ScannedFile",
    "WorkspaceProfile",
    "WorkspaceScanner",
    "analyze_workspace",
    "build_profile_from_scan",
    "detect_language",
    "shannon_entropy",
]
