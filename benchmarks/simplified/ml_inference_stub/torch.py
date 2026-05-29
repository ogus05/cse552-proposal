from pathlib import Path


def load(path):
    with open(Path(__file__).parent / path, "rb") as handle:
        return handle.read()
