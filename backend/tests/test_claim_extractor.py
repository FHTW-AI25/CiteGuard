"""W2-07 agent boundary and source-grounded extraction checks."""

import pytest
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

from app.workflow.claim_extractor import (
    LATEX_TOOL_FILTER,
    build_claim_extractor,
    validate_extracted_batch,
)
from citeguard_contracts.audit import ExtractedClaim, ExtractedClaimBatch
from citeguard_contracts.mcp import RawSegment


def test_agent_is_limited_to_two_latex_tools() -> None:
    agent = build_claim_extractor(
        model_fast="openai/gpt-6-luna",
        litellm_base_url="http://litellm:4000",
        litellm_api_key="fake-key",
        latex_mcp_url="http://latex-mcp:8001/mcp",
        latex_mcp_token="fake-token",
    )
    toolset = agent.tools[0]
    assert agent.name == "claim_extractor"
    assert agent.output_schema is ExtractedClaimBatch
    assert isinstance(agent.model, LiteLlm)
    assert agent.model.model == "litellm_proxy/openai/gpt-6-luna"
    assert isinstance(toolset, McpToolset)
    assert toolset.tool_filter == LATEX_TOOL_FILTER
    assert "generate_latex_diff" not in toolset.tool_filter


def test_claims_must_match_parsed_source() -> None:
    source = [
        RawSegment(
            text="RAG improves accuracy.", cite_keys=["lewis2020rag"], line_start=4, line_end=5
        )
    ]
    batch = ExtractedClaimBatch(
        file_path="chapter.tex",
        claims=[
            ExtractedClaim(
                claim_text="RAG improves accuracy.",
                cite_keys=["lewis2020rag"],
                line_start=4,
                line_end=5,
            )
        ],
    )
    assert validate_extracted_batch(batch, file_path="chapter.tex", segments=source) is batch
    with pytest.raises(ValueError, match="line span or citation"):
        validate_extracted_batch(
            batch.model_copy(
                update={"claims": [batch.claims[0].model_copy(update={"cite_keys": ["invented"]})]}
            ),
            file_path="chapter.tex",
            segments=source,
        )
    with pytest.raises(ValueError, match="file path"):
        validate_extracted_batch(batch, file_path="other.tex", segments=source)
