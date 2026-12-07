"""Natural-language intent -> DesignSpec.

"I want a birthday cake for Bob" -> text "HAPPY / BIRTHDAY / BOB" + cake icon.

The offline rule-based parser is the default: customers and teammates use it,
with no API key and no internet. Claude (strict JSON schema, so the response can
only contain things the machine can draw) is tried only when an engineer has set
ANTHROPIC_API_KEY, e.g. for the class demo; any failure falls back offline.
"""
from __future__ import annotations

import json
import logging
import os
import re

from ..config import MachineConfig
from ..design import shapes
from ..design.spec import DesignSpec, IconSpec

log = logging.getLogger(__name__)
D_RANGE = (MachineConfig.min_diameter_mm, MachineConfig.max_diameter_mm)   # pancake sizes, mm (config defaults)

MODEL = "claude-opus-5-5"
POSITIONS = ["center", "top", "bottom", "left", "right", "border"]
SIZES = ["small", "medium", "large"]

SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["text", "shape", "logo", "mixed"]},
        "title": {"type": "string"},
        "text_lines": {"type": "array", "items": {"type": "string"}},
        "icons": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "enum": shapes.NAMES},
                "position": {"type": "string", "enum": POSITIONS},
                "size": {"type": "string", "enum": SIZES},
                "filled": {"type": "boolean"},
            },
            "required": ["name", "position", "size", "filled"],
            "additionalProperties": False}},
        "use_uploaded_image": {"type": "boolean"},
        "pancake_shape": {"type": "string", "enum": ["circle", "none"] + shapes.NAMES},
        "diameter_mm": {"type": "number"},
        "explanation": {"type": "string"},
    },
    "required": ["category", "title", "text_lines", "icons", "use_uploaded_image", "pancake_shape",
                 "diameter_mm", "explanation"],
    "additionalProperties": False,
}

SYSTEM = f"""You are the design assistant inside a pancake-decorating robot. The robot draws with
pancake batter through a nozzle (bead ~3.5 mm wide) onto a griddle, so designs must be bold and simple.

Turn the customer's request into a design for the robot:
- Infer the occasion and write the message they would want on the pancake. Example: "I want a birthday
  cake for Bob" -> text_lines ["HAPPY", "BIRTHDAY", "BOB"] plus a small "cake" icon at the top.
- Text: UPPERCASE letters, digits and these symbols only: ! ? . , ' - + & # : / ♥ . At most 3 lines.
  Keep each line at or under 9 characters for a 150 mm pancake (scale proportionally with diameter).
  Abbreviate sensibly if needed (e.g. "CONGRATS", "B-DAY", "XMAS"). Put names on their own line.
- Icons must come from this list: {", ".join(shapes.NAMES)}. Use 0-2 icons. Positions: top/bottom/left/right
  place an icon around the text; "center" is a single big picture; "border" repeats a small icon around the rim.
  If nothing in the list fits, use text only rather than a poor substitute.
- pancake_shape is the outline of the pancake itself: "circle" (default), a shape from the list (e.g. a
  heart-shaped pancake), or "none" (draw only the decoration).
- diameter_mm: 150 unless the customer asks for a size, within the allowed range given with the request.
- use_uploaded_image: true only if the customer refers to their logo/photo/uploaded image.
- category: "text", "shape", "logo" (uploaded image) or "mixed" (more than one of these).
- explanation: one short friendly sentence telling the customer what will be drawn. Mention any
  limitation you had to work around (e.g. a long name abbreviated, an icon we don't have).
"""


def _client():
    import anthropic
    return anthropic.Anthropic()


def interpret_with_claude(prompt: str, has_image: bool = False, diameter_mm: float | None = None,
                         d_range: tuple[float, float] = D_RANGE) -> DesignSpec:
    ctx = [f"Allowed pancake sizes: {d_range[0]:.0f}-{d_range[1]:.0f} mm."]
    if has_image:
        ctx.append("The customer has uploaded an image in the app.")
    if diameter_mm:
        ctx.append(f"The size slider in the app is set to {diameter_mm:.0f} mm.")
    content = (" ".join(ctx) + "\n\nCustomer request: " + prompt).strip()
    resp = _client().beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("request declined by the model")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("model output truncated")
    text = next(b.text for b in resp.content if b.type == "text")
    d = json.loads(text)
    use_img = d.pop("use_uploaded_image", False)
    spec = DesignSpec(**d)
    if use_img and has_image:
        spec = spec.model_copy(update={"image_id": "__uploaded__"})
    return spec.validated()


# ------------------------------------------------------------------ offline fallback

