"""DesignSpec: the structured contract between the user/LLM and the machine.

The HMI and the LLM both produce one of these; compose.py turns it into
geometry. Keeping it small and explicit is what makes the LLM output safe to
execute (it can only ask for things the machine knows how to draw).
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field

from . import shapes

Position = Literal["center", "top", "bottom", "left", "right", "border"]
Size = Literal["small", "medium", "large"]

# Specs arrive from the browser, so every field is bounded.
# Image ids are the names save_upload (12 hex chars of a SHA-1) and ensure_sample_logos
# ("sample_<name>") give files in data/uploads; nothing else may be used to build a path.
# "__uploaded__" is the LLM's placeholder for "the image the customer uploaded".
UPLOAD_ID = r"[0-9a-f]{12}|sample_[a-z0-9_]{1,32}"
IMAGE_ID_PATTERN = rf"^(?:{UPLOAD_ID}|__uploaded__)$"
# Freehand points are in [-1, 1] pancake coordinates; anything else would send the
# nozzle outside the pancake (or the machine).
Coord = Annotated[float, Field(ge=-1.0, le=1.0, allow_inf_nan=False)]
Point = Annotated[list[Coord], Field(min_length=2, max_length=2)]
FreehandStroke = Annotated[list[Point], Field(max_length=5000)]
TextLine = Annotated[str, Field(max_length=40)]


class IconSpec(BaseModel):
    name: str = Field(max_length=40)
    position: Position = "center"
    size: Size = "medium"
    filled: bool = True


class DesignSpec(BaseModel):
    category: Literal["text", "shape", "logo", "freehand", "mixed"] = "shape"
    title: str = Field("", max_length=200)
    text_lines: list[TextLine] = Field(default_factory=list, max_length=10)
    icons: list[IconSpec] = Field(default_factory=list, max_length=20)
    image_id: Optional[str] = Field(None, pattern=IMAGE_ID_PATTERN)   # uploaded logo/image
    logo_filled: bool = True
    logo_invert: bool = False                # trace light-on-dark artwork
    freehand: list[FreehandStroke] = Field(default_factory=list, max_length=500)
    pancake_shape: str = Field("circle", max_length=40)   # "circle", any shape name, or "none"
    diameter_mm: float = Field(150.0, allow_inf_nan=False)
    explanation: str = Field("", max_length=2000)          # what the assistant decided, shown to the user

    def validated(self) -> "DesignSpec":
        """Drop anything the machine can't draw instead of failing mid-print."""
        icons = [i for i in self.icons if i.name in shapes.LIBRARY]
        shape = self.pancake_shape if (self.pancake_shape in ("circle", "none") or
                                       self.pancake_shape in shapes.LIBRARY) else "circle"
        return self.model_copy(update={"icons": icons, "pancake_shape": shape,
                                       "text_lines": [t for t in self.text_lines if t.strip()][:4]})


def classify(spec: DesignSpec) -> str:
    """Art class used for learning/statistics."""
    kinds = set()
    if spec.text_lines:
        kinds.add("text")
    if spec.icons:
        kinds.add("shape")
    if spec.image_id:
        kinds.add("logo")
    if spec.freehand:
        kinds.add("freehand")
    if len(kinds) > 1:
        return "mixed"
    return kinds.pop() if kinds else "shape"
