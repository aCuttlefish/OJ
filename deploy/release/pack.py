"""Reproducible OJ course release. No local credentials or private configuration."""
import hashlib
import io
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]
REVISION = "d3c758d2ead995197b43a67e885e399c7384cd46"
NAME = "oj-" + REVISION[:8] + ".tar"
EXPECTED = "62d80f96b99e00a894096afa8bbb243c874d6fbbb1dd45033b4e0026d96401d2"


def package(destination):
    members = list((ROOT / "deploy").glob("docker-compose.*.yml"))
    for folder in ("frontend", "services", "deploy/sql", "deploy/nginx", "deploy/prometheus"):
        for path in (ROOT / folder).rglob("*"):
            rel = path.relative_to(ROOT)
            if set(rel.parts).intersection(("__pycache__", "node_modules", ".venv", "venv", "dist", ".git", ".idea", ".vscode", ".pytest_cache")):
                continue
            if path.name in ("Dockerfile", ".dockerignore", "go.mod", "go.sum", "requirements.txt") or path.suffix in {
                ".go", ".vue", ".html", ".js", ".css", ".py", ".sh", ".json", ".sql", ".conf", ".yml"
            }:
                members.append(path)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for path in sorted(members, key=lambda x: x.relative_to(ROOT).as_posix()):
            if path.is_symlink() or not path.is_file() or ROOT not in path.resolve().parents:
                raise ValueError("Invalid source path")
            item = tarfile.TarInfo(path.relative_to(ROOT).as_posix())
            item.mode = 0o755 if path.suffix == ".sh" else 0o644
            data = path.read_bytes().replace(b"\r\n", b"\n")
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    digest = hashlib.sha256(buf.getvalue()).hexdigest()
    if digest != EXPECTED:
        raise ValueError("Unexpected source digest. Extract a clean copy of the course repository.")
    destination = Path(destination)
    destination.write_bytes(buf.getvalue())
    print("aCuttlefish/OJ   source", REVISION)
    print("Archive:", destination.name, "  files:", len(members), "  bytes:", buf.tell())
    for path in sorted(p.relative_to(ROOT).as_posix() for p in members if p.name == "Dockerfile" or p.name.startswith("docker-compose.")):
        print("  " + path)
    print("SHA256:", digest)


if __name__ == "__main__":
    package(NAME)
