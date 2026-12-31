"""Actor discovery scoped to what a person asked for.

The weekly actor sweep chose its own targets: the thinnest existing hubs, every
actor type, every week. Discovery now runs only for a request made on the
Discovery page - "for three months, keep me updated on energy actors in the
Northeast, especially battery storage" - and everything a run does is derived
from that request:

  * the search queries   - the request's sub-topic terms (or its topic) in its
                           area, across actor types; no other hub or sector
  * the quality gates    - an actor outside the requested sector or area is
                           rejected; one that never mentions the sub-topic is
                           held for review rather than accepted
  * the topic it is for  - the requested topic, not whichever hub a query hit
  * how much it may add  - at most ``max_new_actors_per_run`` per run

Nothing here writes. A request is read from ``actor_update_subscription``
(migrations 540/550) and turned into queries and a scope.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from agents.common.geography import REGION_STATES, STATE_NAMES, normalize_state
from agents.discovery.search.actor_quality import Scope

# What each use case looks like as a search, when the request names one theme.
_USE_CASE_TEMPLATES = (
    "{theme} research center {geo}",
    "{theme} accelerator program {geo}",
    "{theme} industry partnership {geo}",
    "{theme} pilot project {geo}",
    "{theme} innovation hub {geo}",
)
# Technical synonyms and closely related terms for GHUS topics (6 Nov 2026).
# They only ever add searches AFTER the request's own words (in the room the
# request's own grid leaves, or in place of a search an earlier run of the same
# request already made), and only for a topic the request itself names: a
# search never drifts to a topic it did not ask for.
TOPIC_SYNONYMS: dict[str, tuple[str, ...]] = {
    # sectors, by name
    "agriculture": ("agtech", "precision agriculture", "crop science"),
    "water": ("water treatment", "desalination", "water reuse"),
    "artificial intelligence": ("machine learning", "applied AI"),
    "energy transition": ("renewable energy", "energy storage", "grid modernization"),
    "mining": ("critical minerals", "mineral processing"),
    "specialty chemicals": ("green chemistry", "industrial chemistry"),
    "healthcare": ("digital health", "biomedical innovation"),
    "sustainability": ("climate tech", "circular economy"),
    # frequent sub-topics
    "battery storage": ("energy storage", "grid-scale batteries"),
    "energy storage": ("battery storage", "long-duration storage"),
    "critical minerals": ("rare earth elements", "lithium extraction"),
    "carbon capture": ("CCUS", "direct air capture"),
    "desalination": ("brackish water treatment", "membrane desalination"),
    "green hydrogen": ("clean hydrogen", "electrolysis"),
    "hydrogen": ("clean hydrogen", "fuel cells"),
    "precision agriculture": ("smart farming", "agtech"),
    "fertilizer": ("crop nutrition", "soil fertility"),
    "fertilizers": ("crop nutrition", "soil fertility"),
    "phosphate": ("phosphorus", "phosphate fertilizer"),
    "water reuse": ("wastewater recycling", "water recycling"),
    "wastewater": ("wastewater treatment", "water reuse"),
    "ai in healthcare": ("clinical AI", "medical machine learning"),
    "machine learning": ("artificial intelligence", "deep learning"),
    "soil health": ("regenerative agriculture", "soil carbon"),
    "food security": ("agricultural resilience", "food systems"),
    "solar": ("photovoltaics", "solar energy"),
    "geothermal": ("geothermal energy", "enhanced geothermal"),
    "climate adaptation": ("climate resilience", "adaptation planning"),
}


def theme_synonyms(themes) -> list[str]:
    """Synonyms of the request's own topics, none repeating a topic it named."""
    named = {str(t).casefold().strip() for t in themes}
    out: list[str] = []
    for theme in themes:
        for synonym in TOPIC_SYNONYMS.get(str(theme).casefold().strip(), ()):
            if synonym.casefold() not in named and synonym not in out:
                out.append(synonym)
    return out


# Actor types that read naturally in a search; the full enum still drives
# classification later.
_QUERY_ACTOR_TYPES = (
    "university", "research institute", "startup", "company", "nonprofit",
    "accelerator", "government agency", "investor",
)


