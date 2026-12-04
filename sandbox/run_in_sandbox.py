# sandbox/run_in_sandbox.py
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Optional

from sandbox.libraries import (
    AVAILABLE_LIBRARIES,
    available_libraries_prompt,
    find_missing_imports,
)

IMAGE_NAME = "datamind-sandbox"
TIMEOUT_SECONDS = int(os.getenv("SANDBOX_TIMEOUT_SECONDS") or 30)
MEMORY_LIMIT = os.getenv("SANDBOX_MEMORY_LIMIT") or "512m"
ALLOW_PIP = os.getenv("SANDBOX_ALLOW_PIP", "").lower() == "true"

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".svg"}
_MAX_ARTIFACTS = 10
_MAX_ARTIFACT_BYTES = 5 * 1024 * 1024


def _result(stdout="", stderr="", returncode=0, error_code=None, artifacts=None,
            start=None, name=""):
    return {
        "stdout": stdout,
        "stderr": stderr,
        "returncode": returncode,
        "error_code": error_code,
        "artifacts": artifacts or [],
        "duration_ms": int((time.monotonic() - start) * 1000) if start else 0,
        "container_name": name,
    }


def _collect_artifacts(tmp_path: Path, input_name: Optional[str], artifacts_dir) -> list[str]:
    """Copie les images générées vers artifacts_dir (max 10 fichiers, 5 Mo chacun)."""
    if not artifacts_dir:
        return []
    dest = Path(artifacts_dir)
    dest.mkdir(parents=True, exist_ok=True)
    copies: list[str] = []
    for f in sorted(tmp_path.rglob("*")):
        if len(copies) >= _MAX_ARTIFACTS:
            break
        if not f.is_file() or f.suffix.lower() not in _IMAGE_EXTS:
            continue
        if input_name and f.name == input_name:
            continue
        try:
            if f.stat().st_size > _MAX_ARTIFACT_BYTES:
                continue
            nom = re.sub(r"[^\w.-]", "_", f.name)
            shutil.copy(f, dest / nom)
            copies.append(nom)
        except OSError:
            continue
    return copies


def run_in_sandbox(code: str, input_file_path: Optional[str] = None, *,
                   artifacts_dir=None, job_id: Optional[str] = None,
                   timeout: Optional[int] = None) -> dict:
    """Écrit `code` dans un fichier temporaire, copie éventuellement le fichier
    de données à côté, exécute le tout dans un conteneur Docker (timeout, mémoire,
    pids et CPU limités, réseau coupé) et retourne stdout/stderr/returncode,
    un error_code éventuel et les images générées (copiées dans artifacts_dir)."""
    start = time.monotonic()
    timeout_s = timeout or TIMEOUT_SECONDS
    name = f"datamind-{(job_id or 'adhoc')[:8]}-{uuid.uuid4().hex[:8]}"

    # Pré-contrôle : imports non disponibles dans l'image
    missing = find_missing_imports(code)
    if missing:
        if not ALLOW_PIP:
            stderr = "\n".join(f"ModuleNotFoundError: No module named '{m}'" for m in missing)
            stderr += "\n" + available_libraries_prompt()
            return _result(stderr=stderr, returncode=1, error_code="MISSING_MODULE",
                           start=start, name=name)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        (tmp_path / "script.py").write_text(code, encoding="utf-8")

        input_name = None
        if input_file_path:
            src = Path(input_file_path)
            if src.exists():
                shutil.copy(src, tmp_path / src.name)
                input_name = src.name

        cmd = [
            "docker", "run",
            "--name", name,
            "--label", "datamind=sandbox",
            "--memory", MEMORY_LIMIT,
            "--memory-swap", MEMORY_LIMIT,  # empêche l'usage de swap au-delà de la limite
            "--pids-limit", "256",
            "--cpus", "1",
        ]
        if not (missing and ALLOW_PIP):
            cmd += ["--network", "none"]
        cmd += [
            "-e", "PYTHONIOENCODING=utf-8",  # force stdout/stderr en UTF-8 dans le conteneur,
                                             # indépendamment de la locale de l'image
            "-e", "MPLBACKEND=Agg",
            "-v", f"{tmp_path}:/workspace",
            "-w", "/workspace",
            IMAGE_NAME,
        ]
        if missing and ALLOW_PIP:
            pip_names = " ".join(AVAILABLE_LIBRARIES.get(m, m) for m in missing)
            cmd += ["sh", "-c", f"pip install --quiet {pip_names} && python script.py"]
        else:
            cmd += ["python", "script.py"]

        try:
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=timeout_s,
                )
            except subprocess.TimeoutExpired:
                try:
                    subprocess.run(["docker", "kill", name], capture_output=True,
                                   timeout=10)
                except Exception:
                    pass
                return _result(
                    stderr=f"Le script a dépassé le timeout de {timeout_s} secondes et a été arrêté.",
                    returncode=-1, error_code="TIMEOUT", start=start, name=name,
                )
            except FileNotFoundError:
                return _result(
                    stderr="Docker est introuvable : la CLI docker n'est pas installée ou pas dans le PATH.",
                    returncode=-1, error_code="DOCKER_UNAVAILABLE", start=start, name=name,
                )

            stdout, stderr, rc = proc.stdout or "", proc.stderr or "", proc.returncode
            error_code = None

            if rc == 125:
                low = stderr.lower()
                if "unable to find image" in low or "no such image" in low:
                    error_code = "IMAGE_MISSING"
                elif "cannot connect" in low or "error during connect" in low:
                    error_code = "DOCKER_UNAVAILABLE"
            else:
                oom = rc == 137
                if not oom:
                    try:
                        insp = subprocess.run(
                            ["docker", "inspect", "-f", "{{.State.OOMKilled}}", name],
                            capture_output=True, text=True, timeout=10,
                        )
                        oom = (insp.stdout or "").strip().lower() == "true"
                    except Exception:
                        oom = False
                if oom:
                    error_code = "OOM"
                    stderr += (f"\nLe script a dépassé la limite mémoire de {MEMORY_LIMIT} "
                               "et a été tué (OOM).")
                elif "ModuleNotFoundError" in stderr:
                    error_code = "MISSING_MODULE"
                    stderr += "\n" + available_libraries_prompt()

            artifacts = _collect_artifacts(tmp_path, input_name, artifacts_dir)
            return _result(stdout, stderr, rc, error_code, artifacts, start, name)
        finally:
            try:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=15)
            except Exception:
                pass
