"""Events: the newest edition, a default time window, and upcoming-first order
(asked for on 20 Oct 2026). No paid calls: search and extraction are stubbed."""
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from src.map_agent import research, select
from src.map_agent.run_store import RunContext, RunStore

TODAY = date.today()


def event(name, when=None, status="past", frequency="Annual", **extra):
    return {"_entity_type": "event", "name": name, "date_status": status,
            "next_date": when.isoformat() if when else "", "recurring_pattern": frequency, **extra}


class EditionTests(unittest.TestCase):
    def run_checks(self, found, rows_for):
        state = {"found": found, "gaps": [], "description": "critical minerals conferences"}
        run = MagicMock()
        with patch.object(research, "_collect", return_value=[{"url": "https://example.org"}]) as collect, \
             patch.object(research, "extract", side_effect=lambda run, req, task, ev, client=None:
                          (rows_for(task["query"]), "")):
            list(research.check_event_editions(state, run, sources=MagicMock()))
        return state, collect

    def test_only_past_recurring_unchecked_events_are_searched(self):
        self.assertTrue(research._needs_edition_check(event("TechConnect World 2025", TODAY - timedelta(days=100))))
        self.assertFalse(research._needs_edition_check(event("Inaugural Workshop", TODAY, frequency="One-time")))
        self.assertFalse(research._needs_edition_check(event("FETC 2027", TODAY + timedelta(days=90), status="upcoming")))
        self.assertFalse(research._needs_edition_check(event("Old", TODAY, _edition_checked=True)))

    def test_a_newer_edition_replaces_the_card_and_keeps_the_old_date(self):
        old = event("TechConnect World 2025", date(2025, 6, 9), location="Austin, TX",
                    sources=[{"url": "https://techconnect.org/2025"}])
        soon = (TODAY + timedelta(days=60)).isoformat()
        newer = {"name": "TechConnect World Innovation Conference 2026", "next_date": soon,
                 "date_status": "past", "location": "Washington, DC",
                 "sources": [{"url": "https://techconnect.org/2026"}]}
        state, collect = self.run_checks([old], lambda q: [newer])
        self.assertIn('"TechConnect World"', collect.call_args.args[1])
        # The status comes from the date, not from the extracted word.
        self.assertEqual((old["next_date"], old["date_status"], old["location"]),
                         (soon, "upcoming", "Washington, DC"))
        self.assertEqual(old["previous_edition"], "2025-06-09")
        self.assertEqual(len(old["sources"]), 2)
        self.assertTrue(old["_edition_checked"])

    def test_the_search_asks_for_the_next_edition_by_number_and_year(self):
        # 2 Nov 2026: "2026 2027" found only pages about the 49th edition, never the 50th.
        q = research.edition_query(event("49th Annual International Phosphate Fertilizer & Sulfuric Acid "
                                         "Technology Conference", date(2026, 6, 5)))
        self.assertEqual(q, '50th Annual "International Phosphate Fertilizer & Sulfuric Acid Technology '
                            'Conference" 2027')
        self.assertEqual(research.edition_query(event("2026 Soil Health Webinar Series", date(2026, 1, 15))),
                         '"Soil Health Webinar Series" 2027')
        self.assertEqual(research.edition_query(event("Mining Expo", date(2025, 9, 1), frequency="Every two years")),
                         '"Mining Expo" 2027')
        self.assertEqual(research.edition_query(event("3rd Lithium Forum", date(2026, 3, 1), frequency="Irregular")),
                         '4th "Lithium Forum" 2026 2027')
        self.assertEqual([research._ordinal(n) for n in (1, 2, 3, 11, 12, 13, 21, 50, 112)],
                         ["1st", "2nd", "3rd", "11th", "12th", "13th", "21st", "50th", "112th"])

    def test_no_newer_edition_leaves_the_card_and_says_so(self):
        old = event("Tailings and Mine Waste 2025", date(2025, 11, 2))
        state, _ = self.run_checks([old], lambda q: [{"name": "Some Other Event", "next_date": "2026-05-01"}])
        self.assertEqual(old["next_date"], "2025-11-02")
        self.assertIn("No newer edition found for Tailings and Mine Waste 2025", state["gaps"][0])

    def test_at_most_ten_checks_per_map_each_reading_four_pages(self):
        found = [event(f"Conference {chr(65 + i)} Mining 2025", date(2025, 3, 1)) for i in range(12)]
        state, collect = self.run_checks(found, lambda q: [])
        self.assertEqual(collect.call_count, research.EDITION_CHECKS)
        self.assertEqual(state["edition_index"], 10)
        self.assertEqual(collect.call_args.kwargs["max_pages"], 4)

    # 30 Nov 2026, phosphate and soil health events map: four past annual events,
    # one newer edition found.
    def test_the_organizer_is_searched_when_the_name_finds_nothing(self):
        last = TODAY - timedelta(days=170)
        old = event("49th Annual International Phosphate Fertilizer & Sulfuric Acid Technology Conference",
                    last, organizer="AIChE Central Florida", event_type="conference")
        soon = (TODAY + timedelta(days=190)).isoformat()
        newer = {"name": "50th Annual International Phosphate Fertilizer & Sulfuric Acid Technology Conference",
                 "next_date": soon, "location": "Clearwater Beach, FL"}
        state, collect = self.run_checks([old], lambda q: [newer] if "AIChE" in q else [])
        self.assertEqual(collect.call_count, 2)
        self.assertEqual(collect.call_args_list[1].args[1], f'"AIChE Central Florida" conference {last.year + 1}')
        self.assertEqual((old["next_date"], old["date_status"]), (soon, "upcoming"))

    def test_an_annual_event_whose_next_date_is_not_found_is_kept_without_a_date(self):
        last = TODAY - timedelta(days=12)
        old = event("The Fertilizer Show Conference", last, end_date=(last + timedelta(days=1)).isoformat(),
                    location="Tampa, FL - Tampa Convention Center")
        state, _ = self.run_checks([old], lambda q: [])
        self.assertEqual(old["date_status"], "date unconfirmed")
        self.assertEqual(old["previous_edition"], last.isoformat())
        self.assertNotIn("next_date", old)
        self.assertNotIn("location", old)            # the next edition's place is not known
        self.assertIn("Held every year; last held", old["edition_note"])
        self.assertIn("Tampa, FL", old["edition_note"])
        self.assertIn("next edition's date was not found", old["edition_note"])
        self.assertIn("kept with its date not found", state["gaps"][0])

    def test_an_event_held_every_two_years_says_why_it_is_left_out(self):
        last = TODAY - timedelta(days=290)
        old = event("Soil Health in the West Conference 2026", last, frequency="Every two years")
        self.run_checks([old], lambda q: [])
        self.assertEqual(old["date_status"], "past")
        old.update(_selected=False, _why_not="Feb 2026 date is in the past.")
        research.edition_reasons([old])
        self.assertTrue(old["_why_not"].startswith("Held every 2 years and last held"))
        self.assertIn("after the next 12 months", old["_why_not"])

    def test_an_annual_event_with_no_confirmed_date_is_searched_too(self):
        # 30 Nov 2026 rerun: the LSU AgCenter Precision Agriculture Summit was annual,
        # undated, never searched, and left out.
        undated = event("LSU AgCenter Precision Agriculture Summit", None, status="date unconfirmed",
                        organizer="LSU AgCenter")
        self.assertTrue(research._needs_edition_check(undated))
        soon = (TODAY + timedelta(days=75)).isoformat()
        state, _ = self.run_checks([undated], lambda q: [{"name": "LSU AgCenter Precision Agriculture Summit",
                                                          "next_date": soon, "location": "Alexandria, LA"}])
        self.assertEqual((undated["next_date"], undated["date_status"]), (soon, "upcoming"))

    def test_an_undated_card_that_takes_a_date_has_no_previous_edition(self):
        # 30 Nov 2026: "Previous Edition: date not recorded" on the Louisiana summit.
        undated = event("2026 Louisiana Precision Agriculture Summit", None, status="date unconfirmed")
        soon = (TODAY + timedelta(days=2)).isoformat()
        self.run_checks([undated], lambda q: [{"name": "Louisiana Precision Agriculture Summit",
                                               "next_date": soon}])
        self.assertEqual(undated["next_date"], soon)
        self.assertNotIn("previous_edition", undated)

    def test_an_undated_card_found_to_be_past_is_kept_like_other_past_annual_events(self):
        # 30 Nov 2026: the Maryland conference, undated, was found to be Feb 2026.
        undated = event("Precision Agriculture Technology Conference", None, status="date unconfirmed")
        last = (TODAY - timedelta(days=280)).isoformat()
        state, _ = self.run_checks([undated], lambda q: [{"name": "Precision Agriculture Technology Conference",
                                                          "next_date": last, "location": "Annapolis, MD"}])
        self.assertEqual(undated["date_status"], "date unconfirmed")
        self.assertEqual(undated["previous_edition"], last)
        self.assertIn("last held", undated["edition_note"])
        self.assertIn("Annapolis, MD", undated["edition_note"])
        self.assertIn("kept with its date not found", state["gaps"][0])

    def test_an_undated_event_not_found_is_not_called_last_held(self):
        year_only = event("Precision Agriculture Technology Conference", None, status="date unconfirmed")
        year_only["next_date"] = str(TODAY.year)
        state, _ = self.run_checks([year_only], lambda q: [])
        self.assertNotIn("edition_note", year_only)
        self.assertIn("No newer edition found", state["gaps"][0])

    def test_past_editions_are_searched_before_undated_ones(self):
        found = [event(f"Undated {i}", None, status="date unconfirmed") for i in range(10)] + \
                [event("Past Summit", TODAY - timedelta(days=40))]
        state, collect = self.run_checks(found, lambda q: [])
        self.assertIn('"Past Summit"', collect.call_args_list[0].args[1])

    def test_a_name_year_that_differs_from_the_date_clears_the_date(self):
        mixed = event("49th Annual International Phosphate Fertilizer & Sulfuric Acid Technology "
                      "Conference 2026", date(2027, 6, 1), status="upcoming", end_date="2027-06-06")
        fine = [event("World Agri-Tech 2027", date(2027, 3, 9), status="upcoming"),
                event("SNEC 2026/2027 Conference", date(2027, 1, 20), status="upcoming"),
                event("Fertilizer Summit", date(2027, 3, 8), status="upcoming")]
        self.assertEqual(research.clear_conflicting_dates([mixed] + fine), [mixed["name"]])
        self.assertNotIn("next_date", mixed)
        self.assertEqual(mixed["date_status"], "date unconfirmed")
        self.assertIn("The name says 2026 but the date found was 2027-06-01", mixed["edition_note"])
        self.assertEqual([e["next_date"] for e in fine], ["2027-03-09", "2027-01-20", "2027-03-08"])
        # Then it is searched like any undated annual event; a dated edition replaces the note.
        soon = (TODAY + timedelta(days=190)).isoformat()
        state, _ = self.run_checks([mixed], lambda q: [{"name": "50th Annual International Phosphate "
                                                        "Fertilizer & Sulfuric Acid Technology Conference",
                                                        "next_date": soon}])
        self.assertEqual(mixed["next_date"], soon)
        self.assertNotIn("edition_note", mixed)

    def test_the_selection_sees_the_note_and_keeps_the_event(self):
        card = event("The Fertilizer Show Conference", None, status="date unconfirmed",
                     edition_note="Held every year; last held Nov 2026. The next edition's date was not found.")
        self.assertIn("next edition's date was not found", select._render(card, 1))
        self.assertIn("do not exclude it for its date", select._SYSTEM)


