"""Procesa la cola compartida: evaluaciones y, con EVALS_TOKEN_SEED, regresiones
pedidas por la API. --drain termina cuando no queda nada disponible."""
import argparse
import time
from .regression import runner_from_env
from .store import database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drain",action="store_true")
    # Una regresión ejecuta conversaciones reales y tarda minutos: con --only se
    # separa en otro proceso para que la puntuación de producción no espere.
    parser.add_argument("--only",choices=("jobs","regressions"))
    args = parser.parse_args()
    store = database()
    regress = runner_from_env(store) if args.only != "jobs" else None
    while True:
        worked = store.work_one() if args.only != "regressions" else False
        if regress is not None:
            worked = regress() or worked
        if not worked:
            if args.drain:
                return
            time.sleep(0.5)


if __name__ == "__main__":
    main()
