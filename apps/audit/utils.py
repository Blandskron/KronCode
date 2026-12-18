import re


_REDACTED = "[REDACTED]"
_SECRET_FIELDS = {"password", "secret", "api_key", "apikey", "token"}
_PATTERNS = (
    (
        re.compile(r"-----BEGIN ((?:[A-Z0-9]+ )*PRIVATE KEY)-----.*?(?:-----END \1-----|\Z)", re.DOTALL),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (re.compile(r"(?<![a-z0-9+.-])([a-z0-9+.-]+://)[^\s/@<>\"']+:[^\s/@<>\"']*@", re.IGNORECASE), r"\1[REDACTED]@"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._~+/\-=]+", re.IGNORECASE), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?:gh[pousr]_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]{20,})"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"sk-(?:proj-|ant-)?[0-9A-Za-z_-]{16,}"), "[REDACTED_API_KEY]"),
    (re.compile(r"AIza[0-9A-Za-z_-]{35}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"hf_[0-9A-Za-z]{20,}"), "[REDACTED_HF_TOKEN]"),
    (
        re.compile(
            r"""(?<![\w-])(["']?(?:password|secret|api_key|apikey|token)["']?)\s*[:=]\s*"""
            r"""(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')""",
            re.IGNORECASE,
        ),
        r"\1=[REDACTED]",
    ),
)


def redact_secrets(text: str) -> str:
    text = str(text)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_tool_args(value):
    """Return a redacted copy of JSON data for storage checks or display."""
    if isinstance(value, dict):
        return {
            redact_secrets(key): _REDACTED if key.casefold() in _SECRET_FIELDS else redact_tool_args(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_tool_args(item) for item in value]
    if isinstance(value, str):
        return redact_secrets(value)
    return value