# The kind of organization a request names in its title or sub-topics, and the
# words a search uses for it (4 Nov 2026: "AI in healthcare research centers"
# was searched as "investor ...", "startup ...", and returned an investor).
_REQUESTED_KINDS = (
    (r"\bnational lab(oratory|oratories|s)?\b", ("national laboratory",)),
    (r"\bresearch (center|centre|institute|lab)s?\b|\blab(oratory|oratories|s)?\b|\binstitutes?\b",
     ("research center", "research institute")),
    (r"\buniversit(y|ies)\b|\bcolleges?\b|\bdepartments?\b|\bacademic\b", ("university",)),
    (r"\bstart-?ups?\b", ("startup",)),
    (r"\bcompan(y|ies)\b|\bfirms?\b|\bmanufacturers?\b|\bcorporations?\b|\bindustry\b",
     ("company",)),
    (r"\bhospitals?\b|\bhealth systems?\b|\bmedical cent(er|re)s?\b|\bclinics?\b",
     ("hospital", "medical center")),
    (r"\baccelerators?\b|\bincubators?\b", ("accelerator", "incubator")),
    (r"\binvestors?\b|\bventure capital\b|\bvc firms?\b|\bfunds?\b", ("investor",)),
    (r"\bgovernment\b|\bagenc(y|ies)\b|\bpublic authorit(y|ies)\b", ("government agency",)),
    (r"\bnon-?profits?\b|\bfoundations?\b", ("nonprofit", "foundation")),
    (r"\bassociations?\b|\bconsortia\b|\bconsortiums?\b|\bnetworks?\b", ("association",)),
)


def requested_kinds(request) -> tuple[str, ...]:
    """The search words for the kinds of organization a request names; () for any."""
    import re

    text = " ".join([str(getattr(request, "title", "") or ""),
                     *[str(t) for t in getattr(request, "focus_terms", ()) or ()]]).casefold()
    kinds: list[str] = []
    for pattern, words in _REQUESTED_KINDS:
        if re.search(pattern, text):
            kinds += [w for w in words if w not in kinds]
            if pattern.startswith(r"\bnational lab"):
                text = re.sub(pattern, " ", text)   # a national lab is not also a lab
    return tuple(kinds)


COMPANY_SUFFIXES = ("technology", "manufacturing facility", "products", "pilot plant")


def _kind_query(actor_type: str, theme: str, geo: str) -> str:
    """'research center healthcare AI Massachusetts', never the kind said twice."""
    said = set(theme.casefold().split())
    words = actor_type if not set(actor_type.casefold().split()) <= said else ""
    return " ".join(f"{words} {theme} {geo}".split())


# Words of a request's title that say how or where to search, or what kind of
# organization, not what it works on (15 Dec 2026).
_TITLE_FILLER = re.compile(
    r"^(please\s+)?(find|search|look\s+for|list|show|identify|map|track)(\s+(me|us|all|any|the))*\s+"
    r"|\b(that|which|who)\s+(are\s+)?(work|works|working|focus|focuses|focused|specializ\w*)\s+(on|in)\b"
    r"|\b(working|focused|focusing|specializing|active|involved|engaged)\s+(on|in|with)\b"
    r"|\b(organi[sz]ations?|groups?|entities|actors?|players?|programs?)\b"
    r"|\b(based|located|headquartered)\s+in\b",
    re.I)


_REGION_WORDS = (r"north\s*east|mid[-\s]?atlantic|south\s*east|mid\s*west|great lakes|south[-\s]central|"
                 r"gulf coast|gulf|mountain west|west coast|pacific northwest|pacific|new england|"
                 r"south\s*west|north\s*west")


