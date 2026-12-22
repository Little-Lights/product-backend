"""Document metadata updates. Uploads use multipart form fields on the route."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

DocumentCategory = Literal["School", "Therapy", "Medical", "Letters"]
DocumentKind = Literal["pdf", "photo"]


class DocumentUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    category: Optional[DocumentCategory] = None
    source: Optional[str] = Field(None, max_length=120)
