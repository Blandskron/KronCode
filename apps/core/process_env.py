import os
from pathlib import Path


def clean_subprocess_env():
    allowed = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL")
    env = {name: os.environ[name] for name in allowed if name in os.environ}
    path_entries = [entry for entry in env.get("PATH", "").split(os.pathsep) if Path(entry).is_absolute()]
    env["PATH"] = os.pathsep.join(path_entries)
    return env