class WindowTests(unittest.TestCase):
    def events(self):
        return [event("Upcoming", TODAY + timedelta(days=30), status="upcoming"),
                event("Recent", TODAY - timedelta(days=200)),
                event("Old", TODAY - timedelta(days=500)),
                event("Unknown", None, status="date unconfirmed")]

    def test_without_a_period_older_past_editions_are_left_out_with_a_reason(self):
        keep, old = research.window_split(self.events(), "EdTech conferences in the US", {})
        self.assertEqual([e["name"] for e in keep], ["Upcoming", "Recent", "Unknown"])
        self.assertEqual(old[0]["name"], "Old")
        self.assertFalse(old[0]["_selected"])
        self.assertEqual(old[0]["_why_not"], "Last edition more than 12 months ago.")

    def test_a_named_period_leaves_the_judgement_to_selection(self):
        for request, filters in (("conferences over the next 12 months", []),
                                 ("critical minerals events in 2026", []),
                                 ("EdTech conferences", ["Must be upcoming"])):
            with self.subTest(request=request):
                keep, old = research.window_split(self.events(), request, {"hard_filters": filters})
                self.assertEqual((len(keep), old), (4, []))

    def test_upcoming_first_then_unconfirmed_then_most_recent_past(self):
        found = [event("Past old", date(2025, 1, 1), _selected=True),
                 event("Soon", TODAY + timedelta(days=10), status="upcoming", _selected=True),
                 event("Left out", TODAY + timedelta(days=5), status="upcoming", _selected=False),
                 event("Later", TODAY + timedelta(days=200), status="upcoming", _selected=True),
                 event("No date", None, status="date unconfirmed", _selected=True),
                 event("Past recent", date(2026, 1, 1), _selected=True)]
        ordered = research.sort_events(found)
        self.assertEqual([e["name"] for e in ordered],
                         ["Soon", "Later", "No date", "Past recent", "Past old", "Left out"])
        self.assertEqual([e["_rank"] for e in ordered[:5]], [1, 2, 3, 4, 5])


