"""Architecture V2 actor light-pull contract, independent of production DB schema."""
import re
from urllib.parse import urlsplit

from src.datafeed import contract
from src.map_agent.search_backend import canonical_url
from src.review import taxonomy

NOT_APPLICABLE = 'Not Applicable'
NOT_CLASSIFIED = 'Not classified'
# The 12 categories and their category types, worded exactly as in the intern
# guide "Actor Mapping: Categories, Category Types, and Link Types".
CATEGORY_TYPES = {
    'University / Academic Institution': [
        'Main Institution', 'Department', 'College / School', 'Research Lab / Center',
        'Tech Transfer Office', 'Professional / Executive Education', 'Accelerator / Incubator',
        'Medical School', 'Applied Facility / Testbed / Field Site', 'Extension / Outreach Program'],
    'Research Center / Institute / Laboratory': [
        'Independent', 'Nonprofit-operated', 'Corporate-operated', 'Government-affiliated'],
    'National Laboratory': [
        'University-Operated / Affiliated', 'Corporate-Operated', 'Consortium-Operated',
        'Government-Direct'],
    'Applied Research Facility / Testbed / Field Site': [
        'Independent', 'Government-operated', 'Corporate-operated', 'Nonprofit-operated'],
    'Hospital / Clinical System / Medical Center': [
        'Independent-Standalone', 'Nonprofit Health System', 'For-Profit Health System',
        'Public or Government Hospital', 'University-Affiliated'],
    'Company / Corporate Organization': [
        'Public Company', 'Private Company', 'SME', 'Subsidiary / Business Unit', 'Joint Venture'],
    'Startup / Emerging Technology Company': [
        'Independent', 'University Spinout', 'Corporate Spinout', 'Accelerator Portfolio Company'],
    'Innovation & Entrepreneurship (E&I) Platform': ['Incubator', 'Accelerator', 'Venture Studio'],
    'Investor / Funding Platform': [
        'Venture Capital Firm', 'Corporate Venture Arm', 'Government Fund',
        'Family Office / Angel Network'],
    'Government Agency / Public Authority': ['Federal', 'State', 'Local / Municipal', 'Public Utility'],
    'Foundation / Nonprofit': [
        'Private Foundation', 'Operating Nonprofit', 'Corporate Foundation', 'Community Foundation'],
    'Association / Consortium / Network': [
        'Trade Association', 'Research Consortium', 'Innovation Consortium',
        'Statewide / Multi-Location Network', 'Professional Network', 'Diaspora Network'],
}
for _types in CATEGORY_TYPES.values():
    _types.append(NOT_APPLICABLE)
CATEGORIES = list(CATEGORY_TYPES)
ALL_CATEGORY_TYPES = list(dict.fromkeys(t for types in CATEGORY_TYPES.values() for t in types))
# The map chooses the category and its type as one pair (16 Dec 2026), "Startup /
# Emerging Technology Company — Independent", so it cannot take another category's type.
PAIR_SEPARATOR = ' — '
CATEGORY_AND_TYPE = [f'{c}{PAIR_SEPARATOR}{t}' for c, types in CATEGORY_TYPES.items() for t in types]


def _split_category_and_type(entity):
    """Set actor_type and category_type from the chosen pair, when there is one."""
    pair = entity.pop('category_and_type', None)
    if not isinstance(pair, str) or PAIR_SEPARATOR not in pair:
        return
    category, _, kind = pair.partition(PAIR_SEPARATOR)
    entity['actor_type'], entity['category_type'] = category.strip(), kind.strip()
# The category facts, named as the Organizations template and the update agent name
# them (24 Nov 2026), so a map fills the same columns: {category label: {key: label}}.
CATEGORY_FACTS: dict[str, dict[str, str]] = {}
for _field in contract.FIELDS['actor']:
    for _code in contract.box_categories(_field):
        CATEGORY_FACTS.setdefault(taxonomy.CATEGORY_LABELS[_code], {})[_field.key] = \
            _field.header.split(': ', 1)[-1]
