"""The fields an organization is read for come from GHUS's agreed fields file (16 Dec 2026),
the same list for Monitor and Update and for Explore and Map (``writer.boxes``)."""
from agents.collection import directory_updates as du
from agents.collection import field_definitions as fd
from agents.collection.field_specs import FIELDS
from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS

CATEGORIES = tuple(CATEGORY_LIGHT_FIELDS)


def test_the_agreed_fields_never_asked_before_are_read():
    for category in CATEGORIES:
        boxes = du.read_fields(category)
        assert boxes[0] == "location"
        for box in ("description", "parent_name", "operated_by", "recent_activity", "funding_signal"):
            assert box in boxes, (category, box)
    assert {"financial_scale", "tax_exempt_status"} <= set(du.read_fields("foundation_nonprofit"))


def test_every_box_read_has_a_column_and_reader_words():
    for category in CATEGORIES:
        for box in du.read_fields(category):
            assert box in FIELDS, (category, box)
            assert box == "location" or du.column_of(box), (category, box)


def test_a_box_read_comes_from_the_file_and_nothing_else():
    """Old boxes the file does not define, with no field on the new database, are no
    longer read (and paid for) only to be dropped."""
    from writer.boxes import NOT_FROM_PAGES, NOT_READ_YET, READ_AS
    for category in CATEGORIES:
        agreed = {du.column_of(b) for b in du.read_fields(category) if b != "location"}
        for d in fd.definitions("actor", category=category):
            if d.doc_key in NOT_FROM_PAGES | NOT_READ_YET | {"city", "state", "country"}:
                continue
            assert d.doc_key in agreed or (d.storage and du.column_of(READ_AS.get(d.storage, d.storage))
                                           in agreed), (category, d.doc_key)
    for old in ("association_type", "sector_geographic_scope", "investor_type_headquarters",
                "platform_type_operator", "sector_focus"):
        assert all(old not in du.read_fields(c) for c in CATEGORIES)


def test_operated_by_is_never_saved_as_the_parent():
    assert du.column_of("operated_by") == "operated_by"
    assert du.column_of("parent_name") == "parent_organization"
    assert du.column_of("published_stage_or_trl") == "development_stage"


def test_category_fields_are_the_categorys_own():
    assert du.category_read_fields("national_laboratory") == [
        "sponsoring_agency", "formal_national_designation", "topic_program_area"]
    assert "description" not in du.category_read_fields("startup")
