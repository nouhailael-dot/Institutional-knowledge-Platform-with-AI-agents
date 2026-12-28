"""Linked Ecosystem Intelligence on a parent's page (sectors document Part 2.9; meeting of
8 Dec 2026): its units in one box per sector, grouped by category, names only.

The pure grouping runs everywhere. The database check runs only when
SECTOR_BOXES_TEST_DATABASE_URL names a local copy of the new database loaded with the
rehearsal sample (UC Davis and its units); it is skipped otherwise.
"""
import os

import pytest

from src import browse
from src.browse import NO_CATEGORY, NO_SECTOR, sector_boxes


def unit(i, name, category, primary=None, other=(), link="unit of", category_type=None):
    return {"id": str(i), "name": name, "category": category, "category_type": category_type,
            "primary_sector": primary, "other_sectors": list(other), "link": link}


UNITS = [
    unit(1, "UC Davis Ag Accelerator", "Innovation & Entrepreneurship (E&I) Platform",
         "Agriculture"),
    unit(2, "UC Davis Health", "Hospital / Clinical System / Medical Center", "Health",
         ["AI & Data"]),
    unit(3, "UC Davis AI Institute", "Research Center / Institute / Laboratory", "AI & Data",
         ["Agriculture"]),
    unit(4, "Plant Sciences Department", "University / Academic Institution", "Agriculture",
         category_type="Department"),
    unit(5, "Sensor Testbed", "Applied Research Facility / Testbed / Field Site", "Energy",
         link="operated by"),
    unit(6, "Unsorted Center", None),
]


def test_one_box_per_sector_parent_sectors_first_then_a_to_z_then_no_sector():
    boxes = sector_boxes("Agriculture", ["AI & Data", "Health"], UNITS)
    assert [b["label"] for b in boxes] == ["Agriculture", "AI & Data", "Health", "Energy",
                                           NO_SECTOR]
    assert [b["role"] for b in boxes] == ["Primary Sector", "Other Sector", "Other Sector",
                                          None, None]
    assert [b["count"] for b in boxes] == [3, 2, 1, 1, 1]


def test_a_unit_with_several_sectors_is_listed_in_each_box():
    boxes = {b["label"]: b for b in sector_boxes("Agriculture", [], UNITS)}
    names = lambda b: [u["name"] for g in b["groups"] for u in g["units"]]  # noqa: E731
    assert "UC Davis AI Institute" in names(boxes["Agriculture"])
    assert "UC Davis AI Institute" in names(boxes["AI & Data"])
    assert "UC Davis Health" in names(boxes["AI & Data"])


def test_units_are_grouped_by_category_a_to_z_with_names_and_ids_only():
    agri = sector_boxes("Agriculture", [], UNITS)[0]
    assert [g["category"] for g in agri["groups"]] == [
        "Innovation & Entrepreneurship (E&I) Platform",
        "Research Center / Institute / Laboratory",
        "University / Academic Institution"]
    first = agri["groups"][0]["units"][0]
    assert first == {"id": "1", "name": "UC Davis Ag Accelerator", "category_type": None,
                     "link": "unit of"}


def test_no_category_comes_last_and_operated_units_say_so():
    boxes = sector_boxes(None, [], UNITS)
    assert boxes[-1]["label"] == NO_SECTOR and boxes[-1]["sector"] is None
    assert boxes[-1]["groups"][0]["category"] == NO_CATEGORY
    energy = next(b for b in boxes if b["label"] == "Energy")
    assert energy["groups"][0]["units"][0]["link"] == "operated by"
    # With no sector of its own, every box is ordered A to Z.
    assert [b["label"] for b in boxes[:-1]] == ["Agriculture", "AI & Data", "Energy", "Health"]


def test_a_suggested_sector_is_marked():
    boxes = sector_boxes("Agriculture", [], [unit(9, "Fintech Lab", "Research Center / Institute / Laboratory",
                                                  "Finance")], suggested={"Finance"})
    assert boxes[0]["label"] == "Finance" and boxes[0]["suggested"] is True


def test_a_unit_linked_twice_is_listed_once_as_a_unit():
    twice = [unit(7, "Field Station", "Applied Research Facility / Testbed / Field Site",
                  "Water", link="operated by"),
             unit(7, "Field Station", "Applied Research Facility / Testbed / Field Site",
                  "Water", link="unit of")]
    boxes = sector_boxes("Water", [], twice)
    assert boxes[0]["count"] == 1
    assert boxes[0]["groups"][0]["units"][0]["link"] == "unit of"


def test_no_units_no_boxes():
    assert sector_boxes("Agriculture", ["Water"], []) == []


TEST_DB = os.environ.get("SECTOR_BOXES_TEST_DATABASE_URL")


@pytest.mark.skipif(not TEST_DB, reason="needs SECTOR_BOXES_TEST_DATABASE_URL (local copy)")
def test_uc_davis_page_reads_its_units_from_the_new_database(monkeypatch):
    assert "127.0.0.1" in TEST_DB or "localhost" in TEST_DB, "local databases only"
    monkeypatch.setenv("BROWSE_DATABASE_URL", TEST_DB)
    profile = browse.load_actor_profile("00000000-0000-0000-0000-000000000001")
    boxes = {b["label"]: b for b in profile["sector_boxes"]}
    names = {label: sorted(u["name"] for g in b["groups"] for u in g["units"])
             for label, b in boxes.items()}
    assert names["Agriculture"] == ["Plant Sciences Department", "UC Davis AI Institute",
                                    "UC Davis Ag Accelerator"]
    assert boxes["Agriculture"]["role"] == "Primary Sector"
    # A rejected unit is not on the page; a link that is not parenthood is not a unit.
    assert all("Rejected Lab" not in n for n in names.values())
    assert "Energy" in names and NO_SECTOR in names
    # The unit's own page links back to its parent, by id.
    child = browse.load_actor_profile("00000000-0000-0000-0000-000000000002")
    assert {"type": "unit_of", "outgoing": True, "name": "UC Davis",
            "id": "00000000-0000-0000-0000-000000000001"} in child["relationships"]
    assert child["sector_boxes"] == []
