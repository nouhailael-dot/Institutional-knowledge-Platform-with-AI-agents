"""The sector a map card shows before Verify (11 Dec 2026): the platform's pick, or a new
sector the research drafted, for the person to keep or change. Nothing here is saved."""
import unittest

from backend.app import sector_picks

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

    def test_with_nothing_named_the_map_request_decides(self):
        self.assertEqual(self.picks({"name": "A", "sector": "Not found"}), [{"sector": "Water"}])

    def test_an_off_list_name_without_a_definition_is_offered_for_the_person_to_define(self):
        pick = self.picks({"name": "A", "sector": "Robotics"}, request="Map robotics labs")[0]
        self.assertEqual(pick, {"sector": "", "new": {"name": "Robotics", "definition": ""}})

    def test_a_saved_card_gets_no_pick(self):
        self.assertEqual(self.picks({"name": "A", "sector": "Water", "_db_save": {"outcome": "directory"}}),
                         [None])


if __name__ == "__main__":
    unittest.main()