FACT_KEYS = sorted({k for facts in CATEGORY_FACTS.values() for k in facts})
OTHER_FACT = 'other'

# 16 Dec 2026 (Nouhaila): what a map card asks comes from GHUS's agreed fields file, the
# same list Monitor and Update reads (writer.boxes.agreed_boxes), in the file's words.
# The card's own fields (description, location, technical focus...) keep their place;
# every other agreed field, Recent Activity and Funding Signal included, is a detail
# under its key. CATEGORY_FACTS above stays for the old database's Data Feed save.
from writer.boxes import agreed_boxes  # noqa: E402

MAP_OWN = frozenset({
    'location', 'alternate_names', 'description', 'additional_sectors', 'parent_name',
    'operated_by', 'why_matched', 'current_activities', 'primary_technical_focus',
    'technical_approach', 'international_connection', 'um6p_ocp_connection', 'rankings'})


def _short(label):
    # "Startup: Development Stage" -> "Development Stage": the category is said already.
    return ' / '.join(part.split(': ', 1)[-1] for part in label.split(' / '))


DETAIL_FIELDS: dict[str, dict[str, str]] = {}      # {category label: {key: label}}
DETAIL_WORDS: dict[str, list[tuple[str, str, str]]] = {}   # {category label: [(key, label, definition)]}
COMMON_DETAILS: list[tuple[str, str, str]] = []
for _code, _category in taxonomy.CATEGORY_LABELS.items():
    if _category not in CATEGORY_TYPES:
        continue
    for _box in agreed_boxes(_code):
        if _box['box'] in MAP_OWN:
            continue
        _row = (_box['box'], _short(_box['label']), _box['definition'])
        DETAIL_FIELDS.setdefault(_category, {})[_row[0]] = _row[1]
        if _box['common']:
            if _row[0] not in {r[0] for r in COMMON_DETAILS}:
                COMMON_DETAILS.append(_row)
        else:
            DETAIL_WORDS.setdefault(_category, []).append(_row)
DETAIL_KEYS = sorted({k for facts in DETAIL_FIELDS.values() for k in facts})


def agreed_details_guidance():
    """The agreed fields a card keeps as details, each in the file's own words."""
    common = '; '.join(f'{k} ({label}): {words}' for k, label, words in COMMON_DETAILS)
    own = '\n'.join(f'- {category}: ' + '; '.join(f'{k} ({label}): {words}' for k, label, words in rows)
                    for category, rows in DETAIL_WORDS.items())
    return ('Agreed fields kept in category_details, each under its key, filled only as its '
            'agreed definition says and only from the supplied sources. For every organization: '
            + common + '\nThen only the chosen category\'s own:\n' + own)
# Names used before the intern guide renamed three categories. Saved operation
# replays and older maps still carry them.
LEGACY_CATEGORIES = {
    'Innovation Platform / Incubator / Accelerator / Venture Studio':
        'Innovation & Entrepreneurship (E&I) Platform',
    'Investor / VC / Funding Platform': 'Investor / Funding Platform',
    'Industry Association / Consortium / Network': 'Association / Consortium / Network',
}
REGIONS = {
    'Northeast': 'CT ME MA NH NY RI VT',
    'Mid-Atlantic': 'DE MD NJ PA VA WV DC',
    'Southeast': 'AL FL GA KY MS NC SC TN',
    'Midwest / Great Lakes': 'IL IN IA KS MI MN MO NE ND OH SD WI',
    'South Central / Texas Gulf': 'AR LA OK TX',
    'Mountain West / Rocky Mountain': 'AZ CO ID MT NV NM UT WY',
    'West Coast / Pacific': 'AK CA HI OR WA',
}
STATE_NAMES = 'Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|District of Columbia|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming'.split('|')
STATE_CODES = 'AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY'.split()

