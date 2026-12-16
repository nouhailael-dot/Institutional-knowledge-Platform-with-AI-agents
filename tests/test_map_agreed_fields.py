"""Explore and Map asks and saves the agreed fields file's list (16 Dec 2026), the same
list as Monitor and Update (writer.boxes.agreed_boxes)."""
import unittest

from src.map_agent.actor_profile import DETAIL_FIELDS, LIGHT_GUIDANCE, normalize_actor_profile
from src.map_agent.entity_schemas import _ACTOR_ITEM
from src.map_writes import _agreed_details
from writer.boxes import agreed_boxes

KINDS = {"recent_activity": "jsonb", "funding_signal": "jsonb", "funding_stage": "text",
         "development_stage": "text", "current_activities": "jsonb", "member_types": "jsonb",
         "main_funders": "_text", "description": "text"}


class FakeCursor:
    def execute(self, sql, params=None):
        self.sql = sql

    def fetchall(self):
        return [{"column_name": c, "udt_name": k} for c, k in KINDS.items()]


class AgreedFieldTests(unittest.TestCase):
    def test_the_map_asks_every_agreed_field_in_the_files_words(self):
        startup = DETAIL_FIELDS["Startup / Emerging Technology Company"]
        for key in ("recent_activity", "funding_signal", "funding_stage", "published_stage_or_trl"):
            self.assertIn(key, startup)
        definition = next(b["definition"] for b in agreed_boxes("startup") if b["box"] == "funding_stage")
        self.assertIn(definition, LIGHT_GUIDANCE)                  # the agreed words, unchanged
        keys = _ACTOR_ITEM["properties"]["category_details"]["items"]["properties"]["key"]["enum"]
        self.assertIn("recent_activity", keys)
        self.assertNotIn("association_type", keys)                 # not an agreed field

    def test_agreed_details_are_saved_in_their_columns(self):
        entity = {"category_details": [
            {"key": "funding_stage", "label": "Funding Stage", "value": "Series A"},
            {"key": "published_stage_or_trl", "label": "Stage", "value": "Commercial pilots"},
            {"key": "recent_activity", "label": "Recent Activity",
             "value": "Raised $23M (funding round): led by Example Ventures; Opened Phoenix office (milestone): 2025"},
            {"key": "other", "label": "Note", "value": "kept on the card"},
            {"key": "description", "label": "Description", "value": "never taken from a detail when set"}]}
        cols = _agreed_details(FakeCursor(), {"description": "Its own description",
                                              "current_activities": "Pilot A (project): soil sensors"}, entity)
        self.assertEqual(cols["funding_stage"], "Series A")
        self.assertEqual(cols["development_stage"], "Commercial pilots")
        self.assertEqual(len(cols["recent_activity"]["entries"]), 2)      # entries, as Edit saves them
        self.assertEqual(cols["description"], "Its own description")      # what the card filled is kept
        self.assertIn("entries", cols["current_activities"])              # a json column in its stored form
        self.assertNotIn("other", cols)

    def test_an_old_project_detail_reads_into_current_activities(self):
        """Eval A2 (16 Dec 2026): a map made before the agreed field list keeps its old
        project keys; they go to Current Activities, as on Monitor."""
        old = {"category_details": [{"key": "relevant_centers_programs",
                                     "label": "Main Relevant Centers and Programs",
                                     "value": "Water Irrigation Efficiency Program"}]}
        cols = _agreed_details(FakeCursor(), {}, old)
        self.assertEqual(cols["current_activities"],
                         {"entries": [{"description": "Water Irrigation Efficiency Program"}]})
        kept = _agreed_details(FakeCursor(), {"current_activities": "Its own project (project): x"}, old)
        self.assertEqual(kept["current_activities"]["entries"][0]["name"], "Its own project")

    def test_a_detail_keyed_for_another_category_stays_other(self):
        entity = {
            "name": "Example Water Council", "actor_type": "Association / Consortium / Network",
            "category_type": "Trade Association", "sources": [],
            "category_details": [{"key": "funding_stage", "label": "Funding stage", "value": "Seed"},
                                 {"key": "member_types", "label": "Members", "value": "Irrigation districts"}]}
        normalize_actor_profile(entity, {})                 # in place
        keys = [d["key"] for d in entity["category_details"]]
        self.assertEqual(keys, ["other", "member_types"])


if __name__ == "__main__":
    unittest.main()
