import json
import os
import shutil
import tempfile
import unittest
from datetime import date

import daily_evidence as de

TODAY = date(2026, 12, 11)


def _story(i, title, summary, when="2026-12-01", url="https://example.com/a", predictions=True):
    story = {
        "id": f"s{i}",
        "title": title,
        "summary": summary,
        "date": when,
        "sources": [{"outlet": "Example News", "url": url}, {"outlet": "Lab blog"}],
    }
    if predictions:
        story["predictions"] = [{"id": "2031-4", "relation": "early", "note": "GUIDE-NOTE-SHOULD-NEVER-APPEAR"}]
    return story


FILLER = [
    ("A lab shows a new chip for data centres", "The chip doubles memory bandwidth for training runs."),
    ("A hospital trial tests a sleep app", "Patients slept longer with the app than with a leaflet."),
    ("A city council debates delivery drones", "Councillors asked for a noise study before any approval."),
    ("A startup raises money for battery recycling", "Investors put in $40 million to scale the process."),
    ("Researchers map a protein with AI", "The model predicted the structure in hours rather than months."),
    ("A satellite firm launches ten more satellites", "The launch went to low Earth orbit without problems."),
    ("Real-world data show an app met its goal", "The app hit its stated goal of cutting wait times by a third."),
    ("A bank pilots an AI assistant for staff", "Employees used it to draft summaries of long reports."),
]


class EvidenceFixture(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        stories = [
            _story(1, "Waymo plans driverless ride-hailing in London from 2027",
                   "Waymo said it would start fully driverless robotaxi rides in London next year.", "2026-12-05",
                   "https://example.com/waymo-london"),
            _story(2, "Baidu's robotaxis are testing in London", "Baidu began robotaxi testing on London streets.", "2026-11-20"),
        ] + [_story(10 + i, t, s, "2026-11-1%d" % (i % 9)) for i, (t, s) in enumerate(FILLER)]
        old = [_story(99, "Waymo ends a robotaxi pilot in Phoenix", "An old pilot closed.", "2026-01-02")]
        self._write("daily/data/index.json", {"episodes": [{"date": "2026-12-05"}, {"date": "2026-01-02"}]})
        self._write("daily/data/episodes/2026-12-05.json", {"date": "2026-12-05", "stories": stories})
        self._write("daily/data/episodes/2026-01-02.json", {"date": "2026-01-02", "stories": old})
        self._write("daily/th/data/index.json", {"episodes": [{"date": "2026-12-04"}]})
        th = [dict(_story(50, "Neuralink's implant lets a patient with ALS type by thought",
                          "A Neuralink trial participant typed messages using the implant.", "2026-12-03"),
                   evidence="Small human trial", pillar="bci")]
        self._write("daily/th/data/episodes/2026-12-04.json", {"date": "2026-12-04", "stories": th})
        self._write("daily/data/markets.json", {
            "updated": "2026-12-11",
            "fetched": {"kalshi": "2026-12-11T03:00:00+00:00", "polymarket": "2026-11-01T03:00:00+00:00"},
            "platforms": {"kalshi": {"name": "Kalshi"}, "polymarket": {"name": "Polymarket"}},
            "items": [
                {"platform": "kalshi", "question": "Will Waymo launch driverless rides in London before 2028?",
                 "kind": "binary", "status": "open", "prob": 0.42, "change7": 0.03, "close": "2028-01-01",
                 "url": "https://kalshi.example/waymo", "compare": "GUIDE-COMPARE-SHOULD-NEVER-APPEAR", "forecast": "2027-1"},
                {"platform": "polymarket", "question": "Will Waymo operate robotaxis in London in 2027?",
                 "kind": "binary", "status": "open", "prob": 0.5, "close": "2027-12-31", "url": "https://pm.example/stale"},
                {"platform": "kalshi", "question": "Will Waymo launch driverless rides in London before 2026?",
                 "kind": "binary", "status": "open", "prob": 0.01, "close": "2026-01-01", "url": "https://kalshi.example/closed"},
            ],
        })
        self.ev = de.DailyEvidence(base=self.dir, today=TODAY).load()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _write(self, rel, data):
        path = os.path.join(self.dir, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)


class TestDailyEvidence(EvidenceFixture):
    def test_finds_the_relevant_story_and_market(self):
        stories, markets = self.ev.find("Will Waymo offer fully driverless robotaxi rides in London before June 2027?")
        self.assertIn("Waymo plans driverless ride-hailing in London from 2027", [d.title for d in stories])
        self.assertEqual(["https://kalshi.example/waymo"], [d.sources[0][1] for d in markets])

    def test_skips_old_episodes_stale_and_closed_markets(self):
        stories, markets = self.ev.find("Will Waymo run robotaxis in Phoenix or London in 2027?")
        self.assertNotIn("Waymo ends a robotaxi pilot in Phoenix", [d.title for d in stories])
        urls = [d.sources[0][1] for d in markets]
        self.assertNotIn("https://pm.example/stale", urls)
        self.assertNotIn("https://kalshi.example/closed", urls)

    def test_names_are_matched_case_sensitively(self):
        # "Real-world ... met its goal" shares words with this question but isn't about Real Madrid
        self.assertEqual("", self.ev.research_for("How many goals will Real Madrid score in La Liga in January 2027?"))

    def test_unrelated_questions_get_nothing(self):
        self.assertEqual("", self.ev.research_for("Will the US Federal Reserve cut rates at its January 2027 meeting?"))
        self.assertEqual("", self.ev.research_for("Will Bitcoin close above $150,000 on December 31, 2026?"))

    def test_owner_forecasts_never_reach_the_research(self):
        text = self.ev.research_for("Will Waymo offer driverless robotaxi rides in London before 2028?")
        text += self.ev.research_for("Will a Neuralink patient with ALS type by thought before 2027?")
        self.assertIn("Waymo", text)
        self.assertIn("Neuralink", text)
        self.assertNotIn("GUIDE-NOTE-SHOULD-NEVER-APPEAR", text)
        self.assertNotIn("GUIDE-COMPARE-SHOULD-NEVER-APPEAR", text)

    def test_format_has_date_show_source_and_price(self):
        text = self.ev.research_for("Will Waymo offer driverless robotaxi rides in London before 2028?")
        self.assertIn("- 2026-12-05 (The Singularity Daily): Waymo plans driverless ride-hailing in London from 2027.", text)
        self.assertIn("Example News: https://example.com/waymo-london", text)
        self.assertIn('Kalshi, "Will Waymo launch driverless rides in London before 2028?": 42% Yes', text)

    def test_transhuman_daily_evidence_strength_is_kept(self):
        text = self.ev.research_for("Will Neuralink's implant let more ALS patients type by thought in 2027?")
        self.assertIn("(The Transhuman Daily)", text)
        self.assertIn("Evidence: Small human trial.", text)


class TestTokenize(unittest.TestCase):
    def test_plurals_synonyms_and_compounds(self):
        self.assertEqual(["model", "company", "chip"], de.tokenize("models companies chips"))
        self.assertEqual(["aging"], de.tokenize("ageing"))
        self.assertEqual(["gpt-7", "gpt"], de.tokenize("GPT-7"))

    def test_drops_stopwords_numbers_and_question_boilerplate(self):
        self.assertEqual(["waymo"], de.tokenize("Will Waymo resolve before 2027 according to 12 sources?"))


if __name__ == "__main__":
    unittest.main()
