"""Invariant: one misread glyph never turns a name into another name, or a count into another valid count.

Every known name is tried, so a new idol or knowhow that comes too close to an existing one fails here."""
from __future__ import annotations

import itertools
import random
import unittest

from agent.core import idol_names, knowhow_books, knowhow_vocab, match_play, task_common, training_filter, wing_nav, wing_resume

GLYPHS = "一口ロ日目田木大人lo|"


def one_slip(name: str):
    """The name with one glyph lost, replaced or added."""
    for i in range(len(name)):
        yield name[:i] + name[i + 1:]
        yield name[:i] + "|" + name[i:]
        yield from (name[:i] + g + name[i + 1:] for g in GLYPHS)


class NameTests(unittest.TestCase):
    def test_an_idol_reading_is_that_idol_or_nobody(self):
        found = 0
        for idol in idol_names.ROSTER:
            self.assertEqual(idol_names.roster_idol(idol), idol)
            for reading in one_slip(idol):
                with self.subTest(idol=idol, reading=reading):
                    result = idol_names.roster_idol(reading)
                    self.assertIn(result, (idol, None))
                    found += result == idol
        self.assertGreater(found, 1000)

    def test_two_idols_are_never_the_same_person(self):
        for a, b in itertools.permutations(idol_names.ROSTER, 2):
            with self.subTest(a=a, b=b):
                self.assertFalse(knowhow_books.same_book_title(f"【同じカード名】{a}", f"【同じカード名】{b}"))
                self.assertFalse(wing_resume._same_name(a, b))
                self.assertFalse(wing_nav.same_idol(training_filter.given_name(a), b))

    def test_a_knowhow_reading_is_that_knowhow_or_unsure(self):
        rng, vocabulary = random.Random(3), knowhow_vocab.Vocabulary()
        self.assertGreater(len(knowhow_vocab.KNOWN), 200)
        for name in sorted(knowhow_vocab.KNOWN):
            self.assertEqual(vocabulary.snap(name).name, name)
            core = knowhow_vocab.split(name)[0]
            for i in rng.sample(range(len(core)), min(3, len(core))):
                reading = name[:i] + rng.choice(GLYPHS) + name[i + 1:]
                snap = vocabulary.snap(reading)
                with self.subTest(name=name, reading=reading):
                    self.assertTrue(snap.name == name or not snap.trusted, snap)


class CountTests(unittest.TestCase):
    def test_a_count_is_read_as_shown_or_not_at_all(self):
        for total in (1, 5, 10, 20, 25):
            for have in range(total + 1):
                shown = f"{have}/{total}"
                for reading in (shown, shown.replace("0", "O"), shown.replace("/", "／"), shown.replace("/", " / "),
                                shown.replace("/", "|"), shown.replace("/", ""), shown.replace("/", "1"), f"{total}/{have}", ""):
                    with self.subTest(shown=shown, reading=reading):
                        if reading != f"{total}/{have}" or have == total:
                            self.assertIn(task_common.ratio(reading), ((have, total), None))
                        else:
                            self.assertIsNone(task_common.ratio(reading))
                self.assertEqual(match_play.parse_rights(shown + "+3"), (have, total) if total == 20 else None)


if __name__ == "__main__":
    unittest.main()
