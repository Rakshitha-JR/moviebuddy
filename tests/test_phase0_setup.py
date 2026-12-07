"""Phase 0 setup verification tests."""

import importlib.metadata
import pathlib
import sys


ROOT_DIR = pathlib.Path(__file__).resolve().parent.parent


def test_python_version_311() -> None:
    assert sys.version_info[:2] == (3, 11), f"Expected Python 3.11, got {sys.version}"


def test_project_structure_and_files_exist() -> None:
    expected = [
        ROOT_DIR / "requirements.txt",
        ROOT_DIR / ".gitignore",
        ROOT_DIR / ".env.example",
        ROOT_DIR / ".env",
        ROOT_DIR / "src" / "__init__.py",
        ROOT_DIR / "src" / "ingestion" / "__init__.py",
        ROOT_DIR / "src" / "app" / "__init__.py",
        ROOT_DIR / "src" / "app" / "static",
        ROOT_DIR / "data" / "processed",
        ROOT_DIR / "data" / "movie_buddy_starter_3000.xlsx",
    ]
    for path in expected:
        assert path.exists(), f"Missing expected path: {path}"


def test_gitignore_hides_env() -> None:
    gitignore_lines = {
        line.strip()
        for line in (ROOT_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    }
    assert ".env" in gitignore_lines
    assert ".venv/" in gitignore_lines


def test_required_packages_installed_and_restricted_absent() -> None:
    for pkg in ("fastapi", "uvicorn", "fastembed", "chromadb", "groq", "dotenv", "pydantic"):
        __import__(pkg)

    installed = {dist.metadata["Name"].lower() for dist in importlib.metadata.distributions()}
    assert "torch" not in installed, "PyTorch must not be installed"
    assert "sentence-transformers" not in installed, "Sentence Transformers must not be installed"
