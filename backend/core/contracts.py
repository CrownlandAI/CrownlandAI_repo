from typing import Literal, Annotated
from pydantic import BaseModel, Field

Headline    = Annotated[str, Field(min_length=5,  max_length=140)]
Subheadline = Annotated[str, Field(min_length=0,  max_length=180)]
BodyHTML    = Annotated[str, Field(min_length=20)]

class SunArticle(BaseModel):
    type: Literal["sun_article"] = "sun_article"
    headline: Headline
    subheadline: Subheadline = ""
    body: BodyHTML
