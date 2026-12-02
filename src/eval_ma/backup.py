"""Copia coherente del archivo SQLite en uso. El destino debe ser un archivo nuevo."""
import argparse
import os
from pathlib import Path
import sqlite3
from uuid import uuid4
from contextlib import closing


def backup(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    destination = destination.absolute()
    if destination.exists():
        raise FileExistsError(destination)
    temporary = destination.with_name("." + uuid4().hex + ".partial")
    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(temporary)) as copy:
                original.backup(copy, pages=256, sleep=0.05)
                if copy.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("La copia no superó la comprobación de integridad")
                if copy.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    raise ValueError("La copia contiene relaciones inválidas")
                # Produce un archivo autónomo que puede abrirse en otro directorio.
                copy.execute("PRAGMA journal_mode=DELETE")
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    backup(args.source, args.destination)


if __name__ == "__main__":
    main()
