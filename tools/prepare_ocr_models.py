"""Download the two official PP-OCRv6 small inference models before serving requests."""

import argparse
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen


BASE = "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0"
FILES = {"inference.json", "inference.pdiparams", "inference.yml"}


def prepare(root: Path, name: str) -> None:
    target = root / name
    if all((target / file).is_file() for file in FILES):
        print(f"{name} already present")
        return
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as tmp:
        staged = Path(tmp) / name
        staged.mkdir()
        with urlopen(f"{BASE}/{name}_infer.tar", timeout=60) as source:
            with tarfile.open(fileobj=source, mode="r|*") as archive:
                for member in archive:
                    filename = Path(member.name).name
                    if filename in FILES and member.isfile() and 0 < member.size <= 128 * 1024**2:
                        with archive.extractfile(member) as data, (staged / filename).open("xb") as out:
                            shutil.copyfileobj(data, out)
        if not all((staged / file).is_file() for file in FILES):
            raise ValueError(f"Incomplete inference model: {name}")
        staged.rename(target)
    print(f"Prepared {target}")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--root", type=Path, default=Path(".ocr-models"))
    root = args.parse_args().root
    for model in ("PP-OCRv6_small_det", "PP-OCRv6_small_rec"):
        prepare(root, model)
