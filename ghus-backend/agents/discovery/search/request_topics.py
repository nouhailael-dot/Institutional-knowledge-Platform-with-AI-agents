"""What a one-line request is about, as the organizations it wants describe themselves.

16 Dec 2026 (GHUS): "Startups and Companies working on battery sustainability and
production for electrical cars" was searched as the title's own word chunks
("battery sustainability", "production for electrical cars") with fixed endings
("funding award", "programs"). The results were news about government grants and
lists, and only two companies reached Review, while many such companies exist.

One small model call now turns a request that gave no topics of its own into the
specific subjects those organizations name on their own websites ("lithium-ion battery
recycling", "EV battery cell manufacturing", ...). They become the request's topics for
the whole run: its searches, the page check and the names taken from lists. A request
whose person gave topics keeps them; a failed call leaves the request as it was.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace

from agents.common import um6p_profile

logger = logging.getLogger(__name__)

MIN_TOPICS, MAX_TOPICS = 3, 8
MAX_TOPIC_WORDS = 6

_SYSTEM = (
    "You plan a web search for organizations. From the request, list the specific "
    "subjects such organizations name on their OWN websites: technologies, products, "
    "processes or services, in the words of the field (for example 'lithium-ion battery "
    "recycling', 'solid-state battery cells', 'cathode materials'). Cover every part of "
    "the request, most central first. Each subject is 2 to 6 words, never a whole "
    "sentence, never a kind of organization ('startups', 'companies'), never a place, "
    "never funding, policy or news words. Stay inside what the request asks: do not "
    "widen it to neighbouring fields it does not name. When um6p_terms is given, those are "
    "the words UM6P (the university GHUS serves) uses for this field. Use one only when it "
    "names the requested subject itself or a narrower part of it (for a request on battery "
    "storage, 'energy storage' fits and 'green hydrogen' does not), and leave out the rest: "
    "they never add a subject the request does not ask for."
)

_SCHEMA = {
    "type": "object",
    "properties": {
        "topics": {"type": "array", "minItems": MIN_TOPICS, "maxItems": MAX_TOPICS,
                   "items": {"type": "string"}},
    },
    "required": ["topics"],
}

# Words a topic must not be made of alone: kinds, places and search noise.
_NOT_A_TOPIC = re.compile(
    r"^(startups?|compan(y|ies)|organi[sz]ations?|firms?|businesses|manufacturers?|"
    r"united states|usa|us|america|news|funding|grants?)$", re.I)


def clean_topics(items, title: str = "") -> tuple[str, ...]:
    """The model's topics as a request keeps them: short, distinct, not a kind or place."""
    out: list[str] = []
    seen: set[str] = set()
    for item in items or ():
        topic = " ".join(str(item or "").replace('"', "").split()).strip(" .;,")
        if not topic or len(topic.split()) > MAX_TOPIC_WORDS or _NOT_A_TOPIC.match(topic):
            continue
        key = topic.casefold()
        if key not in seen:
            seen.add(key)
            out.append(topic)
    return tuple(out[:MAX_TOPICS])


def plan_topics(llm_client, request, sector_names=()) -> tuple[str, ...]:
    """The request's subjects (see the module note); empty when the call gives none."""
    asked = {"request": request.title,
             "description": getattr(request, "brief", None) or "",
             "sectors": list(sector_names) or list(request.sector_codes)}
    # 18 Dec 2026: UM6P's own words for the request's field (agents/common/um6p_profile),
    # given only when the request is in one of UM6P's themes. Guidance, never a topic
    # by itself: the model keeps only those that fit the request.
    terms = um6p_profile.terms_for(request.sector_codes,
                                   f"{request.title} {asked['description']}")
    if terms:
        asked["um6p_terms"] = list(terms)
    answer = llm_client.extract_with_tool(
        system=_SYSTEM,
        user=json.dumps(asked, ensure_ascii=False),
        tool_name="record_search_topics",
        tool_description="The specific subjects the requested organizations work on.",
        input_schema=_SCHEMA,
        max_tokens=400,
    ) or {}
    return clean_topics(answer.get("topics"), request.title)


def with_planned_topics(request, llm_client, *, sector_names=(), stats=None):
    """The request with planned topics, when it is an organization request that gave
    none; otherwise, or when planning fails, the request as it is."""
    if (request is None or getattr(request, "entity", "actor") != "actor"
            or request.focus_terms or llm_client is None):
        return request
    try:
        topics = plan_topics(llm_client, request, sector_names)
    except Exception as exc:  # noqa: BLE001 - the request's own words still search
        if type(exc).__name__ == "CostLimitExceeded":
            raise
        logger.warning("request topic planning failed: %s", exc)
        if stats is not None:
            stats["request_topics_error"] = f"{type(exc).__name__}: {exc}"[:200]
        return request
    if len(topics) < MIN_TOPICS:
        return request
    if stats is not None:
        stats["request_topics_planned"] = list(topics)
    return replace(request, focus_terms=topics)