def terms_from_title(title: str, states=(), limit: int = 8) -> list[str]:
    """What a one-line request works on, from its own words (15 Dec 2026).

    "University research centers and institutes in Texas working on agricultural water
    management, irrigation efficiency and water reuse for farming" was searched as
    "university water Texas": the form takes search terms only from a brief's later
    lines, so a one-line request reached the search with none, and the run brought
    back any water organization in Texas. The kinds of organization and the places are
    dropped here (the search adds them itself); the topics are kept as written."""
    text = f" {title or ''} "
    for pattern, _words in _REQUESTED_KINDS:
        text = re.sub(pattern, " ", text, flags=re.I)
    places = [STATE_NAMES.get(code, code) for code in states or ()] + list(states or ())
    for place in sorted({p for p in places if p}, key=len, reverse=True):
        text = re.sub(rf"\b(in|across|within|throughout|of)?\s*(the\s+state\s+of\s+)?{re.escape(place)}\b",
                      " ", text, flags=re.I)
    text = re.sub(r"\b(in|across)\s+(the\s+)?(united states|u\.s\.a?\.?|usa|us)\b", " ", text, flags=re.I)
    text = re.sub(r"\b((in|across|within|throughout)\s+)?(the\s+)?(" + _REGION_WORDS + r")(\s+(region|states))?\b",
                  " ", text, flags=re.I)
    terms: list[str] = []
    for part in re.split(r"[,;:•]|\s+[-–—]\s+|\s+and\s+|\s+or\s+|\s+&\s+", text, flags=re.I):
        part = _TITLE_FILLER.sub(" ", part)
        part = " ".join(part.split())
        part = re.sub(r"^(of|on|for|in|about|with|the|a|an|to)\s+", "", part, flags=re.I)
        part = re.sub(r"\s+(of|on|for|in|the|to|and|or)$", "", part, flags=re.I).strip()
        if re.search(r"[a-z]{3,}", part, re.I) and part.casefold() not in {t.casefold() for t in terms}:
            terms.append(part)
    return terms[:limit]


class DiscoveryRequestError(ValueError):
    """A request cannot be turned into a scoped discovery run."""


