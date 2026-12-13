from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class WireModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class LineSpan(WireModel):
    """Inclusive, one-based source line numbers."""

    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)

    @model_validator(mode="after")
    def validate_line_order(self) -> Self:
        if self.line_end < self.line_start:
            raise ValueError("line_end must be at least line_start")
        return self
