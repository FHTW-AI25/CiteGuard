"""One chapter-level claim extractor, separate from the per-claim workflow."""

from collections.abc import Sequence
from pathlib import Path

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.tools.mcp_tool.mcp_session_manager import StreamableHTTPConnectionParams
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset

from citeguard_contracts.audit import ExtractedClaimBatch
from citeguard_contracts.mcp import RawSegment

LATEX_TOOL_FILTER = ["parse_latex_section", "resolve_bibtex_key"]
_PROMPT = Path(__file__).with_name("prompts").joinpath("claim_extractor.md")


def build_claim_extractor(
    *,
    model_fast: str,
    litellm_base_url: str,
    litellm_api_key: str,
    latex_mcp_url: str,
    latex_mcp_token: str,
) -> LlmAgent:
    """Configure the fast-tier ADK agent with only its two read-only MCP tools."""
    if not all((model_fast, litellm_base_url, litellm_api_key, latex_mcp_token)):
        raise ValueError("Claim extractor model, LiteLLM endpoint/key and MCP token are required")
    toolset = McpToolset(
        connection_params=StreamableHTTPConnectionParams(
            url=latex_mcp_url,
            headers={"Authorization": f"Bearer {latex_mcp_token}"},
        ),
        tool_filter=LATEX_TOOL_FILTER.copy(),
    )
    return LlmAgent(
        name="claim_extractor",
        description="Extract cited factual claims from one thesis chapter.",
        model=LiteLlm(
            model=f"litellm_proxy/{model_fast}",
            api_base=litellm_base_url,
            api_key=litellm_api_key,
        ),
        instruction=_PROMPT.read_text(encoding="utf-8"),
        tools=[toolset],
        output_schema=ExtractedClaimBatch,
        output_key="extracted_claim_batch",
    )


def validate_extracted_batch(
    batch: ExtractedClaimBatch, *, file_path: str, segments: Sequence[RawSegment]
) -> ExtractedClaimBatch:
    """Reject agent output with invented file paths, citations or line spans."""
    if batch.file_path != file_path:
        raise ValueError("Extracted batch file path differs from the requested chapter")
    previous_line = 0
    for claim in batch.claims:
        if claim.line_start < previous_line:
            raise ValueError("Extracted claims must remain in source order")
        previous_line = claim.line_start
        if not any(
            segment.line_start == claim.line_start
            and segment.line_end == claim.line_end
            and set(claim.cite_keys) <= set(segment.cite_keys)
            for segment in segments
        ):
            raise ValueError(
                "Extracted claim has a line span or citation absent from parsed source"
            )
    return batch
