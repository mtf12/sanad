# Write the law list and the law texts as JSON files, for the site on Vercel that holds them.

import json
import shutil
from pathlib import Path
from api.main import load_library
from api.routes import read_law
from config.settings import BASE_DIR, get_settings

PUBLIC_DIR = BASE_DIR / "website_laws" / "public"


# Write data as one small JSON file.
def write_json(path: Path, data: list | dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


# Write the list of the laws and the whole text of each one, into an empty folder.
def export_laws(library: dict, public_dir: Path) -> None:
    if not library["laws"]:
        raise RuntimeError("The library is empty, so nothing was written")
    shutil.rmtree(public_dir, ignore_errors=True)
    write_json(public_dir / "laws.json", library["laws"])
    for doc_id in library["by_id"]:
        write_json(public_dir / "laws" / f"{doc_id}.json", read_law(library, doc_id))


# Export the real library.
def main() -> None:
    settings = get_settings()
    library = load_library(settings.laws_data_dir, settings.stopped_laws_path)
    export_laws(library, PUBLIC_DIR)
    print(f"{len(library['laws'])} laws written in {PUBLIC_DIR}")


if __name__ == "__main__":
    main()
