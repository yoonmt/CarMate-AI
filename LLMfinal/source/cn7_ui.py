"""Connect the localhost UI to the existing, guarded CN7 research runner."""
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from uuid import uuid4

PROFILE = "CN7-2025-1"
TITLE = "2025 아반떼 CN7 한국 내수 가솔린 1.6 IVT"
MODEL_FILENAME = "qwen2.5-1.5b-instruct-q4_k_m.gguf"
CALL_LOCK = Lock()
# Send the question over stdin so it stays out of process arguments.
ENTRY = "import runpy,sys; p=sys.argv.pop(1); sys.path.insert(0,p.rsplit('/',1)[0]); sys.argv[0]=p; sys.argv.extend(['--question',sys.stdin.read()]); runpy.run_path(p,run_name='__main__')"


def assets():
    root = os.environ.get("CARMATE_CN7_RESEARCH_WORKSPACE")
    if not root:
        return {}
    workspace = Path(root).resolve()
    home = Path.home()
    private = home / "AppData/Local/CarMateResearch"
    baseline = private / "CN7_TFIDF_Independent"
    roles = sorted(workspace.glob("Phase 6-E-1B-6C-2*"))
    return {
        "script": workspace / "Integrated_Development/CN7_RAG_LLM_Integration/run_local.py",
        "index": baseline / "derived/index.json",
        "pdf": baseline / "input/CN7_2025_ko_KR.pdf",
        "runner": home / "Documents/Codex/CarMate-Phase4-12/local/llama/llama-completion.exe",
        "models": private / "Phase6E1B4/Phase6E1B6B/models",
        "roles": roles[0] if roles else workspace / "missing-roles",
        "private": private,
    }


def ready(paths):
    return (bool(paths)
            and all(paths[key].is_file() for key in ("script","index","pdf","runner"))
            and all(paths[key].is_dir() for key in ("models","roles","private"))
            and (paths["models"]/MODEL_FILENAME).is_file())


def memory_hold(result):
    return any(event.get("model_status") in {"BLOCKED_PREFLIGHT", "LOW_RAM_OBSERVED"}
               for event in result.get("diagnostics", ()))


def answer(paths, profile, question):
    if profile != PROFILE or not ready(paths) or not 2 <= len(question.strip()) <= 300:
        return None
    with CALL_LOCK:
        command = [sys.executable, "-B", "-X", "utf8", "-c", ENTRY, paths["script"].as_posix()]
        for key in ("index", "pdf", "runner", "models", "roles"):
            command.extend((f"--{key}", str(paths[key])))
        command.extend(("--private-run", str(paths["private"] / f"CN7_UI_{uuid4().hex}")))
        try:
            completed = subprocess.run(command, input=question, capture_output=True,
                                       encoding="utf-8", check=True, timeout=150)
            return json.loads(completed.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None