def region_for(country, state):
    country = str(country or '').lower().replace('.', '').strip()
    if country not in ('us', 'usa', 'united states', 'united states of america'):
        return ''
    state = str(state or '').strip().lower()
    code = dict(zip((n.lower() for n in STATE_NAMES), STATE_CODES)).get(state, state.upper())
    if state in ('d.c.', 'washington dc', 'washington, d.c.'):
        code = 'DC'
    return next((r for r, codes in REGIONS.items() if code in codes.split()), '')

LIGHT_GUIDANCE = '''For actors use the Architecture V2 light pull only. Assign exactly one supplied category by the organization's main job as it describes itself, never by its funder, sector or fame. Any formal unit run by a university (department, college or school, research lab or center, tech transfer office, executive education, accelerator or incubator, medical school, testbed or field site, extension program) is University / Academic Institution, related "unit of" the university. Research Center, Applied Research Facility and E&I Platform are for independent organizations only. Two exceptions never become University: a hospital or medical center is always Hospital / Clinical System / Medical Center, even when a university runs it; a formally designated national laboratory (on the NSF FFRDC list or chartered as one) is always National Laboratory, even when a university holds the operating contract, related "operated by" the operator. Government funding or agency housing alone is not designation; such a lab is a Research Center. An E&I Platform runs programs or space itself; an Association / Consortium / Network convenes member organizations that run their own. Judge a startup by development stage, not age. Keep distinct units separate, one record each. When the category is genuinely uncertain, still choose the closest one and write a one-line category_note explaining the doubt. Then choose category_and_type: that category with one of its own types, as one pair; when none of its types fits, choose that category's Not Applicable pair and explain why in category_note. Record factual topic-relevant information, never imagined GHUS use or engagement recommendations. Use 1–3 factual description sentences. Record aliases, sector, mapped topic, strong/moderate match with explanation, country/state/city and a multi-location flag. Record a real parent only with evidence, otherwise do not invent one. Relationships distinguish unit of, operated by, member of, portfolio of, spinout of, funded by and collaborates with. Hub assignment is not inferred here.
Put each agreed fact in category_details under its key (listed below with its agreed definition). Category details are concise facts, not full catalogs. Give a startup's development stage only as the startup publishes it, and a national laboratory's formal designation only from an official source. A fact that fits no key uses key 'other'.
Documented Africa/Morocco connections may be captured from supplied sources. No exhaustive grants, programs, publications or people directories. Never estimate TRL. Cite collected sources for factual claims. Unsupported information is omitted, never guessed. Use only supplied evidence.''' + '\n' + agreed_details_guidance()

# An organization's website must be its own (29 Nov 2026): maps saved a blog post
# (FarmWise -> picsellia.com), a database page (Blue River -> cbinsights.com) or
# another organization's site (Florikan -> spinoff.nasa.gov) as "Official website".
# The address must carry the organization's name: a distinctive word of its name or
# other names, or its acronym. Words this common tie an address to no one.
_GENERIC_WORDS = set('''university universities college school institute institution center centre
laboratory laboratories lab labs research department program programs project initiative office
company corporation corp inc llc ltd group holdings national international american united states
global association society foundation network council consortium alliance partnership technology
technologies tech systems solutions services science sciences engineering agricultural agriculture
water energy food health medical environmental sustainable sustainability innovation development
advanced applied next generation the and for of at in on official news'''.split()) | {
    w for n in STATE_NAMES for w in n.lower().split()}
_SMALL = {'of', 'and', 'the', 'for', 'at', 'in', 'on', 'a', 'an', 'de', '&'}
_GENERIC_ACRONYMS = {'ai', 'ml', 'us', 'usa', 'it', 'ag', 'llc', 'inc', 'uc'}
# The university a unit belongs to, as its name says it: "UC Merced", "University of
# California, Davis", "University of Florida".
_CAMPUS = r"((?:San|Santa|Los)\s[A-Z][a-z]+|[A-Z][a-z]+)"
_PARENT_IN_NAME = re.compile(rf"\bUC[\s-]+{_CAMPUS}|\bUniversity of (?:California,?\s+)?{_CAMPUS}")

