"""Adapter đọc nguồn của D; C cấp dependency quyền đọc, không ghi application state."""
from fastapi import APIRouter, Depends, HTTPException, Query

from llm.source_references import ReferenceVersionMismatch, resolve_reference


def create_reference_router(retriever_provider, read_dependency):
    router = APIRouter(prefix="/api/v1", tags=["source-references"], dependencies=[Depends(read_dependency)])

    @router.get("/source-references")
    def reference(
        source_id: str = Query(min_length=1, max_length=240),
        corpus_version: str = Query(min_length=1, max_length=120),
        index_version: str | None = Query(default=None, min_length=1, max_length=120),
    ):
        try:
            retriever = retriever_provider()
        except (ValueError, OSError):
            raise HTTPException(503, "SOURCE_CORPUS_UNAVAILABLE") from None
        try:
            return resolve_reference(retriever, source_id, corpus_version, index_version)
        except ReferenceVersionMismatch:
            raise HTTPException(409, "SOURCE_VERSION_MISMATCH") from None
        except KeyError:
            raise HTTPException(404, "SOURCE_NOT_FOUND") from None
        except (ValueError, OSError):
            raise HTTPException(503, "SOURCE_METADATA_UNAVAILABLE") from None

    return router
