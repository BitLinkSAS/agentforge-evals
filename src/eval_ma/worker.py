"""Procesa la cola compartida. --drain termina cuando no quedan trabajos disponibles."""
import argparse
import time
from .store import database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drain",action="store_true")
    drain = parser.parse_args().drain
    store = database()
    while True:
        if not store.work_one():
            if drain:
                return
            time.sleep(0.5)


if __name__ == "__main__":
    main()