def _name_keys(entity):
    """Distinctive words and acronyms of an organization's names, lowercase."""
    names = [str(entity.get('name') or '')] + re.split(r'[;,]', str(entity.get('other_names') or ''))
    words, acronyms, initials_of = set(), set(), set()
    for name in names:
        acronyms.update(a.lower() for a in re.findall(r'\(([A-Za-z&]{2,8})\)', name))
        acronyms.update(t.lower() for t in re.findall(r'\b[A-Z][A-Z&]{1,7}\b', name))
        tokens = re.findall(r"[A-Za-z][A-Za-z'-]*", re.sub(r'\([^)]*\)', ' ', name))
        initials = ''.join(t[0] for t in tokens if t.lower() not in _SMALL and t[0].isupper())
        if len(initials) >= 2:
            initials_of.add(initials.lower())
        # Words in brackets count too ("(Wan Du Lab)"); initials do not take them.
        words.update(w for t in re.findall(r"[A-Za-z][A-Za-z'-]*", name) for w in re.split(r"['-]", t.lower())
                     if len(w) >= 3 and w not in _GENERIC_WORDS)
    # A unit's own words, not its university's (29 Nov 2026): the UC Merced Wan Du
    # Lab got vista.ucmerced.edu, another UC Merced institute, through "Merced".
    # The university itself (nothing left once its words are gone) keeps them.
    parent = {w for m in _PARENT_IN_NAME.finditer(' '.join(names)) for g in m.groups() if g
              for w in g.lower().split()}
    for row in entity.get('actor_relationships') or []:
        if isinstance(row, dict) and row.get('relationship') in ('unit of', 'operated by'):
            parent.update(w for w in re.findall(r"[a-z]+", str(row.get('organization_name', '')).lower()))
    if words - parent:
        words -= parent
    acronyms = {a.replace('&', '') for a in acronyms} - _GENERIC_ACRONYMS
    return words, {a for a in acronyms if len(a) >= 2}, initials_of - acronyms - _GENERIC_ACRONYMS

# "Novaphos Inc.", "Mosaic Company": still a one-word name.
_COMPANY_ENDINGS = {'inc', 'llc', 'ltd', 'co', 'corp', 'corporation', 'company', 'the'}
# What may stand around a one-word name in its own address: getarable, verdiag, mosaicco.
_NAME_PREFIXES = ('', 'get', 'try', 'use', 'join', 'go', 'my', 'the', 'hello')

def _is_the_name(part, word):
    return any(part.startswith(pre + word) and len(part) - len(pre + word) <= 3 for pre in _NAME_PREFIXES)

# Country endings a US organization's own site may use: startups take .ai, .io, .co...
# Another country's (.in, .uk, .de) is another organization (29 Nov 2026: Agrisense
# Technologies, a California startup, got agrisensehub.in).
_OPEN_ENDINGS = {'us', 'ai', 'io', 'co', 'ag', 'me', 'tv', 'ly', 'so', 'gg', 'sh', 'to', 'fm', 'cc', 'ws'}

def _is_us(entity):
    country = str(entity.get('country') or '').lower().replace('.', '').strip()
    return country in ('', 'us', 'usa', 'united states', 'united states of america')

def _spells_the_name(part, name):
    """An address made of the name's words or their beginnings, in order, at least two
    of them and one not a common word: floridapoly for Florida Polytechnic University
    (29 Nov 2026). Each beginning has at least three letters."""
    tokens = [t.lower() for t in re.findall(r"[A-Za-z]+", re.sub(r'\([^)]*\)', ' ', name or ''))
              if t.lower() not in _SMALL]
    def walk(rest, i, used, own):
        if not rest:
            return used >= 2 and own
        for j in range(i, len(tokens)):
            word = tokens[j]
            for k in range(len(word), 2, -1):
                if rest.startswith(word[:k]) and walk(rest[k:], j + 1, used + 1,
                                                      own or word not in _GENERIC_WORDS):
                    return True
        return False
    return len(part) >= 6 and walk(part, 0, 0, False)

