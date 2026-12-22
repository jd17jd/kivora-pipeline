#!/usr/bin/env python3
"""
PreToolUse hook: bloquea escrituras sobre data/inbox/ y deliveries/.
Sale con código 2 si el tool call intenta escribir en esos directorios.
"""
import json
import os
import re
import sys

PROTECTED = ("data/inbox/", "deliveries/")

_WRITE_RE = re.compile(
    r'(?:^|[\s;|&])(?:cp|mv|touch|mkdir|rm|tee)\s|(?:>|>>)\s*\S',
    re.MULTILINE,
)


def is_protected(path: str) -> bool:
    norm = os.path.normpath(path)
    for p in PROTECTED:
        guarded = os.path.normpath(p)
        if norm == guarded or norm.startswith(guarded + os.sep):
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

    if tool in ("Edit", "Write", "NotebookEdit"):
        path = inp.get("file_path") or inp.get("path", "")
        if path and is_protected(path):
            block(
                f"'{path}' cae bajo un directorio protegido "
                f"({', '.join(PROTECTED)}). El enunciado prohíbe modificar estas rutas."
            )

    elif tool == "Bash":
        command = inp.get("command", "")
        for protected in PROTECTED:
            if protected in command or ("./" + protected) in command:
                if _WRITE_RE.search(command) or ">" in command:
                    block(
                        f"El comando intenta escribir en '{protected}'. "
                        "El enunciado prohíbe modificar estas rutas."
                    )

    sys.exit(0)


if __name__ == "__main__":
    main()
