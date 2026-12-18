"""Datos de contexto compartidos por la vista previa, el chat y el primer paso del agente."""

from pydantic import BaseModel, ConfigDict, Field, StrictBool

from .assembler import ActiveSelection


class SelectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=512)
    text: str = Field(default="", max_length=120_000)
    start_line: int = Field(default=1, ge=1, le=5_000_000)
    end_line: int = Field(default=1, ge=1, le=5_000_000)


class ContextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(default="", max_length=12_000)
    role: str = Field(default="chat", pattern="^(chat|agent)$")
    active_file: str | None = Field(default=None, max_length=512)
    selection: SelectionInput | None = None
    recent_errors: list[str] = Field(default_factory=list, max_length=20)
    approved_sensitive_paths: list[str] = Field(default_factory=list, max_length=20)
    allow_remote_sensitive_override: StrictBool = False
    effective_n_ctx: int | None = Field(default=None, ge=512, le=2_000_000)
    reserved_output_tokens: int | None = Field(default=None, ge=64, le=128_000)

    def assembly_options(self):
        sel = self.selection
        return {
            "active_file": self.active_file,
            "selection": ActiveSelection(
                rel_path=sel.path, text=sel.text, start_line=sel.start_line,
                end_line=max(sel.start_line, sel.end_line),
            ) if sel and sel.text else None,
            "recent_errors": self.recent_errors,
            "approved_sensitive_paths": self.approved_sensitive_paths,
            "allow_remote_sensitive_override": self.allow_remote_sensitive_override,
        }
