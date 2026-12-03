"""Builds a standalone, repo-free Google Colab notebook for running MatchOps sync."""

from __future__ import annotations

import argparse
import ast
import base64
import io
import json
import textwrap
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT_PATH = PROJECT_ROOT / "scripts" / "colab_sync.ipynb"

_ENTRYPOINTS = (
    "scripts/sync.py",
    "engine/pipelines/startup_check_pipeline.py",
)
_EXCLUDED_PREFIXES = ("backend/", "engine/grpc/", "engine/protos/")


def _is_excluded_rel_path(rel_posix: str) -> bool:
    return (
        "__pycache__" in rel_posix.split("/")
        or rel_posix.startswith(_EXCLUDED_PREFIXES)
    )


def collect_sync_source_files(project_root: Path) -> list[Path]:
    """Traces AST imports from sync entrypoints and returns sorted relative source paths."""
    seen: set[str] = set()
    queue: list[str] = list(_ENTRYPOINTS)

    while queue:
        rel_posix = queue.pop(0)
        if rel_posix in seen or _is_excluded_rel_path(rel_posix):
            continue
        abs_path = project_root / rel_posix
        if not abs_path.is_file():
            continue

        seen.add(rel_posix)
        parts = Path(rel_posix).parts
        for idx in range(1, len(parts)):
            pkg_init = "/".join((*parts[:idx], "__init__.py"))
            if not _is_excluded_rel_path(pkg_init) and (project_root / pkg_init).is_file():
                queue.append(pkg_init)

        tree = ast.parse(abs_path.read_text(encoding="utf-8"), filename=rel_posix)
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]

            for mod in modules:
                if not (mod == "engine" or mod.startswith("engine.") or mod == "scripts" or mod.startswith("scripts.")):
                    continue
                mod_parts = mod.split(".")
                for candidate in (
                    "/".join(mod_parts) + ".py",
                    "/".join((*mod_parts, "__init__.py")),
                ):
                    if not _is_excluded_rel_path(candidate) and (project_root / candidate).is_file():
                        queue.append(candidate)

    return [Path(p) for p in sorted(seen)]


