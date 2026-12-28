import unittest
from pathlib import Path

from src.browse import actor_filter_options, filter_actors


class ActorCategoryCompatibilityTests(unittest.TestCase):
    def test_browse_prefers_category_but_accepts_temporary_type_alias(self):
        actors = [
            {
                "name": "V2 Actor",
                "actor_category": "research_center",
                "actor_type": "legacy_wrong_value",
                "hubs": [],
                "country": None,
                "state": None,
                "trl": None,
                "has_profile": False,
                "description": "",
            },
            {
                "name": "Legacy Actor",
                "actor_type": "company",
                "hubs": [],
                "country": None,
                "state": None,
                "trl": None,
                "has_profile": False,
                "description": "",
            },
        ]
        self.assertEqual(
            [row["name"] for row in filter_actors(actors, types=["research_center"])],
            ["V2 Actor"],
        )
        self.assertEqual(
            [row["name"] for row in filter_actors(actors, types=["company"])],
            ["Legacy Actor"],
        )
        self.assertEqual(
            actor_filter_options(actors)["types"], ["company", "research_center"]
        )

    def test_rag_assembly_labels_fields_by_their_approved_names(self):
        """New database (4 Dec 2026): Ask's text names each field as the field
        definitions do, read from the column comments (migration 001)."""
        from src.assemble import _label

        self.assertEqual(_label("category", "Category: What the organization IS"), "Category")
        self.assertEqual(_label("category_type", "Category Type: Which kind"), "Category Type")
        self.assertEqual(_label("founding_year", "Startup: Founding Year: The year it was founded"),
                         "Founding Year")
        self.assertEqual(_label("geographic_focus", "Investor or Foundation: Geographic Focus: Where"),
                         "Geographic Focus")
        self.assertEqual(_label("composition_narrative", None), "Composition")

    def test_browse_reads_the_new_tables_only(self):
        """New database (4 Dec 2026): the Directory reads record and organization,
        never the old view or the fact store."""
        source = Path("src/browse.py").read_text(encoding="utf-8")
        sql = source[source.index("def load_actors"):source.index("def _live")]
        self.assertIn("FROM organization o", sql)
        self.assertIn("JOIN record r", sql)
        for old in ("actor_read", "actor_fact", "partnership_profile", "region_state"):
            self.assertNotIn(old, sql)


if __name__ == "__main__":
    unittest.main()
