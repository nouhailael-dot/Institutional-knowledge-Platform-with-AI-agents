"""The map's Excel and PowerPoint downloads, checked on 30 Nov 2026."""
import io
import unittest

from openpyxl import load_workbook

from src.map_agent.export import _field_value, to_xlsx


def headers(result):
    ws = load_workbook(io.BytesIO(to_xlsx(result))).active
    return [c.value for c in ws[1]], [[c.value for c in row] for row in ws.iter_rows(min_row=2)]


class DownloadTests(unittest.TestCase):
    def test_found_by_is_left_out_when_no_card_has_it(self):
        one = {"entities": {"actor": [{"_entity_type": "actor", "name": "FIPR", "_rank": 1}]}}
        self.assertNotIn("Found By", headers(one)[0])
        two = {"entities": {"actor": [{"_entity_type": "actor", "name": "FIPR", "_rank": 1,
                                       "_found_by": "Original request"}]}}
        self.assertIn("Found By", headers(two)[0])

    def test_an_event_with_no_date_or_place_says_not_found(self):
        event = {"_entity_type": "event", "name": "The Fertilizer Show Conference 2026",
                 "date_status": "date unconfirmed", "previous_edition": "2026-11-18"}
        self.assertEqual(_field_value(event, "next_date"), "Not Found")
        self.assertEqual(_field_value(event, "location"), "Not Found")
        # An organization's missing fields stay empty, as before.
        self.assertIsNone(_field_value({"_entity_type": "actor", "name": "X"}, "location"))

    def test_strength_uses_the_cards_words(self):
        self.assertEqual(_field_value({"match_strength": "strong"}, "match_strength"), "Strong match")
        self.assertEqual(_field_value({"match_strength": "moderate"}, "match_strength"), "Moderate match")


if __name__ == "__main__":
    unittest.main()