@dataclass(frozen=True)
class DiscoveryRequest:
    subscription_id: str
    title: str
    sector_codes: tuple[str, ...]
    focus_terms: tuple[str, ...] = ()
    states: tuple[str, ...] = ()
    region_code: str | None = None
    city: str | None = None
    max_new_actors: int = 10
    # Event and people requests (migration 580). An actor request leaves them
    # at their defaults and runs exactly as before.
    entity: str = "actor"
    date_from: date | None = None
    date_to: date | None = None
    event_types: tuple[str, ...] = ()
    institution: str | None = None
    role: str | None = None
    # 14 Dec 2026 (agent optimization 2.1, 4.3): a People request's whole description
    # and every criterion read from it, for scoring - (key, items) pairs.
    brief: str | None = None
    criteria: tuple[tuple[str, tuple[str, ...]], ...] = ()
    # Is a kept candidate already a record in the Directory? Set by the runner (30 Dec 2026).
    already_known: Callable[[object], bool] | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.entity not in ("actor", "event", "person"):
            raise DiscoveryRequestError(f"unknown discovery entity {self.entity!r}")
        if not self.sector_codes:
            raise DiscoveryRequestError(
                "a discovery request needs a topic; an area alone is the unscoped sweep"
            )
        if self.max_new_actors < 1:
            raise DiscoveryRequestError("max_new_actors must be at least 1")

    @classmethod
    def from_subscription(
        cls, subscription, *, topic_codes: Mapping[str, str] | None = None
    ) -> DiscoveryRequest:
        """Build from an ``agents.collection.subscriptions.Subscription``.

        ``topic_codes`` maps topic_id -> code; topics mirror sectors one-to-one
        (AGRI, AI, ... WATER), so a request made by topic searches that sector.
        """

        codes = [str(code).upper() for code in subscription.sector_codes]
        for topic_id in subscription.topic_ids:
            code = (topic_codes or {}).get(str(topic_id))
            if code is None:
                raise DiscoveryRequestError(f"unknown topic {topic_id}")
            codes.append(code.upper())
        state = normalize_state(subscription.state_code) if subscription.state_code else None
        if subscription.state_code and state is None:
            raise DiscoveryRequestError(f"unknown state {subscription.state_code!r}")
        region = (subscription.region_code or "").strip() or None
        if region and region not in REGION_STATES:
            raise DiscoveryRequestError(f"unknown region {region!r}")
        states = (state,) if state else REGION_STATES.get(region or "", ())
        options = dict(getattr(subscription, "discovery_options", None) or {})

        def day(key: str) -> date | None:
            return date.fromisoformat(str(options[key])) if options.get(key) else None

        return cls(
            subscription_id=str(subscription.subscription_id),
            title=(subscription.title or "").strip() or "Discovery request",
            sector_codes=tuple(dict.fromkeys(codes)),
            focus_terms=tuple(
                term.strip() for term in subscription.focus_terms if term.strip()
            ),
            states=tuple(states),
            region_code=region,
            city=(subscription.city or "").strip() or None,
            max_new_actors=int(subscription.max_new_actors_per_run),
            entity=str(getattr(subscription, "discovery_entity", None) or "actor"),
            date_from=day("date_from"),
            date_to=day("date_to"),
            event_types=tuple(str(t) for t in options.get("event_types") or ()),
            institution=" ".join(str(options.get("institution") or "").split()) or None,
            role=" ".join(str(options.get("role") or "").split()) or None,
            brief=" ".join(str(options.get("brief") or "").split()) or None,
            criteria=tuple(
                (str(key), tuple(str(item) for item in items if str(item).strip()))
                for key, items in dict(options.get("criteria") or {}).items()
                if isinstance(items, list)),
        )

    def scoring_context(self) -> dict[str, object]:
        """What was asked, in full, for the page scorer (agent optimization 4.2, 4.3):
        the scorer judges each page against all of it, not only the searched themes."""
        # The topics searched for: the form's terms, else the title's own (15 Dec 2026).
        topics = list(self.focus_terms) or (terms_from_title(self.title, self.states)
                                            if self.entity == "actor" else [])
        context: dict[str, object] = {"title": self.title,
                                      "topics": topics,
                                      "sectors": list(self.sector_codes)}
        if self.states:
            context["places"] = list(self.states)
        if self.city:
            context["city"] = self.city
        if self.entity != "person":
            # 15 Dec 2026: every request is judged against all it states - its own
            # description and criteria too, not only a People request's.
            context.update({**{key: list(items) for key, items in self.criteria},
                            **({"description": self.brief} if self.brief else {})})
        if self.entity == "event":
            context.update({
                "date_from": self.date_from.isoformat() if self.date_from else None,
                "date_to": self.date_to.isoformat() if self.date_to else None,
                "event_types": list(self.event_types)})
        if self.entity == "person":
            context.update({"role": self.role, "institution": self.institution,
                            **{key: list(items) for key, items in self.criteria},
                            **({"description": self.brief} if self.brief else {})})
        return {k: v for k, v in context.items() if v not in (None, "", [], ())}

    def quality_scope(self) -> Scope:
        return Scope(
            sector_codes=self.sector_codes,
            states=self.states,
            region_code=self.region_code,
            focus_terms=self.focus_terms,
        )

    def geographies(self) -> list[str]:
        """Search geography: the city if given, else each state by name, else the US."""

        if self.city and len(self.states) == 1:
            return [f"{self.city} {STATE_NAMES.get(self.states[0], self.states[0])}"]
        names = [STATE_NAMES.get(code, code) for code in self.states]
        return names or ["United States"]

    def themes(self, sectors: Sequence[Mapping[str, str]]) -> list[str]:
        """The sub-topic terms if given; otherwise the requested sectors by name."""

        if self.focus_terms:
            return list(self.focus_terms)
        names = {str(s.get("code") or "").upper(): str(s.get("name") or "") for s in sectors}
        if self.entity == "actor":
            # A one-line request's own words, when the form sent no terms (15 Dec 2026);
            # a word that only names its sector ("Energy actors") leaves the sector's name.
            sector_words = {w for code in self.sector_codes
                            for w in re.findall(r"[a-z]+", f"{code} {names.get(code, '')}".casefold())}
            from_title = [t for t in terms_from_title(self.title, self.states)
                          if not set(re.findall(r"[a-z]+", t.casefold())) <= sector_words]
            if from_title:
                return from_title
        names = {str(s.get("code") or "").upper(): str(s.get("name") or "") for s in sectors}
        return [
            names.get(code, code).lower() for code in self.sector_codes if names.get(code, code)
        ]

    def search_themes(self, sectors: Sequence[Mapping[str, str]]) -> list[str]:
        """The themes as they are searched. A single word is never searched alone: a request
        on "clean hydrogen" and "electrolysis" brought back schools of hair-removal
        electrolysis (31 Dec 2026). It is searched with its sector: "electrolysis energy"."""
        themes = self.themes(sectors)
        names = {str(s.get("code") or "").upper(): str(s.get("name") or "") for s in sectors}
        beside = next((names[c].lower() for c in self.sector_codes if names.get(c)), "")
        return [theme if len(theme.split()) > 1 else
                " ".join([theme, *(w for w in beside.split() if w.casefold() not in theme.casefold()
                                   and w.isalnum())])
                for theme in themes]

    def describe(self) -> dict[str, object]:
        described: dict[str, object] = {
            "subscription_id": self.subscription_id,
            "title": self.title,
            "sector_codes": list(self.sector_codes),
            "focus_terms": list(self.focus_terms),
            "states": list(self.states),
            "region_code": self.region_code,
            "city": self.city,
            "max_new_actors": self.max_new_actors,
        }
        if self.entity != "actor":
            described.update({
                "entity": self.entity,
                "date_from": self.date_from.isoformat() if self.date_from else None,
                "date_to": self.date_to.isoformat() if self.date_to else None,
                "event_types": list(self.event_types),
                "institution": self.institution,
                "role": self.role,
            })
        return described


