from typing import Annotated, Literal
from pydantic import BaseModel, Field

# Pylance mag die Annotated/Field-Schreibweise lieber als constr(...)

Headline    = Annotated[str, Field(min_length=5,  max_length=140, description="Big, bold title")]
Subheadline = Annotated[str, Field(min_length=0,  max_length=180, description="Optional kicker")]
BodyHTML    = Annotated[str, Field(min_length=20,                 description="HTML with <p>…</p>")]

from backend.core.guards.contracts import SunArticle  # SSOT
__all__ = ["SunArticle"]


class SunArticle(BaseModel):
    type: Literal["sun_article"] = "sun_article"
    headline: Headline
    subheadline: Subheadline = ""
    body: BodyHTML

    # Optionale Hilfe, falls ihr irgendwo programatisch an das Schema müsst:
    @classmethod
    def json_schema(cls) -> dict:
        try:
            return cls.model_json_schema()  # pydantic v2
        except Exception:
            return cls.schema()             # pydantic v1
