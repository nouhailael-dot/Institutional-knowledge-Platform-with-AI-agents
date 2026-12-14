"""The sector a map card shows before Verify (11 Dec 2026): the platform's pick, or a new
sector the research drafted, for the person to keep or change. Nothing here is saved."""
import unittest
from unittest import mock

from backend import app as backend_app
from backend.app import SavePick, sector_picks

SECTORS = [{"code": "AGRI", "label": "Agriculture"}, {"code": "WATER", "label": "Water"},
           {"code": "FINANCE", "label": "Finance & Investment"}]


class SectorPickTests(unittest.TestCase):
    def picks(self, *cards, request="Map water organizations in Sacramento"):
        entities = {"actor": [dict(c) for c in cards]}
        sector_picks(entities, request, SECTORS)
        return [e.get("_sector_pick") for e in entities["actor"]]

    def test_a_listed_sector_is_suggested_as_it_is(self):
        self.assertEqual(self.picks({"name": "A", "sector": "Water; Agriculture"}), [{"sector": "Water"}])

    def test_a_drafted_new_sector_is_offered_with_its_definition(self):
        pick = self.picks({"name": "A", "sector": "Space Industry; Water",
                           "sector_definition": "Launch and satellites."})[0]
        self.assertEqual(pick, {"sector": "", "new": {"name": "Space Industry",
                                                      "definition": "Launch and satellites."}})

    def test_with_nothing_named_nothing_is_suggested(self):
        # 14 Dec 2026: not the map request's sector ("water"), nor the other cards'.
        self.assertEqual(self.picks({"name": "A", "sector": "Not found"},
                                    {"name": "B", "sector": "Water"}),
                         [{"sector": ""}, {"sector": "Water"}])

    def test_an_off_list_name_without_a_definition_is_offered_for_the_person_to_define(self):
        pick = self.picks({"name": "A", "sector": "Robotics"}, request="Map robotics labs")[0]
        self.assertEqual(pick, {"sector": "", "new": {"name": "Robotics", "definition": ""}})

    def test_a_saved_card_gets_no_pick(self):
        self.assertEqual(self.picks({"name": "A", "sector": "Water", "_db_save": {"outcome": "directory"}}),
                         [None])


class ConfirmedSectorTests(unittest.TestCase):
    """At Verify the person confirms the sector (14 Dec 2026): "no sector for now" is kept
    as no sector, never replaced by one the server picks."""

    def picks(self, **pick):
        record = {"description": "Map water organizations",
                  "result": {"entities": {"actor": [{"name": "A", "website": "", "sector": "Water"}]}}}
        with mock.patch.object(backend_app, "map_record", return_value=record), \
             mock.patch.object(backend_app.map_writes, "sectors", return_value=SECTORS):
            return backend_app._save_picks("job", [SavePick(name="A", **pick)])

    def test_a_confirmed_empty_sector_stays_empty(self):
        self.assertEqual(self.picks(sector="", sector_confirmed=True)[0][2], "")

    def test_an_unconfirmed_empty_sector_is_still_picked_by_the_server(self):
        self.assertEqual(self.picks(sector="")[0][2], "Water")

    def test_a_confirmed_sector_is_kept(self):
        self.assertEqual(self.picks(sector="Agriculture", sector_confirmed=True)[0][2], "Agriculture")


if __name__ == "__main__":
    unittest.main()
