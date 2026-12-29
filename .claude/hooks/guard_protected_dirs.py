#!/usr/bin/env python3
"""
PreToolUse hook: bloquea escrituras sobre data/inbox/ y deliveries/.
Sale con código 2 si el tool call intenta escribir en esos directorios.

Cubre Edit/Write/NotebookEdit (rutas relativas o absolutas), Bash y PowerShell.
En las shells busca texto, no interpreta el comando: una ruta construida con
variables o dentro de un script se le escapa.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent  # repo root
PROTECTED = ("data/inbox", "deliveries")

# `data/inbox` o `deliveries` como ruta: con / o \, relativa o absoluta, con o sin barra final.
_PROTECTED_RE = re.compile(
    r"(?<![\w-])(?:data[\\/]+(?:\.[\\/]+)*inbox|deliveries)(?![\w-])", re.IGNORECASE
)

_BASH_WRITE_RE = re.compile(
    r"(?:^|[\s;|&(/])(?:cp|mv|touch|mkdir|rm|rmdir|tee|ln|dd|rsync|install|truncate|unlink|chmod)\s"
    r"|(?:^|[\s;|&(/])(?:sed|perl)\s(?:[^;|&]*\s)?(?:-[a-zA-Z]*i|--in-place)"
    r"|(?:^|[\s;|&(])git\s+(?:checkout|restore|clean|rm|mv)\s"
    r"|(?:^|[\s;|&(/])find\s[^;|&]*-delete"
    r"|>",
    re.MULTILINE,
)

_POWERSHELL_WRITE_RE = re.compile(
    r"(?<![\w-])(?:(?:Set|Add|Clear)-(?:Content|Item|ItemProperty)|Out-File|Tee-Object|Export-\w+"
    r"|(?:New|Remove|Copy|Move|Rename)-Item"
    r"|sc|ac|clc|ni|ri|rd|rm|rmdir|del|erase|cp|cpi|copy|mv|mi|move|ren|rni|md|mkdir|tee)(?![\w-])"
    r"|(?:Write|Append)All\w+|::(?:Delete|Move|Copy|Create)"
    r"|>",
    re.IGNORECASE,
)

_WRITE_RE = {"Bash": _BASH_WRITE_RE, "PowerShell": _POWERSHELL_WRITE_RE}


def is_protected(path: str, cwd: str = "") -> bool:
    """True si `path` cae en un directorio protegido, una vez resuelta a absoluta."""
    full = os.path.join(cwd or str(ROOT), os.path.expanduser(path.replace("\\", "/")))
    # realpath resuelve `..` y enlaces simbólicos; casefold, porque macOS y Windows
    # no distinguen mayúsculas en las rutas.
    target = os.path.realpath(full).casefold()
    for p in PROTECTED:
        guarded = os.path.realpath(ROOT / p).casefold()
        if target == guarded or target.startswith(guarded + os.sep):
            return True
    return False


def block(reason: str) -> None:
    print(f"BLOQUEADO: {reason}", file=sys.stderr)
    sys.exit(2)


def main() -> None:
    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    tool = event.get("tool_name", "")
    inp = event.get("tool_input", {})
    cwd = event.get("cwd", "")

    if tool in ("Edit", "Write", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("notebook_path") or inp.get("path", "")
        if path and is_protected(path, cwd):
            block(
                f"'{path}' cae bajo un directorio protegido "
                f"({', '.join(PROTECTED)}). El enunciado prohíbe modificar estas rutas."
            )

    elif tool in _WRITE_RE:
        command = inp.get("command", "")
        touches = _PROTECTED_RE.search(command) or (cwd and is_protected(cwd))
        if touches and _WRITE_RE[tool].search(command):
            block(
                f"El comando de {tool} intenta escribir en un directorio protegido "
                f"({', '.join(PROTECTED)}). El enunciado prohíbe modificar estas rutas."
            )

    sys.exit(0)


if __name__ == "__main__":
    main()