# A blog, news or press page is never an organization's own website, even on its own
# site (8 Dec 2026: blogs.ifas.ufl.edu was a UF/IFAS unit's website). The same words
# as Data Feed's matching (src/datafeed/matching.py).
_NOT_A_HOMEPAGE = {'blog', 'blogs', 'news', 'newsroom', 'press', 'media', 'stories', 'magazine'}


def website_matches(url, entity):
    """True when the web address carries the organization's own name, and is not a
    blog, news or press page."""
    try:
        parts_of = urlsplit(canonical_url(url))
        host = parts_of.hostname or ''
    except (ValueError, TypeError, AttributeError):
        return False
    first_path = parts_of.path.strip('/').split('/')[0].lower()
    if set(host.lower().split('.')) & _NOT_A_HOMEPAGE or first_path in _NOT_A_HOMEPAGE:
        return False
    ending = host.rsplit('.', 1)[-1].lower()
    if len(ending) == 2 and ending not in _OPEN_ENDINGS and _is_us(entity):
        return False
    labels = [l for l in host.lower().removeprefix('www.').split('.')[:-1] if l]
    if not labels:
        return False
    words, acronyms, initials = _name_keys(entity)
    parts = [p for l in labels for p in [l, *l.split('-')]]
    if any(_spells_the_name(p, str(entity.get('name') or '')) for p in parts):
        return True
    # A one-word name must be the address, or nearly (29 Nov 2026): Verdi got
    # verdichorus.org, a choir, through "verdi" inside "verdichorus".
    tokens = [t.lower() for t in re.findall(r"[A-Za-z][A-Za-z'-]*", re.sub(r'\([^)]*\)', ' ', str(entity.get('name') or '')))
              if t.lower() not in _COMPANY_ENDINGS]
    sole = tokens[0] if len(tokens) == 1 and len(tokens[0]) >= 3 else None
    for word in words:
        if word == sole:
            if any(_is_the_name(p, word) for p in parts):
                return True
            continue
        # A three-letter word only as a whole label ("jin.ucdavis.edu" for Jin Lab).
        if (len(word) >= 4 and any(word in p for p in parts)) or word in parts:
            return True
    # An acronym the name spells out (FIPR, CITRIS) may sit inside a label; initials
    # made from the words (JPL, UCANR, UF) must be the label, or nearly ("ufl").
    for acronym in acronyms:
        if (len(acronym) >= 3 and any(acronym in p for p in parts)) or any(
                p.startswith(acronym) and len(p) <= len(acronym) + 2 for p in parts):
            return True
    # An address may also shorten the initials: kare.ucanr.edu for KAREC.
    return any((p.startswith(i) and len(p) <= len(i) + 2) or (len(p) >= 4 and i.startswith(p))
               for i in initials if len(i) >= 2 for p in parts)

def homepage(url):
    """The site's front page: scheme and host only."""
    parts = urlsplit(canonical_url(url))
    return f'{parts.scheme}://{parts.hostname}/'

def unique_details(details, category=None):
    """One fact per template column, under the template's own name (29 Nov 2026):
    Mosaic showed "Ownership", "Ownership & Size" and "Ownership and scale", the
    same column found by three searches. The most detailed value is kept. A fact
    in 'other' is one per label."""
    names = DETAIL_FIELDS.get(category, {})
    out, seen = [], {}
    for d in details or []:
        if not isinstance(d, dict) or not str(d.get('value') or '').strip():
            continue
        key = d.get('key') or OTHER_FACT
        slot = (key, ' '.join(re.findall(r'\w+', str(d.get('label', '')).casefold()))) if key == OTHER_FACT else key
        name = names.get(key)
        row = {**d, 'label': name[:1].upper() + name[1:]} if name else dict(d)
        if slot not in seen:
            seen[slot] = row
            out.append(row)
        elif len(str(row['value'])) > len(str(seen[slot]['value'])):
            seen[slot].update(value=row['value'])
    return out

