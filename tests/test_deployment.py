# Check that the deployment files carry everything the server needs and no secrets or data.

import ast
from pathlib import Path

from config.settings import BASE_DIR

# The module the server starts from.
SERVER_MODULE = "api.main"


# Find the file of a module of this project, or None for a library.
def find_module_file(module_name: str) -> Path | None:
    path = BASE_DIR.joinpath(*module_name.split("."))
    candidates = [path.with_suffix(".py"), path / "__init__.py"]
    return next((candidate for candidate in candidates if candidate.is_file()), None)


# List every module name a file imports, also inside its functions.
def list_imports(module_file: Path) -> list[str]:
    names = []
    for node in ast.walk(ast.parse(module_file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names += [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
    return names


# Follow the imports from the server and give the top folders of the project that it needs.
def find_imported_packages(start_module: str) -> set[str]:
    waiting, seen, packages = [start_module], set(), set()
    while waiting:
        module_name = waiting.pop()
        module_file = find_module_file(module_name)
        if module_name in seen or module_file is None:
            continue
        seen.add(module_name)
        packages.add(module_name.split(".")[0])
        waiting += list_imports(module_file)
    return packages


# Give the folders that the Dockerfile copies into the image.
def read_copied_folders() -> set[str]:
    lines = (BASE_DIR / "Dockerfile").read_text(encoding="utf-8").splitlines()
    return {line.split()[1] for line in lines if line.startswith("COPY ")}


# Every package the server imports, and the pages and assets, are in the image.
def test_dockerfile_copies_everything_the_server_imports() -> None:
    packages = find_imported_packages(SERVER_MODULE)
    copied = read_copied_folders()

    assert {"agent", "api", "retrieval", "ingestion", "database"} <= packages
    assert packages <= copied
    assert {"ui/pages", "ui/assets", "pyproject.toml"} <= copied


# The secrets and the law data never reach the image build.
def test_dockerignore_holds_secrets_and_data() -> None:
    ignored = (BASE_DIR / ".dockerignore").read_text(encoding="utf-8").splitlines()

    assert {".env", ".env.*", "data/"} <= set(ignored)