OCCASIONS = [
    (r"birth\s*day|bday|b-day", lambda n: ["HAPPY", "BIRTHDAY"] + ([n] if n else []), [("cake", "top", "small")]),
    (r"anniversary", lambda n: ["HAPPY", "ANNIV."] + ([n] if n else []), [("heart", "top", "small")]),
    (r"valentine|i love you|love you", lambda n: ["I ♥ YOU"] if not n else ["I ♥", n], [("heart", "border", "small")]),
    (r"mother'?s day|\bmom\b|\bmum\b", lambda n: ["I ♥ MOM"], [("flower", "top", "small")]),
    (r"father'?s day|\bdad\b", lambda n: ["I ♥ DAD"], [("star", "top", "small")]),
    (r"congrat|graduat", lambda n: ["CONGRATS"] + ([n] if n else []), [("star", "top", "small")]),
    (r"christmas|xmas", lambda n: ["MERRY", "XMAS"] + ([n] if n else []), [("tree", "top", "small")]),
    (r"thank", lambda n: ["THANK", "YOU"] + ([n] if n else []), [("heart", "bottom", "small")]),
    (r"good morning|breakfast", lambda n: ["GOOD", "MORNING"] + ([n] if n else []), [("sun", "top", "small")]),
    (r"get well", lambda n: ["GET WELL"] + ([n] if n else []), [("smiley", "top", "small")]),
    (r"welcome", lambda n: ["WELCOME"] + ([n] if n else []), [("house", "top", "small")]),
]
STOP = {"I", "A", "MY", "THE", "ME", "WE", "IT", "AND", "FOR", "TO", "PLEASE", "PANCAKE", "CAKE", "HAPPY",
        "BIRTHDAY", "LOVE", "YOU", "WANT", "MAKE", "WITH", "ON", "OF", "MOM", "DAD", "MY"}


def _name(prompt: str) -> str | None:
    m = re.search(r"\b(?:for|to|named|called)\s+(?:my\s+\w+\s+)?([A-Z][a-zA-Z'-]{1,11})", prompt)
    if m and m.group(1).upper() not in STOP:
        return m.group(1).upper()
    m = re.search(r",\s*([A-Z][a-zA-Z'-]{1,11})\s*[!.]*\s*$", prompt)      # "..., Priya!"
    if m and m.group(1).upper() not in STOP:
        return m.group(1).upper()
    return None


def interpret_offline(prompt: str, has_image: bool = False, diameter_mm: float | None = None,
                      d_range: tuple[float, float] = D_RANGE) -> DesignSpec:
    p = prompt.strip()
    low = p.lower()
    text, icons = [], []
    q = re.search(r"[\"“']([^\"”']{1,40})[\"”']", p)
    name = _name(p)
    if q:
        words = q.group(1).upper().split()
        line, text = "", []
        for w in words:                                # greedy wrap at 9 chars
            if line and len(line) + 1 + len(w) > 9:
                text.append(line)
                line = w
            else:
                line = (line + " " + w).strip()
        text.append(line)
        text = text[:3]
    else:
        for pat, lines, ic in OCCASIONS:
            if re.search(pat, low):
                text = lines(name)
                icons = [IconSpec(name=a, position=b, size=c) for a, b, c in ic]
                break
    shape_shape = "circle"
    for nm in shapes.NAMES:
        if re.search(rf"\b{nm}[- ]shaped|shaped like an? {nm}\b|\b{nm} pancake", low):
            shape_shape = nm
        elif re.search(rf"\b{nm}s?\b", low) and nm not in [i.name for i in icons]:
            pos = "border" if re.search(r"around|border|rim", low) else ("center" if not text else "top")
            icons.append(IconSpec(name=nm, position=pos, size="large" if not text else "small"))
    D = diameter_mm or 150.0
    if re.search(r"\b(mini|tiny)\b", low):
        D = 90.0
    elif re.search(r"\bsmall\b", low):
        D = 110.0
    elif re.search(r"\b(large|big|huge)\b", low):
        D = d_range[1]
    m = re.search(r"(\d+(?:\.\d+)?)\s*(cm|mm|in|inch)", low)
    if m:
        v = float(m.group(1))
        D = v * {"cm": 10, "mm": 1, "in": 25.4, "inch": 25.4}[m.group(2)]
    use_img = has_image and bool(re.search(r"logo|image|picture|photo|upload|my design", low))
    if not text and not icons and not use_img and has_image:
        use_img = True
    if not text and not icons and not use_img:
        icons = [IconSpec(name="smiley", position="center", size="large")]
    kinds = sum([bool(text), bool(icons), use_img])
    cat = "mixed" if kinds > 1 else ("text" if text else "logo" if use_img else "shape")
    bits = []
    if text:
        bits.append("'" + " ".join(text) + "'")
    if icons:
        bits.append(" and ".join(f"a {i.name}" + (" border" if i.position == "border" else "") for i in icons[:2]))
    if use_img:
        bits.append("your uploaded image")
    expl = "I'll draw " + " with ".join(bits) + f" on a {D:.0f} mm pancake. (offline mode - no LLM connected)"
    spec = DesignSpec(category=cat, title=" ".join(text) or (icons[0].name if icons else "logo"),
                      text_lines=text, icons=icons[:3], pancake_shape=shape_shape, diameter_mm=D,
                      image_id="__uploaded__" if use_img else None, explanation=expl)
    return spec.validated()


def llm_configured() -> bool:
    """True only when an engineer has set a key. Without one, the anthropic library is never
    imported (it adds ~40 MB to the server) and nothing is logged on every request."""
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


def interpret(prompt: str, has_image: bool = False, diameter_mm: float | None = None,
              allow_llm: bool = True, d_range: tuple[float, float] = D_RANGE) -> tuple[DesignSpec, str]:
    """Returns (spec, source) where source is 'claude' or 'offline'."""
    if allow_llm and llm_configured():
        try:
            return interpret_with_claude(prompt, has_image, diameter_mm, d_range), "claude"
        except Exception as e:                       # no key, no network, refusal, bad output...
            log.warning("LLM unavailable (%s: %s); using offline parser", type(e).__name__, e)
    return interpret_offline(prompt, has_image, diameter_mm, d_range), "offline"