def unique_relationships(rows):
    """One line per relationship and organization: FIPR showed "Unit of Florida
    Polytechnic University" three times, once per search that found it."""
    out, seen = [], set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        org = ' '.join(re.findall(r'\w+', re.sub(r'\([^)]*\)', ' ', str(row.get('organization_name', ''))).casefold()))
        key = (str(row.get('relationship', '')).casefold(), org)
        if org and key not in seen:
            seen.add(key)
            out.append(row)
    return out

def _move_bracketed_names(entity):
    """"Mosaic Company (The Mosaic Company / Mosaic Fertilizantes)" is Mosaic Company,
    with two other names (29 Nov 2026). Only a bracket listing names with " / "."""
    name = str(entity.get('name') or '')
    m = re.fullmatch(r'\s*(.+?)\s*\(([^()]+\s/\s[^()]+)\)\s*', name)
    if not m:
        return
    others = [n.strip() for n in m.group(2).split(' / ') if n.strip()]
    known = [n.strip() for n in re.split(r';', str(entity.get('other_names') or '')) if n.strip()]
    entity['name'] = m.group(1)
    entity['other_names'] = '; '.join(dict.fromkeys(known + [n for n in others if n.casefold() != m.group(1).casefold()]))

def _check_category_type(entity):
    """Keep a category type only when it belongs to the record's category."""
    chosen = entity.get('category_type')
    if not chosen:
        entity['category_type'] = NOT_CLASSIFIED
        return
    allowed = CATEGORY_TYPES.get(str(entity.get('actor_type') or '').replace(
        'Corporate Actor', 'Corporate Organization'))
    if allowed is None or chosen in allowed:
        return
    entity['category_type'] = NOT_APPLICABLE
    doubt = f'Category Type "{chosen}" is not a type of {entity.get("actor_type")}.'
    entity['category_note'] = '; '.join(n for n in (entity.get('category_note'), doubt) if n)


def normalize_actor_profile(entity, available):
    """Normalize retained actor fields and source-supported relationships."""
    entity['profile_version'] = 2
    for field in ('record_status', 'ghus_notes', 'verification_history', 'field_evidence',
                  'unsupported_fields', 'hub_status'):
        entity.pop(field, None)
    _split_category_and_type(entity)
    _move_bracketed_names(entity)
    entity['region'] = region_for(entity.get('country'), entity.get('state'))
    if entity.get('website') and not website_matches(entity['website'], entity):
        entity.pop('website')
    elif entity.get('website'):
        # Its own site's front page, not the page it was read on (29 Nov 2026:
        # sensoterra.com/soil-moisture-meter-california-farms/).
        entity['website'] = homepage(entity['website'])
    if entity.get('actor_type') in LEGACY_CATEGORIES:
        entity['actor_type'] = LEGACY_CATEGORIES[entity['actor_type']]
    # A fact keyed for another category is kept, as 'other': never moved to a wrong column.
    own = DETAIL_FIELDS.get(entity.get('actor_type'), {})
    entity['category_details'] = unique_details([
        {**d, 'key': d.get('key') if d.get('key') in own else OTHER_FACT}
        for d in entity.get('category_details', [])
        if isinstance(d, dict) and isinstance(d.get('label'), str) and isinstance(d.get('value'), str)],
        entity.get('actor_type'))
    if entity.get('actor_type') not in CATEGORIES:
        entity['category_note'] = 'Category needs review: ' + str(entity.get('actor_type', 'Not found'))
    _check_category_type(entity)
    relationships = []
    for row in entity.get('actor_relationships') or []:
        if not isinstance(row, dict):
            continue
        try:
            url = canonical_url(row.get('source_url', ''))
        except (ValueError, TypeError):
            continue
        if url in available and row.get('organization_name') and row.get('relationship') in (
            'unit of','operated by','member of','portfolio of','spinout of','funded by','collaborates with'):
            relationships.append({**row, 'source_url': url})
    entity['actor_relationships'] = unique_relationships(relationships)
