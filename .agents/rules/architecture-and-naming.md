---
trigger: always_on
description: "Strictly enforces monorepo architecture, layer dependencies, protected Docker mounts, and naming standards across engine, backend, and frontend."
---

# Architecture, Layering, and Naming Standards

All new code and refactoring changes across `engine/`, `backend/`, and `frontend/` MUST strictly comply with the following boundaries, dependencies, and naming conventions.

## 1. Protected Infrastructure & Mounts (DO NOT BREAK)

- **Protected Roots:** Never move or rename `./docker/`, `./scripts/`, `./data/`, or top-level `engine/` and `backend/` package roots (Docker mounts `./engine:/app/engine` and `./backend:/app/backend`).
- **Persistent Data & Artifacts:** All persistent volumes live in `./data/` (`postgres/`, `qdrant/`, `cache/`, `models/`, `sample/`). Never store models, `.pkl` caches, or DB files inside `engine/` or `backend/`.
- **Atomic Container & Entrypoint Updates:** If you move or rename gRPC proto files (`protos/`), config modules, or entrypoint imports, you MUST update `docker-compose.yml` (including the `engine` healthcheck command) and `docker/docker-entrypoint-*.py` in the same step.

## 2. Engine (`engine/`) — Python ML Microservice (gRPC)

Structure strictly by layer:

- `engine/grpc/` — gRPC servicers, interceptors, metadata utils
- `engine/protos/` — Generated `*_pb2.py` and `*_pb2_grpc.py` files
- `engine/pipelines/` — End-to-end SKU matching, indexing, and inference workflows
- `engine/inference/` — ONNX/ML model wrappers (`reranker_model.py`, `embedding_model.py`, `arcface_model.py`, `gliner_model.py`)
- `engine/vector_store/` — Qdrant client, collection setup, vector search queries
- `engine/preprocessing/` — Text normalization, image preprocessing, tokenization
- `engine/core/` — Config, logging, device/ONNX session factory

**Dependency Rule:**
- `grpc/` -> `pipelines/` -> `inference/` & `vector_store/` -> `core/`
- Never import `grpc` inside `inference/` or `vector_store/`.

## 3. Backend (`backend/`) — Python FastAPI + gRPC Client/Server

Structure strictly by layer:

- `backend/api/endpoints/` — FastAPI routers only (e.g., `sku_router.py`, `job_router.py`)
- `backend/grpc/` — gRPC client calling `engine:50051` and internal gRPC server on `:50052`
- `backend/schemas/` — Pydantic request/response models (e.g., `sku_schema.py`)
- `backend/services/` — Business logic & orchestration (e.g., `sku_matching_service.py`)
- `backend/repositories/` — SQLAlchemy/Postgres queries & Redis operations (e.g., `sku_repository.py`)
- `backend/models/` — SQLAlchemy ORM table definitions (e.g., `sku_model.py`)
- `backend/core/` — Settings, DB session, security, logging

**Dependency Rule:**
- `api/` & `grpc/` -> `services/` -> `repositories/` -> `models/`
- Never write SQL queries in `api/` or `services/`.

## 4. Frontend (`frontend/src/`) — React (Vite)

Structure strictly by layer:

- `frontend/src/pages/` — `PascalCase.jsx` route views
- `frontend/src/components/` — `PascalCase.jsx` reusable UI components
- `frontend/src/hooks/` — `camelCase.js` starting with `use` (e.g., `useSkuMatch.js`)
- `frontend/src/services/` — `camelCase.js` API clients (e.g., `skuApiService.js`)
- `frontend/src/utils/` — `camelCase.js` pure helper functions

**Dependency Rule:**
- `pages/` -> `components/` & `hooks/` -> `services/`
- Never make raw `fetch`/`axios` calls directly inside `pages/` or `components/`.

## 5. File & Function Naming Standards

- **Python Files & Directories:** Use `snake_case.py`, suffixed with their layer role (`*_router.py`, `*_service.py`, `*_repository.py`, `*_schema.py`, `*_model.py`, `*_pipeline.py`).
- **Python Functions & Methods:** Use `snake_case` in `verb_noun` format (e.g., `compute_rerank_scores()`, `fetch_staged_sheet()`, `upsert_sku_vectors()`). Never use vague names like `process()`, `handle()`, or `do_stuff()`.
- **Single Responsibility:** Keep one primary domain/resource per file. Extract shared helpers into `utils/` or `core/` rather than duplicating code across services.
- **Refactoring Execution Rule:** Always update all absolute imports (`from backend...` / `from engine...`) whenever a file moves, and run syntax/import verification before finishing a module.