def encode_source_bundle(project_root: Path, rel_paths: list[Path]) -> tuple[str, int, int]:
    """Compresses source files into a deterministic base64-encoded zip string."""
    buf = io.BytesIO()
    raw_bytes = 0
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel_path in rel_paths:
            data = (project_root / rel_path).read_bytes()
            raw_bytes += len(data)
            info = zipfile.ZipInfo(filename=rel_path.as_posix(), date_time=(2025, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)

    b64_raw = base64.b64encode(buf.getvalue()).decode("ascii")
    wrapped = "\n".join(textwrap.wrap(b64_raw, width=100))
    return wrapped, len(rel_paths), raw_bytes


def _make_markdown_cell(text: str) -> dict:
    lines = [line + "\n" for line in textwrap.dedent(text).strip().splitlines()]
    if lines:
        lines[-1] = lines[-1].rstrip("\n")
    return {
        "cell_type": "markdown",
        "metadata": {},
        "source": lines,
    }


def _make_code_cell(code: str) -> dict:
    lines = [line + "\n" for line in textwrap.dedent(code).strip().splitlines()]
    if lines:
        lines[-1] = lines[-1].rstrip("\n")
    return {
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": lines,
    }


def build_notebook_cells(b64_payload: str, file_count: int, raw_bytes_size: int) -> list[dict]:
    """Constructs all Markdown and Python cells for the standalone Colab sync notebook."""
    kb_uncompressed = raw_bytes_size / 1024.0
    kb_encoded = len(b64_payload.encode("ascii")) / 1024.0

    intro_md = f"""
    # SKU MatchOps — Standalone Colab Sync (`--cache`, `--arcface`, `--qdrant`)

    Generates all offline ML caches (`data/cache/`), ArcFace INT8 basic-type models (`data/models/arcface/`),
    and native Qdrant vector collections (`data/qdrant/`) **without cloning the Git repository**.

    - **Embedded runtime payload:** `{file_count}` verified source files (`{kb_uncompressed:.1f} KB` raw, `{kb_encoded:.1f} KB` compressed).
    - **Recommended Colab runtime:** `Runtime -> Change runtime type -> T4 GPU` (or L4 / A100).
    - **FP32 GPU Embedding -> Local INT8 Search:** Leaving `USE_GPU_FP32_EMBEDDING = True` computes L2-normalized dense embeddings on Colab's CUDA GPU (10–30x faster than CPU INT8) while keeping the exact same vector space used by your local `model_int8.onnx` queries, and ArcFace still exports to `*_int8.onnx` for fast local CPU inference.
    - **Google Sheet ID:** Store `GOOGLE_SHEET_ID` in Colab **Secrets** (key icon in the left sidebar) or paste it into **Cell 1**.
    """

    cell_1_config = """
    # @title 1. Configuration { display-mode: "form" }
    import torch

    GOOGLE_SHEET_ID = ""  # @param {type:"string"}
    DOMAINS = "all"  # @param ["all", "market", "food"]
    EMBEDDING_MODEL = "BAAI/bge-m3"  # @param {type:"string"}
    EMBEDDING_POOLING = "auto"  # @param ["auto", "cls", "mean", "last_token"]
    RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"  # @param {type:"string"}
    FOOD_BASIC_TYPE_MODEL = "arcface"  # @param ["arcface", "logreg"]
    MARKET_BASIC_TYPE_MODEL = "arcface"  # @param ["arcface", "logreg"]
    ARCFACE_EPOCHS = 25  # @param {type:"integer"}
    USE_GPU_FP32_EMBEDDING = True  # @param {type:"boolean"}
    USE_GPU_FOR_LOGREG = True  # @param {type:"boolean"}
    USE_GPU_FOR_GLINER = True  # @param {type:"boolean"}
    ONNX_BATCH_SIZE = 128  # @param {type:"integer"}
    PACKAGE_BASE_MODELS = False  # @param {type:"boolean"}
    QDRANT_VERSION = "latest"  # @param {type:"string"}
    USE_SAMPLE_EXCEL = False  # @param {type:"boolean"}
    EXPORT_TO_GOOGLE_DRIVE = True  # @param {type:"boolean"}
    DRIVE_OUTPUT_DIR = "/content/drive/MyDrive/sku-matchops"  # @param {type:"string"}
    TRIGGER_BROWSER_DOWNLOAD = False  # @param {type:"boolean"}

    GOOGLE_SHEET_ID = GOOGLE_SHEET_ID.strip()
    if not GOOGLE_SHEET_ID and not USE_SAMPLE_EXCEL:
        try:
            from google.colab import userdata

            GOOGLE_SHEET_ID = (userdata.get("GOOGLE_SHEET_ID") or "").strip()
        except Exception:
            pass

    if not GOOGLE_SHEET_ID and not USE_SAMPLE_EXCEL:
        raise ValueError(
            "GOOGLE_SHEET_ID is required unless USE_SAMPLE_EXCEL=True. "
            "Paste it in Cell 1 or add GOOGLE_SHEET_ID to Colab Secrets."
        )

    CUDA_AVAILABLE = torch.cuda.is_available()
    EFFECTIVE_USE_GPU_FP32 = bool(USE_GPU_FP32_EMBEDDING and CUDA_AVAILABLE)
    EFFECTIVE_BATCH_SIZE = (
        max(1, int(ONNX_BATCH_SIZE))
        if EFFECTIVE_USE_GPU_FP32
        else min(max(1, int(ONNX_BATCH_SIZE)), 32)
    )
    GPU_NAME = torch.cuda.get_device_name(0) if CUDA_AVAILABLE else "None (CPU runtime)"

    print("=" * 60)
    print("SKU MatchOps Colab Sync Configuration")
    print("=" * 60)
    print(f"GPU Device             : {GPU_NAME}")
    print(f"Domains                : {DOMAINS}")
    print(f"Data Source            : {'SampleData.xlsx' if USE_SAMPLE_EXCEL else f'Google Sheet ({len(GOOGLE_SHEET_ID)} chars)'}")
    print(f"Embedding Model        : {EMBEDDING_MODEL} (pooling={EMBEDDING_POOLING})")
    print(f"Embedding Sync Mode    : {'GPU FP32 (CUDA)' if EFFECTIVE_USE_GPU_FP32 else 'CPU INT8'}")
    print(f"LogReg / OVR Fit Mode  : {'PyTorch GPU (CUDA)' if (USE_GPU_FOR_LOGREG and CUDA_AVAILABLE) else 'CPU sklearn'}")
    print(f"GLiNER NER Mode        : {'ONNX GPU (CUDA)' if (USE_GPU_FOR_GLINER and CUDA_AVAILABLE) else 'ONNX CPU'}")
    print(f"ONNX Batch Size        : {EFFECTIVE_BATCH_SIZE}")
    print(f"Basic Type Heads       : market={MARKET_BASIC_TYPE_MODEL}, food={FOOD_BASIC_TYPE_MODEL} (epochs={ARCFACE_EPOCHS})")
    print(f"Package Base Models    : {PACKAGE_BASE_MODELS}")
    print(f"Qdrant Release         : {QDRANT_VERSION}")
    print(f"Export to Google Drive : {EXPORT_TO_GOOGLE_DRIVE} -> {DRIVE_OUTPUT_DIR}")
    """

    cell_2_deps = """
    # @title 2. Install Dependencies (Version-Aligned, Keeps Colab CUDA PyTorch)
    import importlib.metadata as importlib_meta
    import subprocess
    import sys

    pip_packages = [
        "numpy>=2.0,<3",
        "pandas>=3.0",
        "scikit-learn>=1.8",
        "joblib>=1.5",
        "pyarrow>=20.0",
        "polars>=1.20",
        "qdrant-client>=1.16",
        "gliner>=0.2.20",
        "onnx>=1.16",
        "onnxscript>=0.7",
        "transformers",
        "huggingface_hub",
        "sentencepiece",
        "protobuf>=4.25.0",
        "rapidfuzz>=3.0",
        "quantulum3>=0.9",
        "prometheus-client>=0.20",
        "python-dotenv>=1.0",
        "httpx>=0.27",
        "openpyxl>=3.1.0",
        "playwright>=1.40.0",
        "redis>=5.0",
        "requests>=2.28",
        "tqdm",
    ]

    print("Installing runtime & sync dependencies (without replacing CUDA torch)...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--upgrade", *pip_packages])

    if EFFECTIVE_USE_GPU_FP32:
        print("Configuring onnxruntime-gpu for CUDA acceleration...")
        subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "onnxruntime"], check=False)
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "onnxruntime-gpu"])
    else:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "onnxruntime"])

    import torch
    import onnxruntime as ort

    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception as exc:
            print(f"Warning: ort.preload_dlls() notice: {exc}")

    checked_pkgs = [
        "numpy",
        "pandas",
        "scikit-learn",
        "joblib",
        "pyarrow",
        "polars",
        "qdrant-client",
        "gliner",
        "transformers",
        "onnxruntime-gpu" if EFFECTIVE_USE_GPU_FP32 else "onnxruntime",
    ]
    versions = {}
    for pkg in checked_pkgs:
        try:
            versions[pkg] = importlib_meta.version(pkg)
        except Exception:
            versions[pkg] = "not-installed"

    print("Python        :", sys.version.split()[0])
    print("PyTorch       :", torch.__version__, "| CUDA available:", torch.cuda.is_available())
    print("ORT Providers :", ort.get_available_providers())
    print("Versions      :", versions)
    """

    cell_3_unpack_template = """
    # @title 3. Unpack Embedded Engine & Sync Code (No Repo Pull)
    import base64
    import io
    import os
    import shutil
    import sys
    import zipfile
    from pathlib import Path

    EMBEDDED_BUNDLE_B64 = \"\"\"
    __B64_PAYLOAD__
    \"\"\"

    WORK_ROOT = Path(os.environ.get("MATCHOPS_COLAB_ROOT", "/content/sku-matchops"))
    for sub in ("engine", "scripts"):
        target = WORK_ROOT / sub
        if target.exists():
            shutil.rmtree(target)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)

    bundle_bytes = base64.b64decode("".join(EMBEDDED_BUNDLE_B64.split()))
    with zipfile.ZipFile(io.BytesIO(bundle_bytes), "r") as zf:
        zf.extractall(WORK_ROOT)
        extracted_names = zf.namelist()

    for rel_dir in (
        "data/cache",
        "data/models/arcface",
        "data/qdrant",
        "data/sample",
        "data/staged_sheets",
    ):
        (WORK_ROOT / rel_dir).mkdir(parents=True, exist_ok=True)

    env_values = {
        "GOOGLE_SHEET_ID": GOOGLE_SHEET_ID,
        "EMBEDDING_MODEL": EMBEDDING_MODEL,
        "EMBEDDING_POOLING": EMBEDDING_POOLING,
        "RERANKER_MODEL": RERANKER_MODEL,
        "FOOD_BASIC_TYPE_MODEL": FOOD_BASIC_TYPE_MODEL,
        "MARKET_BASIC_TYPE_MODEL": MARKET_BASIC_TYPE_MODEL,
        "ONNX_PRECISION": "auto",
        "ONNX_BATCH_SIZE": str(EFFECTIVE_BATCH_SIZE),
        "QDRANT_URL": "http://127.0.0.1:6333",
        "QDRANT_GRPC_PORT": "6334",
        "QDRANT_PREFER_GRPC": "true",
        "MATCHOPS_API_KEY": "colab-sync",
        "TOKENIZERS_PARALLELISM": "false",
    }

    env_lines = [f"{k}={v}" for k, v in env_values.items() if v != ""]
    (WORK_ROOT / ".env").write_text("\\n".join(env_lines) + "\\n", encoding="utf-8")
    for k, v in env_values.items():
        if v != "":
            os.environ[k] = v
        else:
            os.environ.pop(k, None)

    if str(WORK_ROOT) not in sys.path:
        sys.path.insert(0, str(WORK_ROOT))
    os.chdir(WORK_ROOT)

    print(f"Unpacked {len(extracted_names)} embedded files into {WORK_ROOT}")
    """
    cell_3_unpack = textwrap.dedent(cell_3_unpack_template).strip().replace("__B64_PAYLOAD__", b64_payload)

    cell_4_qdrant = """
    # @title 4. Download & Start Native Qdrant Server Binary
    import atexit
    import os
    import platform
    import shutil
    import subprocess
    import sys
    import tarfile
    import time
    import urllib.request
    from pathlib import Path

    import requests

    QDRANT_BIN_DIR = Path("/content/qdrant_bin")
    QDRANT_BIN_PATH = QDRANT_BIN_DIR / "qdrant"
    QDRANT_MARKER_PATH = QDRANT_BIN_DIR / ".qdrant_build"
    QDRANT_STORAGE_DIR = WORK_ROOT / "data" / "qdrant"
    QDRANT_SNAPSHOTS_DIR = WORK_ROOT / "data" / "qdrant_snapshots"
    QDRANT_LOG_PATH = Path("/content/qdrant.log")

    prev_proc = globals().get("qdrant_proc")
    if prev_proc is not None and prev_proc.poll() is None:
        print("Stopping previous Qdrant process...")
        prev_proc.terminate()
        try:
            prev_proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            prev_proc.kill()
            prev_proc.wait(timeout=5)

    machine = platform.machine().lower()
    arch = "aarch64" if "aarch64" in machine or "arm64" in machine else "x86_64"
    tag = QDRANT_VERSION.strip()
    expected_build = f"{arch}-musl:{tag}"

    needs_download = (
        not QDRANT_BIN_PATH.exists()
        or not QDRANT_MARKER_PATH.exists()
        or QDRANT_MARKER_PATH.read_text(encoding="utf-8").strip() != expected_build
        or subprocess.run([str(QDRANT_BIN_PATH), "--version"], check=False, capture_output=True).returncode != 0
    )

    if needs_download:
        if QDRANT_BIN_DIR.exists():
            shutil.rmtree(QDRANT_BIN_DIR)
        QDRANT_BIN_DIR.mkdir(parents=True, exist_ok=True)
        asset_name = f"qdrant-{arch}-unknown-linux-musl.tar.gz"
        if tag.lower() == "latest":
            download_url = f"https://github.com/qdrant/qdrant/releases/latest/download/{asset_name}"
        else:
            download_url = f"https://github.com/qdrant/qdrant/releases/download/{tag}/{asset_name}"

        archive_path = QDRANT_BIN_DIR / asset_name
        print(f"Downloading static Qdrant binary from {download_url} ...")
        urllib.request.urlretrieve(download_url, archive_path)
        with tarfile.open(archive_path, "r:gz") as tf:
            if sys.version_info >= (3, 12):
                tf.extractall(QDRANT_BIN_DIR, filter="data")
            else:
                tf.extractall(QDRANT_BIN_DIR)
        archive_path.unlink(missing_ok=True)
        os.chmod(QDRANT_BIN_PATH, 0o755)
        QDRANT_MARKER_PATH.write_text(expected_build, encoding="utf-8")
        print(f"Qdrant binary ready at {QDRANT_BIN_PATH}")

    for d in (QDRANT_STORAGE_DIR, QDRANT_SNAPSHOTS_DIR):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True, exist_ok=True)

    qdrant_env = os.environ.copy()
    qdrant_env["QDRANT__STORAGE__STORAGE_PATH"] = str(QDRANT_STORAGE_DIR)
    qdrant_env["QDRANT__STORAGE__SNAPSHOTS_PATH"] = str(QDRANT_SNAPSHOTS_DIR)
    qdrant_env["QDRANT__SERVICE__HTTP_PORT"] = "6333"
    qdrant_env["QDRANT__SERVICE__GRPC_PORT"] = "6334"
    qdrant_env["QDRANT__TELEMETRY_DISABLED"] = "true"

    _qdrant_log_file = QDRANT_LOG_PATH.open("w", encoding="utf-8")
    qdrant_proc = subprocess.Popen(
        [str(QDRANT_BIN_PATH)],
        env=qdrant_env,
        stdout=_qdrant_log_file,
        stderr=subprocess.STDOUT,
    )

    def _cleanup_qdrant_on_exit():
        proc = globals().get("qdrant_proc")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()

    atexit.register(_cleanup_qdrant_on_exit)

    ready = False
    for _ in range(60):
        if qdrant_proc.poll() is not None:
            _qdrant_log_file.flush()
            raise RuntimeError(
                f"Qdrant exited unexpectedly (code={qdrant_proc.returncode}). Log:\\n"
                + QDRANT_LOG_PATH.read_text(encoding="utf-8")[-3000:]
            )
        try:
            resp = requests.get("http://127.0.0.1:6333/readyz", timeout=1.0)
            if resp.status_code == 200:
                ready = True
                break
        except Exception:
            pass
        time.sleep(0.5)

    if not ready:
        _qdrant_log_file.flush()
        raise TimeoutError(
            "Timed out waiting for Qdrant /readyz. Log:\\n"
            + QDRANT_LOG_PATH.read_text(encoding="utf-8")[-3000:]
        )

    info = requests.get("http://127.0.0.1:6333/", timeout=2.0).json()
    print(f"Qdrant server online (pid={qdrant_proc.pid}, version={info.get('version', 'unknown')})")

    try:
        from engine.pipelines import runtime_pipeline as _rp
        from engine.vector_store.qdrant_client_store import QdrantClientManager as _QCM

        _QCM.close_qdrant_client()
        _QCM._prefer_grpc_override = None
        _rp._vector_store = None
    except Exception:
        pass
    """

    cell_5_models = """
    # @title 5. Prepare Embedding, GLiNER & GPU LogReg Acceleration (Skip Unused Reranker)
    import logging
    import os
    import sys
    from pathlib import Path
    import numpy as np
    import pandas as pd
    import torch
    import torch.nn.functional as F
    import onnxruntime as ort
    from tqdm import tqdm

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
        force=True,
    )

    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            pass

    from engine.core import config
    from engine.inference.embedding_model import EmbeddingModel
    from engine.inference.gliner_model import GlinerModel
    from engine.inference.logreg_model import LogregClassifierModel
    from engine.pipelines import runtime_pipeline
    from scripts import sync

    config.refresh_model_config()

    def _fit_multinomial_logreg_gpu(X, y, C=5.0, balanced=False, max_iter=120):
        from sklearn.linear_model import LogisticRegression

        y_arr = np.asarray(y, dtype=np.int64)
        classes = np.unique(y_arr)
        n_classes = len(classes)
        if n_classes < 3:
            return LogisticRegression(
                max_iter=1000, C=C, class_weight="balanced" if balanced else None
            ).fit(X, y_arr)

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        N, D = X.shape
        X_t = torch.as_tensor(np.asarray(X, dtype=np.float32), device=device)
        y_mapped = np.searchsorted(classes, y_arr)
        y_t = torch.as_tensor(y_mapped, dtype=torch.long, device=device)

        if balanced:
            counts = np.bincount(y_mapped, minlength=n_classes).astype(np.float64)
            cls_w = torch.as_tensor(
                N / (n_classes * np.maximum(counts, 1.0)), dtype=torch.float32, device=device
            )
            sw = cls_w[y_t]
        else:
            sw = torch.ones((N,), dtype=torch.float32, device=device)

        W = torch.zeros((n_classes, D), dtype=torch.float32, device=device, requires_grad=True)
        b = torch.zeros((n_classes,), dtype=torch.float32, device=device, requires_grad=True)
        opt = torch.optim.LBFGS(
            [W, b], lr=1.0, max_iter=max_iter, history_size=15, tolerance_grad=1e-5, line_search_fn="strong_wolfe"
        )

        def _closure():
            opt.zero_grad()
            logits = X_t @ W.T + b
            ce = F.cross_entropy(logits, y_t, reduction="none") * sw
            loss = (ce.sum() + (0.5 / C) * (W * W).sum()) / N
            loss.backward()
            return loss

        opt.step(_closure)
        if not (torch.isfinite(W).all() and torch.isfinite(b).all()):
            W = torch.zeros((n_classes, D), dtype=torch.float32, device=device, requires_grad=True)
            b = torch.zeros((n_classes,), dtype=torch.float32, device=device, requires_grad=True)
            adam = torch.optim.AdamW([W, b], lr=0.05, weight_decay=0.0)
            for _ in range(250):
                adam.zero_grad()
                logits = X_t @ W.T + b
                ce = F.cross_entropy(logits, y_t, reduction="none") * sw
                loss = (ce.sum() + (0.5 / C) * (W * W).sum()) / N
                loss.backward()
                adam.step()

        clf = LogisticRegression(
            max_iter=1000, C=C, class_weight="balanced" if balanced else None
        )
        clf.classes_ = classes
        clf.coef_ = W.detach().cpu().numpy().astype(np.float64)
        clf.intercept_ = b.detach().cpu().numpy().astype(np.float64)
        clf.n_features_in_ = D
        clf.n_iter_ = np.array([max_iter], dtype=np.int32)
        return clf

    def _fit_ovr_logreg_gpu(X, Y, C=5.0, max_iter=80, desc="OneVsRest GPU"):
        from sklearn.linear_model import LogisticRegression
        from sklearn.multiclass import OneVsRestClassifier, _ConstantPredictor
        from sklearn.preprocessing import LabelBinarizer

        Y_arr = Y.toarray() if hasattr(Y, "toarray") else np.asarray(Y)
        if Y_arr.ndim != 2 or Y_arr.shape[1] < 2:
            return OneVsRestClassifier(
                LogisticRegression(max_iter=250, C=C, class_weight="balanced"),
                n_jobs=max(2, os.cpu_count() or 2),
            ).fit(X, Y_arr)

        N, D = X.shape
        K = Y_arr.shape[1]
        col_sums = Y_arr.sum(axis=0)
        active_cols = [k for k in range(K) if 0 < col_sums[k] < N]

        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        X_t = torch.as_tensor(np.asarray(X, dtype=np.float32), device=device)

        W_all = np.zeros((len(active_cols), D), dtype=np.float64)
        b_all = np.zeros((len(active_cols),), dtype=np.float64)

        chunk_size = max(32, min(512, 32_000_000 // max(N, 1)))
        with tqdm(total=len(active_cols), desc=desc, unit="tag", mininterval=0.5, leave=True) as pbar:
            for start in range(0, len(active_cols), chunk_size):
                cols_chunk = active_cols[start : start + chunk_size]
                M = len(cols_chunk)
                Y_chunk = torch.as_tensor(
                    Y_arr[:, cols_chunk].astype(np.float32), device=device
                )
                n_pos = Y_chunk.sum(dim=0, keepdim=True).clamp(min=1.0)
                n_neg = (N - n_pos).clamp(min=1.0)
                w_pos = N / (2.0 * n_pos)
                w_neg = N / (2.0 * n_neg)
                sw = torch.where(Y_chunk > 0.5, w_pos, w_neg)

                W = torch.zeros((M, D), dtype=torch.float32, device=device, requires_grad=True)
                b = torch.zeros((M,), dtype=torch.float32, device=device, requires_grad=True)
                opt = torch.optim.LBFGS(
                    [W, b], lr=1.0, max_iter=max_iter, history_size=10, tolerance_grad=1e-5, line_search_fn="strong_wolfe"
                )

                def _closure():
                    opt.zero_grad()
                    logits = X_t @ W.T + b
                    bce = F.binary_cross_entropy_with_logits(logits, Y_chunk, reduction="none") * sw
                    loss = (bce.sum() + (0.5 / C) * (W * W).sum()) / N
                    loss.backward()
                    return loss

                opt.step(_closure)
                if not (torch.isfinite(W).all() and torch.isfinite(b).all()):
                    W = torch.zeros((M, D), dtype=torch.float32, device=device, requires_grad=True)
                    b = torch.zeros((M,), dtype=torch.float32, device=device, requires_grad=True)
                    adam = torch.optim.AdamW([W, b], lr=0.05, weight_decay=0.0)
                    for _ in range(250):
                        adam.zero_grad()
                        logits = X_t @ W.T + b
                        bce = F.binary_cross_entropy_with_logits(logits, Y_chunk, reduction="none") * sw
                        loss = (bce.sum() + (0.5 / C) * (W * W).sum()) / N
                        loss.backward()
                        adam.step()

                W_all[start : start + M] = W.detach().cpu().numpy().astype(np.float64)
                b_all[start : start + M] = b.detach().cpu().numpy().astype(np.float64)
                pbar.update(M)

        del X_t
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        ovr = OneVsRestClassifier(LogisticRegression(max_iter=250, C=C, class_weight="balanced"))
        ovr.label_binarizer_ = LabelBinarizer(sparse_output=True).fit(Y_arr)
        ovr.classes_ = ovr.label_binarizer_.classes_
        ovr.n_features_in_ = D

        active_pos_by_col = {col_idx: pos for pos, col_idx in enumerate(active_cols)}
        estimators = []
        X_probe = np.asarray(X[:1], dtype=np.float32)
        for k in range(K):
            pos = active_pos_by_col.get(k)
            if pos is None:
                const_val = int(Y_arr[0, k])
                estimators.append(_ConstantPredictor().fit(X_probe, np.array([const_val])))
            else:
                est = LogisticRegression(max_iter=250, C=C, class_weight="balanced")
                est.classes_ = np.array([0, 1])
                est.coef_ = W_all[pos : pos + 1]
                est.intercept_ = np.array([b_all[pos]], dtype=np.float64)
                est.n_features_in_ = D
                est.n_iter_ = np.array([max_iter], dtype=np.int32)
                estimators.append(est)
        ovr.estimators_ = estimators
        return ovr

    if not hasattr(LogregClassifierModel, "_orig_fit_classifiers"):
        LogregClassifierModel._orig_fit_classifiers = LogregClassifierModel.fit_classifiers

    if USE_GPU_FOR_LOGREG and torch.cuda.is_available():
        def _fit_classifiers_gpu(self, X, y_basic_type, y_third_tag, y_generic_keywords, domain, target_col, old_models=None):
            import logging as _logging

            _log = _logging.getLogger("matchops.inference.logreg")
            _log.info(f"[TRAIN] [{domain.upper()}] Fitting basic_type LogReg on GPU ({len(self.basic_type_enc.classes_)} classes)...")
            self.basic_type_clf = _fit_multinomial_logreg_gpu(X, y_basic_type, C=5.0, balanced=False)
            _log.info(f"[TRAIN] [{domain.upper()}] Fitting {target_col.capitalize()} LogReg on GPU ({len(self.third_tag_enc.classes_)} classes)...")
            self.third_tag_clf = _fit_multinomial_logreg_gpu(X, y_third_tag, C=5.0, balanced=True)
            n_tags = len(self.generic_keywords_enc.classes_)
            _log.info(f"[TRAIN] [{domain.upper()}] Fitting generic_keywords OneVsRest on GPU ({n_tags} tags)...")
            self.generic_keywords_clf = _fit_ovr_logreg_gpu(
                X, y_generic_keywords, C=5.0, max_iter=80, desc=f"[TRAIN] {domain} generic_keywords GPU"
            )
            self.trained = True

        LogregClassifierModel.fit_classifiers = _fit_classifiers_gpu
        print("Patched LogregClassifierModel.fit_classifiers -> PyTorch GPU (CUDA)")
    else:
        LogregClassifierModel.fit_classifiers = LogregClassifierModel._orig_fit_classifiers
        config.MAX_CPU_CORES = max(2, os.cpu_count() or 2)
        print(f"Using CPU sklearn LogReg/OneVsRest with n_jobs={config.MAX_CPU_CORES}")

    if not hasattr(GlinerModel, "_orig_load_gliner_model"):
        GlinerModel._orig_load_gliner_model = GlinerModel.load_gliner_model

    def _load_gliner_model_colab(self):
        from gliner import GLiNER

        onnx_path = Path(config.GLINER_ONNX)
        if not onnx_path.exists():
            raise FileNotFoundError(
                f"[FAIL-FAST] Required GLiNER ONNX model missing at '{onnx_path}'. "
                "Run 'python -m scripts.sync --models sync --model-target gliner' first."
            )

        use_cuda_gliner = bool(
            USE_GPU_FOR_GLINER
            and torch.cuda.is_available()
            and "CUDAExecutionProvider" in ort.get_available_providers()
        )
        load_kwargs = dict(
            load_onnx_model=True,
            onnx_model_file=onnx_path.name,
            local_files_only=True,
            fix_mistral_regex=True,
        )
        if use_cuda_gliner:
            try:
                self.model = GLiNER.from_pretrained(
                    str(config.GLINER_MODEL),
                    map_location="cuda",
                    runtime_options={
                        "providers": [
                            ("CUDAExecutionProvider", {"arena_extend_strategy": "kSameAsRequested"}),
                            "CPUExecutionProvider",
                        ]
                    },
                    **load_kwargs,
                )
            except Exception as cuda_err:
                print(f"Warning: GLiNER CUDA load failed ({cuda_err}); falling back to CPU.")
                use_cuda_gliner = False
                self.model = GLiNER.from_pretrained(str(config.GLINER_MODEL), **load_kwargs)
        else:
            self.model = GLiNER.from_pretrained(str(config.GLINER_MODEL), **load_kwargs)

        tok = getattr(getattr(self.model, "data_processor", None), "transformer_tokenizer", None)
        if tok is not None and getattr(tok, "model_max_length", 0) > 100000:
            tok.model_max_length = 512

        if hasattr(self.model, "inference") and not getattr(self.model, "_colab_tqdm_wrapped", False):
            _orig_inference = self.model.inference

            def _chunked_inference(texts, labels, *args, batch_size=64, **kwargs):
                eff_bs = min(max(1, int(batch_size)), 64)
                if not isinstance(texts, list) or len(texts) <= 256:
                    return _orig_inference(texts, labels, *args, batch_size=eff_bs, **kwargs)
                chunk_size = 512
                out = []
                desc = "[NER] GLiNER GPU" if use_cuda_gliner else "[NER] GLiNER CPU"
                with tqdm(total=len(texts), desc=desc, unit="sku", mininterval=0.5, leave=True) as pbar:
                    for start in range(0, len(texts), chunk_size):
                        chunk = texts[start : start + chunk_size]
                        out.extend(_orig_inference(chunk, labels, *args, batch_size=eff_bs, **kwargs))
                        pbar.update(len(chunk))
                return out

            self.model.inference = _chunked_inference
            self.model._colab_tqdm_wrapped = True

    GlinerModel.load_gliner_model = _load_gliner_model_colab

    class _NoOpReranker:
        \"\"\"Placeholder during offline sync so the unused 1.3 GB reranker is not downloaded.\"\"\"

        def warmup(self):
            pass

    if EFFECTIVE_USE_GPU_FP32:
        sync._remove_onnx_artifacts(config.EMBEDDING_ONNX_INT8)
        sync.sync_models(mode="export", target="embedding")
    else:
        sync.sync_models(mode="sync", target="embedding")

    sync.sync_models(mode="sync", target="gliner")
    config.refresh_model_config()

    runtime_pipeline._rerank_engine = _NoOpReranker()
    try:
        runtime_pipeline._embed_engine = EmbeddingModel()
        runtime_pipeline._embed_engine.warmup()
    except Exception as exc:
        raise RuntimeError(
            f"Failed to initialize EmbeddingModel ({config.EMBEDDING_ONNX}, providers={config.EMBEDDING_ORT_PROVIDERS}): {exc}. "
            "If this is a Colab CUDA/cuDNN mismatch for onnxruntime-gpu, set USE_GPU_FP32_EMBEDDING = False in Cell 1 and re-run."
        ) from exc

    _empty_brands = pd.DataFrame(
        columns=["name", "aliases", "is_weak", "is_meat", "is_vegetable", "is_seafood"]
    )
    runtime_pipeline._ner_engine = GlinerModel(_empty_brands)
    gliner_providers = []
    try:
        gliner_providers = runtime_pipeline._ner_engine.model.model.session.get_providers()
    except Exception:
        pass

    print("=" * 60)
    print("Active Embedding ONNX   :", config.EMBEDDING_ONNX)
    print("Active Precision        :", config.EMBEDDING_ACTIVE_PRECISION)
    print("Configured Providers    :", config.EMBEDDING_ORT_PROVIDERS)
    print("Active Session Providers:", runtime_pipeline._embed_engine.bi_session.get_providers())
    print("Embedding Dimension     :", config.EMBEDDING_DIM)
    print("GLiNER ONNX             :", config.GLINER_ONNX, "| exists:", Path(config.GLINER_ONNX).exists())
    print("GLiNER Session Providers:", gliner_providers)
    print("=" * 60)
    """

    cell_6_sync = """
    # @title 6. Stage Catalog Data & Run Sync (--cache, --arcface, --qdrant)
    import shutil
    import time
    from pathlib import Path
    from engine.pipelines import runtime_pipeline
    from engine.vector_store.qdrant_client_store import QdrantClientManager
    from scripts import sync

    QdrantClientManager.close_qdrant_client()
    QdrantClientManager._prefer_grpc_override = None
    runtime_pipeline._vector_store = None

    target_domains = ["market", "food"] if DOMAINS == "all" else [DOMAINS]
    t0 = time.time()

    if USE_SAMPLE_EXCEL:
        sample_path = WORK_ROOT / "data" / "sample" / "SampleData.xlsx"
        if not sample_path.exists():
            from google.colab import files

            print("Upload SampleData.xlsx...")
            uploaded = files.upload()
            if not uploaded:
                raise FileNotFoundError("No Excel file uploaded for USE_SAMPLE_EXCEL=True.")
            uploaded_name = next(iter(uploaded.keys()))
            shutil.move(uploaded_name, sample_path)

        sync.run(
            models_mode=None,
            db_mode=None,
            cache_mode="rebuild",
            arcface_mode="rebuild",
            qdrant_mode="rebuild",
            target_domains=target_domains,
            from_staged=False,
            from_sample=True,
            sample_file=str(sample_path),
            keep_staged=False,
            epochs=int(ARCFACE_EPOCHS),
        )
    else:
        print(f"Staging Google Sheets tabs for {target_domains}...")
        sync._stage_all_sheets(GOOGLE_SHEET_ID, domains=target_domains)
        sync.run(
            models_mode=None,
            db_mode=None,
            cache_mode="rebuild",
            arcface_mode="rebuild",
            qdrant_mode="rebuild",
            target_domains=target_domains,
            from_staged=True,
            from_sample=False,
            keep_staged=False,
            epochs=int(ARCFACE_EPOCHS),
        )

    print(f"Sync finished in {time.time() - t0:.1f}s")
    """

    cell_7_verify = """
    # @title 7. Verify Sync Outputs & Optional Base Model Packaging
    import gc
    from pathlib import Path
    import joblib
    import pandas as pd

    from engine.core import config
    from engine.pipelines import runtime_pipeline, startup_check_pipeline as checks
    from engine.vector_store.vector_store import VectorStore
    from scripts import sync

    errors = []
    errors.extend(checks.check_active_embedding_model())

    vs = VectorStore()
    vs.verify_connection()
    qdrant_state_path = Path(config.CACHE_DIR) / "qdrant_embedding_models.json"
    qdrant_state = checks._read_json(qdrant_state_path) if qdrant_state_path.exists() else {}
    if not qdrant_state_path.exists():
        errors.append(f"Missing {qdrant_state_path}")

    for d in target_domains:
        errors.extend(checks._check_domain_caches_and_classifier(d))

        cat_feather = Path(config.CACHE_DIR) / f"{d}_catalog_mmap.feather"
        cat_rows = max(1, len(pd.read_feather(cat_feather))) if cat_feather.exists() else 1

        meta_path = Path(config.CACHE_DIR) / f"{d}_catalog_metadata.pkl"
        if not meta_path.exists() or meta_path.stat().st_size == 0:
            errors.append(f"[{d.upper()}] Missing {meta_path.name}")
        else:
            meta_df = joblib.load(meta_path)
            bf_col = "flavor" if d == config.DOMAIN_FOOD else "brand"
            req_cols = ("clean_text", bf_col, "clean_no_weights")
            missing_cols = [c for c in req_cols if c not in meta_df.columns]
            if missing_cols:
                errors.append(f"[{d.upper()}] {meta_path.name} missing columns {missing_cols}")
            elif len(meta_df) < cat_rows or any(meta_df[c].isna().any() for c in req_cols):
                errors.append(f"[{d.upper()}] {meta_path.name} has incomplete rows or NaNs")

        col_name = vs.resolve_catalog_collection_name(d)
        errors.extend(
            checks._check_qdrant_collection(
                vs, d, col_name, qdrant_state, qdrant_state_path, min_points=cat_rows
            )
        )

        dicts_path = Path(config.CACHE_DIR) / f"{d}_classifier_dicts.json"
        if dicts_path.exists():
            dicts = checks._read_json(dicts_path)
            third_key = config.get_third_tag_col(d)
            for dict_key, dict_type in (
                ("generic_keywords", "generic_keywords"),
                ("basic_type", "basic_type"),
                (third_key, third_key),
            ):
                tag_list = dicts.get(dict_key, [])
                if tag_list and not vs.check_tags_synced(d, dict_type, len(set(tag_list))):
                    errors.append(f"[{d.upper()}] Qdrant '{dict_type}' tags are out of sync.")

    if errors:
        raise RuntimeError("Pre-packaging verification failed:\\n- " + "\\n- ".join(errors))

    print("All cache, ArcFace/classifier, and Qdrant checks passed for:", target_domains)
    for d in target_domains:
        col_name = vs.resolve_catalog_collection_name(d)
        tags_col = vs.resolve_tags_collection_name(d)
        print(
            f"  [{d.upper()}] {col_name}={vs.count_collection_points(col_name)} pts | "
            f"{tags_col}={vs.count_collection_points(tags_col)} pts"
        )

    if PACKAGE_BASE_MODELS:
        print("PACKAGE_BASE_MODELS=True -> Quantizing embedding to INT8 & syncing reranker...")
        runtime_pipeline._embed_engine = None
        runtime_pipeline._rerank_engine = None
        gc.collect()
        if not Path(config.EMBEDDING_ONNX_INT8).exists():
            sync.sync_models(mode="quantize", target="embedding")
        sync.sync_models(mode="sync", target="reranker")
        model_errors = checks.check_onnx_models()
        if model_errors:
            raise RuntimeError("Base ONNX verification failed:\\n- " + "\\n- ".join(model_errors))
        print("All base INT8/GLiNER ONNX models verified for packaging.")
    """

    cell_8_bundle = """
    # @title 8. Cleanly Flush Qdrant, Build matchops_sync_bundle.zip, & Export
    import gc
    import shutil
    import subprocess
    import time
    import zipfile
    from pathlib import Path
    import requests

    from engine.pipelines import runtime_pipeline
    from engine.vector_store.qdrant_client_store import QdrantClientManager

    QdrantClientManager.close_qdrant_client()
    runtime_pipeline._vector_store = None
    gc.collect()

    collections_resp = requests.get("http://127.0.0.1:6333/collections", timeout=5.0).json()
    col_names = [c["name"] for c in collections_resp.get("result", {}).get("collections", [])]
    print(f"Waiting for Qdrant optimizer to turn collections green: {col_names}")
    deadline = time.time() + 180
    for col in col_names:
        while time.time() < deadline:
            info = requests.get(f"http://127.0.0.1:6333/collections/{col}", timeout=5.0).json()
            status = info.get("result", {}).get("status")
            if status == "green":
                break
            time.sleep(1.0)
        else:
            print(f"Warning: collection '{col}' did not report green before timeout; proceeding to graceful shutdown.")

    if qdrant_proc is not None and qdrant_proc.poll() is None:
        print("Sending SIGTERM to Qdrant to flush WAL & segments cleanly...")
        qdrant_proc.terminate()
        try:
            qdrant_proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            print("Qdrant did not exit in 30s; killing...")
            qdrant_proc.kill()
            qdrant_proc.wait(timeout=10)

    qdrant_dir = WORK_ROOT / "data" / "qdrant"
    if not (qdrant_dir / "raft_state.json").exists() or not (qdrant_dir / "collections").exists():
        raise RuntimeError(f"Qdrant storage looks incomplete under {qdrant_dir}")

    bundle_path = Path("/content/matchops_sync_bundle.zip")
    if bundle_path.exists():
        bundle_path.unlink()

    include_dirs = [
        ("data/cache", WORK_ROOT / "data" / "cache"),
        ("data/models/arcface", WORK_ROOT / "data" / "models" / "arcface"),
        ("data/qdrant", WORK_ROOT / "data" / "qdrant"),
    ]
    if PACKAGE_BASE_MODELS:
        include_dirs.extend(
            [
                ("data/models/embedding", WORK_ROOT / "data" / "models" / "embedding"),
                ("data/models/reranker", WORK_ROOT / "data" / "models" / "reranker"),
                ("data/models/gliner", WORK_ROOT / "data" / "models" / "gliner"),
            ]
        )

    stats = []
    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for arc_prefix, src_root in include_dirs:
            if not src_root.exists():
                continue
            file_count = 0
            raw_bytes = 0
            for fp in sorted(src_root.rglob("*")):
                if not fp.is_file():
                    continue
                rel_parts = fp.relative_to(src_root).parts
                if ".cache" in rel_parts or "onnx_tmp" in rel_parts or fp.name.endswith(".tmp"):
                    continue
                arcname = f"{arc_prefix}/{fp.relative_to(src_root).as_posix()}"
                zf.write(fp, arcname=arcname)
                file_count += 1
                raw_bytes += fp.stat().st_size
            stats.append((arc_prefix, file_count, raw_bytes / (1024 * 1024)))

    zip_mb = bundle_path.stat().st_size / (1024 * 1024)
    print("=" * 60)
    print(f"Created {bundle_path} ({zip_mb:.2f} MB compressed)")
    for arc_prefix, count, mb in stats:
        print(f"  - {arc_prefix:<24} : {count:>4} files ({mb:.2f} MB uncompressed)")
    print("=" * 60)

    if EXPORT_TO_GOOGLE_DRIVE:
        from google.colab import drive

        drive_root = Path("/content/drive")
        if not (drive_root / "MyDrive").exists():
            drive.mount(str(drive_root))
        out_dir = Path(DRIVE_OUTPUT_DIR)
        out_dir.mkdir(parents=True, exist_ok=True)
        drive_dest = out_dir / bundle_path.name
        shutil.copy2(bundle_path, drive_dest)
        print(f"Copied bundle to Google Drive: {drive_dest}")

    if TRIGGER_BROWSER_DOWNLOAD:
        from google.colab import files

        files.download(str(bundle_path))
    """

    outro_md = """
    ## Apply Bundle Locally (Project Root)

    1. Download `matchops_sync_bundle.zip` from Google Drive (or Colab browser download) into your repo root (`sku-matchops/`).
    2. Stop Qdrant & Engine so no open files collide, clear stale `data/qdrant/`, extract at the repo root, and bring the stack back up:

    **Windows PowerShell:**
    ```powershell
    docker compose stop qdrant engine
    Remove-Item -Recurse -Force .\\data\\qdrant\\* -ErrorAction SilentlyContinue
    Expand-Archive -Path .\\matchops_sync_bundle.zip -DestinationPath . -Force
    docker compose up -d
    ```

    **macOS / Linux:**
    ```bash
    docker compose stop qdrant engine
    rm -rf ./data/qdrant/*
    unzip -o ./matchops_sync_bundle.zip -d .
    docker compose up -d
    ```

    3. If you also need PostgreSQL updated with the latest Google Sheets rows, run:
    ```bash
    python -m scripts.sync --db sync
    ```
    """

    return [
        _make_markdown_cell(intro_md),
        _make_code_cell(cell_1_config),
        _make_code_cell(cell_2_deps),
        _make_code_cell(cell_3_unpack),
        _make_code_cell(cell_4_qdrant),
        _make_code_cell(cell_5_models),
        _make_code_cell(cell_6_sync),
        _make_code_cell(cell_7_verify),
        _make_code_cell(cell_8_bundle),
        _make_markdown_cell(outro_md),
    ]


def generate_colab_sync_notebook(
    project_root: Path = PROJECT_ROOT,
    output_path: Path = DEFAULT_OUTPUT_PATH,
) -> Path:
    """Bundles engine sync sources and writes a standalone Google Colab `.ipynb` file."""
    rel_paths = collect_sync_source_files(project_root)
    b64_payload, file_count, raw_bytes_size = encode_source_bundle(project_root, rel_paths)
    cells = build_notebook_cells(b64_payload, file_count, raw_bytes_size)

    notebook = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {
                "name": "python",
                "version": "3.11",
            },
            "colab": {
                "name": output_path.name,
                "provenance": [],
                "gpuType": "T4",
            },
            "accelerator": "GPU",
        },
        "cells": cells,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(notebook, indent=1) + "\n", encoding="utf-8")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build standalone Google Colab notebook (scripts/colab_sync.ipynb) with embedded engine sync sources."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Output notebook path (default: {DEFAULT_OUTPUT_PATH}).",
    )
    args = parser.parse_args()
    out = generate_colab_sync_notebook(PROJECT_ROOT, args.output.resolve())
    size_kb = out.stat().st_size / 1024.0
    print(f"Generated {out} ({size_kb:.1f} KB)")


if __name__ == "__main__":
    main()
