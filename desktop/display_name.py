"""Local AirDrop display name shared with the unprivileged receiver."""

import os
import tempfile
from pathlib import Path

NAME_FILE = Path.home() / ".config/hytsidrop/receiver-name"
SYSTEM_FILE = Path("/etc/hytsidrop.conf")


def validated(text):
    name = text.strip(" ")
    if not name or len(name) > 63 or not name.isprintable():
        raise ValueError("Usa entre 1 y 63 caracteres visibles.")
    return name


def default():
    try:
        for line in SYSTEM_FILE.read_text(encoding="utf-8").splitlines():
            if line.startswith("RECEIVER_NAME="):
                return validated(line.partition("=")[2])
    except (OSError, ValueError):
        pass
    return "Hytsidrop"


def current():
    try:
        if NAME_FILE.is_file() and not NAME_FILE.is_symlink():
            with NAME_FILE.open("rb") as source:
                raw = source.read(256)
            if len(raw) < 256:
                return validated(raw.removesuffix(b"\n").decode("utf-8"))
    except (OSError, ValueError):
        pass
    return default()


def save(text):
    name = validated(text)
    NAME_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Replacement lets the receiver read either complete name during a save.
    pending = tempfile.NamedTemporaryFile(dir=NAME_FILE.parent, delete=False)
    try:
        with pending:
            pending.write(name.encode("utf-8") + b"\n")
        os.replace(pending.name, NAME_FILE)
    finally:
        Path(pending.name).unlink(missing_ok=True)
    return name


if __name__ == "__main__":
    import sys

    args = sys.argv[1:]
    try:
        if args == ["--current"]:
            print(current())
        elif len(args) == 2 and args[0] == "--check":
            validated(args[1])
        elif len(args) == 2 and args[0] == "--save":
            save(args[1])
        else:
            sys.exit("Uso: display_name.py --current | --check NOMBRE | --save NOMBRE")
    except (ValueError, OSError) as error:
        sys.exit(f"Nombre en AirDrop. {error}")