URL = "https://techconnect.org/world"


class Block(SimpleNamespace):
    def model_dump(self, **kwargs):
        return vars(self)


def reply(tool, data):
    return SimpleNamespace(id="fake", stop_reason="tool_use",
                           usage=Block(input_tokens=100, output_tokens=20),
                           content=[Block(type="tool_use", name=tool, input=data)])


class EventMapTests(unittest.TestCase):
    """A whole events map: search finds the 2025 edition, the edition step finds 2026."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = RunStore(Path(temp.name) / "runs.sqlite3")
        run_id = store.create("critical minerals conferences")
        store.claim(run_id, "running", "Research", ("draft",))
        self.run = RunContext(store, run_id)
        self.provider = Mock()
        self.provider.search.return_value = [{"url": URL, "text": "TechConnect World", "kind": "search_snippet"}]
        fetcher = Mock(return_value={"url": URL, "text": "TechConnect World", "kind": "page"})
        self.sources = research.ResearchSources(self.run, self.provider, fetcher, robots=lambda url: True)
        self.client = Mock()
        self.client.with_options.return_value = self.client
        self.client.messages.count_tokens.return_value = SimpleNamespace(input_tokens=100)
        self.extractions = 0
        self.client.messages.create.side_effect = self.respond

    def respond(self, **kwargs):
        if kwargs["tools"][0]["name"] == "submit_selection":
            return reply("submit_selection", {"selected": [{"id": 1, "why": "Critical minerals"}], "excluded": []})
        self.extractions += 1
        edition = ({"name": "TechConnect World 2025", "next_date": "2025-06-09", "date_status": "past"}
                   if self.extractions == 1 else
                   {"name": "TechConnect World Innovation Conference 2026", "next_date": f"{TODAY.year + 1}-06-08"})
        return reply("submit_entities", {"entities": [{**edition, "recurring_pattern": "Annual",
                                                       "sources": [{"url": URL}]}]})

    def test_the_finished_map_shows_the_newest_edition(self):
        plan = {"map_type": "events", "requirements": {"hard_filters": ["critical minerals"]},
                "tasks": [{"entity_type": "event", "query": "critical minerals conference"}]}
        with patch.object(select, "_get_client", return_value=self.client), \
             patch.object(research, "event_sectors", return_value=None):
            result = research.build_controlled_map("critical minerals conferences in 2026 and 2027",
                                                   plan, self.run, self.sources, self.client)
        card = result["entities"]["event"][0]
        self.assertEqual(card["next_date"], f"{TODAY.year + 1}-06-08")
        self.assertEqual(card["date_status"], "upcoming")
        self.assertEqual(card["previous_edition"], "2025-06-09")
        queries = [c.args[0] for c in self.provider.search.call_args_list]
        self.assertTrue(any(q.startswith('"TechConnect World"') for q in queries))
        self.assertEqual(self.extractions, 2)


if __name__ == "__main__":
    unittest.main()
