"""Nạp profile retrieval được pin trước khi nhận job; không đọc/log API key."""
import os
from pathlib import Path

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from llm.config import ROOT
from llm.corpus_build import read_json
from llm.prompt import PROMPT_VERSION

DEFAULT_PROFILE = ROOT / "llm/runtime/public-pdfs-reviewed.v1.json"


class RetrievalProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: StrictInt = Field(ge=1, le=1)
    profile_id: str = Field(min_length=1)
    mode: str = Field(pattern=r"^(source|legacy-development)$")
    corpus_path: str = Field(min_length=1)
    corpus_versions: list[str] = Field(min_length=1, max_length=2)
    index_version: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)
    min_query_coverage: float = Field(ge=0, le=1, allow_inf_nan=False)
    k: StrictInt = Field(ge=1, le=10)


def runtime_retriever(env_file=ROOT / ".env", config_path=None):
    from llm.retrieval import Retriever

    values = {**dotenv_values(env_file, interpolate=False), **os.environ}
    if any(values.get(name) for name in ("D_CORPUS_PATH", "D_RETRIEVAL_MIN_COVERAGE")):
        raise ValueError("Bỏ D_CORPUS_PATH/D_RETRIEVAL_MIN_COVERAGE; chọn profile bằng D_RETRIEVAL_CONFIG.")
    path = Path(config_path or values.get("D_RETRIEVAL_CONFIG") or DEFAULT_PROFILE)
    path = path if path.is_absolute() else ROOT / path
    try:
        profile = RetrievalProfile.model_validate(read_json(path))
    except (ValueError, OSError):
        raise ValueError("Không nạp được retrieval profile; kiểm tra đường dẫn/schema local.") from None
    if profile.prompt_version != PROMPT_VERSION:
        raise ValueError("Retrieval profile không khớp prompt version.")
    if profile.mode == "source" and len(profile.corpus_versions) != 1:
        raise ValueError("Source profile cần pin đúng một corpus version.")
    corpus_path = path.parent / profile.corpus_path
    retriever = Retriever(corpus_path, min_query_coverage=profile.min_query_coverage)
    if retriever.built != (profile.mode == "source"):
        raise ValueError("Retrieval profile mode không khớp corpus format.")
    if retriever.corpus_version not in profile.corpus_versions or retriever.index_version != profile.index_version:
        raise ValueError("Retrieval profile không khớp corpus/index version; không fallback.")
    retriever.k = profile.k
    retriever.runtime_profile_id = profile.profile_id
    retriever.runtime_mode = profile.mode
    return retriever


def main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Kiểm profile retrieval offline, không gọi LLM")
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    try:
        retriever = runtime_retriever(args.env_file, args.config)
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
    print(json.dumps(dict(profile_id=retriever.runtime_profile_id, mode=retriever.runtime_mode,
                          corpus_version=retriever.corpus_version, index_version=retriever.index_version,
                          prompt_version=PROMPT_VERSION, min_query_coverage=retriever.min_query_coverage,
                          k=retriever.k), ensure_ascii=True))


if __name__ == "__main__":
    main()