def request_actor_queries(
    request: DiscoveryRequest,
    sectors: Sequence[Mapping[str, str]],
    *,
    actor_types: Iterable[str] = _QUERY_ACTOR_TYPES,
    max_queries: int = 24,
    rotation_seed: int = 0,
) -> tuple[list[str], dict[str, object]]:
    """Queries for one request: theme x actor type x place, then use cases.

    The grid is walked so every theme and every place is reached before any
    combination repeats; a cap therefore trims depth, never a whole theme or a
    whole state. Rotation varies the order from run to run so a recurring
    request does not ask the same twenty questions every time.
    """

    if max_queries <= 0:
        raise DiscoveryRequestError("max_queries must be positive")
    themes = request.search_themes(sectors)
    geos = request.geographies()
    # A request that names the kind of organization it wants is searched for that
    # kind only; otherwise every kind is, as before.
    asked = requested_kinds(request)
    types = list(asked) if asked else [t for t in actor_types if str(t).strip()]
    # Words that steer a search toward the asked kind's own pages. For companies and
    # startups, what they make and run (16 Dec 2026: "funding award" and "programs" brought
    # news of government grants, not companies).
    suffixes = (COMPANY_SUFFIXES if asked and asked[0] in ("company", "startup")
                else ("programs", "industry partnership", "funding award", "pilot project"))
    if not themes or not types:
        raise DiscoveryRequestError("a request produced no searchable theme")

    # Every kind with every place, both turning at each step so a cap trims depth,
    # never a whole state.
    pairs: list[tuple[int, int]] = []
    r = 0
    while len(pairs) < len(types) * len(geos) and r < 4 * len(types) * len(geos) + 4:
        pair = ((r + rotation_seed) % len(types),
                (r + r // (len(types) * len(geos)) + rotation_seed) % len(geos))
        if pair not in pairs:
            pairs.append(pair)
        r += 1
    pairs += [(k, g) for k in range(len(types)) for g in range(len(geos)) if (k, g) not in pairs]

    def walk(topics):
        # Every topic in turn, each with every kind and place before any repeats
        # (15 Dec 2026: with three topics and three kinds the old walk repeated the
        # same three pairs, so nine searches became three).
        return [(topic, types[pairs[(p + t) % len(pairs)][0]], geos[pairs[(p + t) % len(pairs)][1]])
                for p in range(len(pairs)) for t, topic in enumerate(topics)]

    grid = walk(themes)
    # Then the topics' synonyms, in the room the request's own words leave.
    synonyms = theme_synonyms(themes)
    grid += walk(synonyms) if synonyms else []
    use_case_budget = max(1, max_queries // 4)
    grid_budget = max_queries - use_case_budget

    queries: list[str] = []
    plan: list[dict[str, object]] = []
    seen: set[str] = set()
    for theme, actor_type, geo in grid:
        if len(queries) >= grid_budget:
            break
        query = _kind_query(actor_type, theme, geo)
        if query.casefold() in seen:
            continue
        seen.add(query.casefold())
        queries.append(query)
        plan.append({"query": query, "request_title": request.title, "theme": theme,
                     "geography": geo, "actor_type": actor_type})

    use_case_queries: list[str] = []
    use_case_plan: list[dict[str, object]] = []
    count = len(suffixes) if asked else len(_USE_CASE_TEMPLATES)
    for index in range(len(themes) * count * len(geos)):
        if len(use_case_queries) >= use_case_budget:
            break
        theme = themes[index % len(themes)]
        geo = geos[(index + rotation_seed) % len(geos)]
        if asked:
            # The asked kind, said once: "critical minerals research center funding award AZ".
            suffix = suffixes[(index + rotation_seed) % count]
            if set(suffix.casefold().split()) & set(theme.casefold().split()):
                # Never a word twice: "cell manufacturing manufacturing facility".
                suffix = next((s for s in suffixes
                               if not set(s.casefold().split()) & set(theme.casefold().split())), "")
            query = _kind_query(asked[0], theme, f"{suffix} {geo}")
        else:
            template = _USE_CASE_TEMPLATES[(index + rotation_seed) % count]
            query = " ".join(template.format(theme=theme, geo=geo).split())
        if query.casefold() in seen:
            continue
        seen.add(query.casefold())
        use_case_queries.append(query)
        use_case_plan.append({"query": query, "request_title": request.title, "theme": theme,
                              "geography": geo, "query_type": "use_case"})

    return queries, {
        "discovery_request": request.describe(),
        "actor_types": types,
        "requested_kinds": list(asked),
        "actor_type_enum": [],
        "query_grid_size": len(grid),
        "selected_hubs": [],
        "distinct_hubs_covered": 0,
        "query_plan": plan,
        "use_case_queries": use_case_queries,
        "use_case_query_plan": use_case_plan,
        "use_case_query_count": len(use_case_queries),
    }


def page_outside_request(candidate) -> str | None:
    """Why a kept page is not what the request asked for, from the page scorer's own
    checks (15 Dec 2026): U.S. Geological Survey, El Paso Water and a national research
    hub were held in Review, and their pages paid for, on a request for university
    research centers. Only a requirement the page plainly fails ("no"), or a page that is
    no organization's; "unclear" still goes to a person."""
    get = candidate.get if isinstance(candidate, dict) else lambda k: getattr(candidate, k, None)
    checks = (get("record_preview") or {}).get("request_checks") or {}
    if checks.get("identity") == "not_an_organisation":
        return "Not kept: the page is not an organization's."
    unmet = [r["requirement"] for r in checks.get("requirements") or []
             if isinstance(r, dict) and r.get("met") == "no" and r.get("requirement")]
    if unmet:
        return ("Not kept: it does not meet the request (" + "; ".join(unmet))[:300] + ")."
    return None


def apply_new_actor_cap(candidates, cap: int, *, noun: str = "actors", already_known=None):
    """Keep at most ``cap`` candidates that would reach the map or the queue.

    What the request did not ask for, and what the Directory already holds
    (``already_known``), rank last: they are set aside later, so they never take
    the place of a new record (30 Dec 2026: a request for one university hydrogen
    center kept an undergraduate programme, held back an electrochemistry
    institute that matched, and added nothing).
    Accepted candidates rank first, then review candidates, each by engagement
    priority and then relevance. The
    rest keep their score and evidence on the candidate row but get no band, so
    they are neither created nor queued; their reason says why. Returns the new
    list (same order as given) and how many were held back.
    """

    from dataclasses import replace

    live = [c for c in candidates if c.score_band in ("auto_high", "review")]

    def priority(c) -> float:
        # GHUS engagement priority orders the kept set; it never excludes.
        return float((getattr(c, "score_breakdown", None) or {}).get("priority_score", 0.0))

    def set_aside(c) -> bool:
        return bool(page_outside_request(c)) or bool(already_known and already_known(c))

    ranked = sorted(
        live,
        key=lambda c: (set_aside(c), c.score_band != "auto_high", -priority(c), -float(c.fit_score or 0.0),
                       c.url),
    )
    keep = {c.candidate_id for c in ranked[:cap]}
    held = 0
    result = []
    for candidate in candidates:
        if candidate.score_band in ("auto_high", "review") and candidate.candidate_id not in keep:
            held += 1
            result.append(replace(
                candidate,
                score_band=None,
                triage_verdict="capped",
                triage_reason=(
                    f"Held back: this request adds at most {cap} new {noun} per run, "
                    f"and {cap} stronger candidates were found. "
                    + (candidate.triage_reason or "")
                ).strip(),
            ))
        else:
            result.append(candidate)
    return result, held


# ------------------------------------------------------------ events and people
#
# The same request, for events or people. Queries come only from what was
# asked - the topic or sub-topics, the event types or the role and institution,
# the area and the dates - never from the hub grid the automatic runs use.

# The event types a request may choose (agents/collection/subscriptions.py);
# all of them when it names none. The query cap keeps the search bounded.
_DEFAULT_EVENT_TYPES = ("conference", "summit", "symposium", "forum", "training")
_DEFAULT_ROLES = ("researcher", "director")


def _years(request: DiscoveryRequest, today: date) -> str:
    start = request.date_from or today
    end = request.date_to or date(start.year + 1, start.month, 1)
    return " ".join(str(y) for y in range(start.year, end.year + 1)[:3])


def request_event_queries(
    request: DiscoveryRequest,
    sectors: Sequence[Mapping[str, str]],
    *,
    today: date,
    max_queries: int = 24,
) -> tuple[list[str], dict[str, object]]:
    """Theme x event type x place, in the requested years; then official pages.

    Every theme and place is reached before a combination repeats, as for
    actors. A quarter of the budget asks for the event's own site, so an
    official source is found before a listing page.
    """
    if max_queries <= 0:
        raise DiscoveryRequestError("max_queries must be positive")
    themes = request.search_themes(sectors)
    if not themes:
        raise DiscoveryRequestError("a request produced no searchable theme")
    types = list(request.event_types or _DEFAULT_EVENT_TYPES)
    geos = request.geographies()
    years = _years(request, today)
    # A quarter for official sites - no more than there are theme and type pairs.
    official_budget = max(1, min(max_queries // 4, len(themes) * len(types)))
    queries: list[str] = []
    plan: list[dict[str, object]] = []
    seen: set[str] = set()

    def add(query: str, **meta) -> None:
        query = " ".join(query.split())
        if query.casefold() not in seen:
            seen.add(query.casefold())
            queries.append(query)
            plan.append({"query": query, "request_title": request.title, **meta})

    # Every combination, places and themes first: a cap trims event types,
    # never a whole theme or place. (Indexing all three lists by one counter
    # repeated pairs whenever two lists had the same length.)
    combos = [(theme, kind, geo) for kind in types for geo in geos for theme in themes]
    for theme, kind, geo in combos:
        if len(queries) >= max_queries - official_budget:
            break
        add(f"{theme} {kind} {geo} {years}", theme=theme, event_type=kind, geography=geo)
    for i in range(len(themes) * len(types)):
        if len(queries) >= max_queries:
            break
        theme, kind = themes[i % len(themes)], types[(i // len(themes)) % len(types)]
        add(f"{theme} {kind} {years} official site registration",
            theme=theme, event_type=kind, query_type="official_source")
    # Then the topics' synonyms, in the room the request's own words and the
    # official-site searches leave (6 Nov 2026).
    for theme, kind, geo in [(t, k, g) for k in types for g in geos
                             for t in theme_synonyms(themes)]:
        if len(queries) >= max_queries:
            break
        add(f"{theme} {kind} {geo} {years}", theme=theme, event_type=kind, geography=geo,
            query_type="synonym")
    return queries, {"discovery_request": request.describe(), "query_plan": plan}


def request_person_queries(
    request: DiscoveryRequest,
    sectors: Sequence[Mapping[str, str]],
    *,
    max_queries: int = 24,
) -> tuple[list[str], dict[str, object]]:
    """Expertise x role x institution or place, worded to reach official profiles.

    "profile", "faculty" and "biography" bring institutional pages ahead of
    news and lists; a name in an article is never enough on its own.
    """
    if max_queries <= 0:
        raise DiscoveryRequestError("max_queries must be positive")
    themes = request.search_themes(sectors)
    if not themes:
        raise DiscoveryRequestError("a request produced no searchable theme")
    roles = [request.role] if request.role else list(_DEFAULT_ROLES)
    places = [request.institution] if request.institution else request.geographies()
    shapes = ("{role} {theme} {place} profile", "{theme} {role} {place} faculty",
              "{place} {theme} expert biography")
    queries: list[str] = []
    plan: list[dict[str, object]] = []
    seen: set[str] = set()
    for i in range(len(themes) * len(roles) * len(places) * len(shapes)):
        if len(queries) >= max_queries:
            break
        theme, role = themes[i % len(themes)], roles[i % len(roles)]
        place, shape = places[i % len(places)], shapes[(i // len(themes)) % len(shapes)]
        query = " ".join(shape.format(role=role, theme=theme, place=place).split())
        if query.casefold() in seen:
            continue
        seen.add(query.casefold())
        queries.append(query)
        plan.append({"query": query, "request_title": request.title, "theme": theme,
                     "role": role, "place": place})
    return queries, {"discovery_request": request.describe(), "query_plan": plan,
                     "sector_codes_covered": list(request.sector_codes)}


def _day(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def event_outside_request(record: Mapping[str, object], request: DiscoveryRequest) -> str | None:
    """Why an event falls outside what was asked, or None. Unknown is not outside.

    A date or a state the page does not state is left to the quality gates
    (missing, not out of scope).
    """
    start = _day(record.get("start_date"))
    if start and request.date_from and start < request.date_from:
        return (f"It takes place on {start.isoformat()}, before the requested dates "
                f"(from {request.date_from.isoformat()}).")
    if start and request.date_to and start > request.date_to:
        return (f"It takes place on {start.isoformat()}, after the requested dates "
                f"(to {request.date_to.isoformat()}).")
    facts = record.get("facts") if isinstance(record.get("facts"), Mapping) else {}
    online = str((facts or {}).get("format") or "") == "online"
    state = normalize_state(record.get("state")) if record.get("state") else None
    if request.states and state and state not in request.states and not online:
        return f"It takes place in {STATE_NAMES.get(state, state)}, outside the requested area."
    return None


_ORG_WORDS = {"the", "of", "and", "at", "for", "in", "inc", "llc", "ltd", "co"}
# Words that make another institution of a similar name: "Michigan State
# University" is not the "University of Michigan".
_DISTINGUISHING = {"state", "tech", "technological", "technology", "institute", "college",
                   "polytechnic", "community", "medical", "northern", "southern", "eastern",
                   "western", "central", "christian", "baptist", "methodist"}


def _org_tokens(value: object) -> set[str]:
    import re

    return {w for w in re.findall(r"[a-z0-9]+", str(value or "").lower())
            if w not in _ORG_WORDS and len(w) > 2}


def person_outside_request(record: Mapping[str, object], request: DiscoveryRequest) -> str | None:
    """Why a person falls outside what was asked: another institution. Unknown is not outside."""
    if not request.institution or not record.get("affiliation"):
        return None
    asked, stated = _org_tokens(request.institution), _org_tokens(record.get("affiliation"))
    if asked and (not asked <= stated or (stated - asked) & _DISTINGUISHING):
        return (f"Works at {record.get('affiliation')}, not at the requested "
                f"{request.institution}.")
    return None
