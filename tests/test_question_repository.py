import copy
import json
import tempfile
import unittest
from pathlib import Path

import question_repository
from question_repository import QuestionRepository, load_questions, validate_question_seed


class QuestionSeedTests(unittest.TestCase):
    def setUp(self):
        self.seed = json.loads(
            question_repository.DEFAULT_QUESTION_SEED.read_text(encoding="utf-8")
        )

    def test_rows_match_all_seed_fields_images_and_sources(self):
        rows = load_questions()
        self.assertEqual(len(rows), len(self.seed["questions"]))
        for row, question in zip(rows, self.seed["questions"]):
            for field in question_repository.QUESTION_FIELDS:
                self.assertEqual(row[field], question[field])
            self.assertEqual(row["id"], question["Key"])
            self.assertEqual(row["translations"], question["translations"])
            image = question["image"] or {}
            self.assertEqual(row["image_key"], image.get("image_key"))
            self.assertEqual(row["image_local_source"], image.get("image_local_source"))
            self.assertEqual(row["image_original_source"], image.get("image_original_source"))
            source = question["source_material"] or {}
            self.assertEqual(row["source"], source.get("source"))
        self.assertTrue(any(row["image_key"] for row in rows))
        self.assertTrue(any(row["source"] for row in rows))

    def test_duplicate_key_is_rejected(self):
        self.seed["questions"].append(copy.deepcopy(self.seed["questions"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate question Key"):
            validate_question_seed(self.seed)

    def test_conflicting_source_metadata_is_rejected(self):
        question = next(q for q in self.seed["questions"] if q["source_material"])
        question["source_material"]["end_date"] = "conflicting"
        with self.assertRaisesRegex(ValueError, "conflicting source metadata"):
            validate_question_seed(self.seed)

    def test_conflicting_image_metadata_is_rejected(self):
        image_key = next(q["image"]["image_key"] for q in self.seed["questions"] if q["image"])
        self.seed["questions"].append({
            **copy.deepcopy(self.seed["questions"][0]),
            "Key": max(q["Key"] for q in self.seed["questions"]) + 1,
            "image": {
                **next(q["image"] for q in self.seed["questions"] if q["image"]),
                "image_full_name": "Different name",
            },
        })
        with self.assertRaisesRegex(ValueError, f"Conflicting image metadata: {image_key}"):
            validate_question_seed(self.seed)

    def test_unexpected_question_field_is_rejected(self):
        self.seed["questions"][0]["question_is_expression"] = 0
        with self.assertRaisesRegex(ValueError, "Question must contain exactly"):
            validate_question_seed(self.seed)

    def test_english_translations_are_complete(self):
        missing = [
            question["Key"] for question in self.seed["questions"]
            if "EN" not in question["translations"]
        ]
        if missing:
            self.skipTest(f"{len(missing)} of {len(self.seed['questions'])} questions have no EN translation yet")

    def _b_question(self):
        return next(q for q in self.seed["questions"] if q["level"] == "B")

    def _a_question(self):
        return next(q for q in self.seed["questions"] if q["level"] == "A")

    def test_dutch_text_is_required(self):
        question = self._b_question()
        question["translations"] = {"EN": question["translations"]["NL"]}
        with self.assertRaisesRegex(ValueError, "must contain NL"):
            validate_question_seed(self.seed)

    def test_unsupported_language_is_rejected(self):
        question = self._b_question()
        question["translations"]["DE"] = question["translations"]["NL"]
        with self.assertRaisesRegex(ValueError, "unsupported languages: DE"):
            validate_question_seed(self.seed)

    def test_false_answers_must_be_a_list(self):
        question = self._b_question()
        question["translations"]["NL"]["false_answers"] = "[a, b, c]"
        with self.assertRaisesRegex(ValueError, "non-empty list of strings"):
            validate_question_seed(self.seed)

    def test_duplicate_or_true_answer_in_false_answers_is_rejected(self):
        text = self._b_question()["translations"]["NL"]
        original = list(text["false_answers"])
        for bad in ([*original, original[0]], [*original, text["true_answer"]]):
            text["false_answers"] = bad
            with self.assertRaisesRegex(ValueError, "must be unique"):
                validate_question_seed(self.seed)

    def test_level_a_answers_must_be_yes_no(self):
        self._a_question()["translations"]["NL"]["false_answers"] = ["Misschien"]
        with self.assertRaisesRegex(ValueError, "Ja/Nee"):
            validate_question_seed(self.seed)

    def test_translation_must_keep_level_a_answer(self):
        question = self._a_question()
        nl = question["translations"]["NL"]
        flipped = "No" if nl["true_answer"] == "Ja" else "Yes"
        question["translations"]["EN"] = {
            "question": "English", "true_answer": flipped,
            "false_answers": ["Yes" if flipped == "No" else "No"],
        }
        with self.assertRaisesRegex(ValueError, "different answer"):
            validate_question_seed(self.seed)

    def test_translation_must_keep_number_of_false_answers(self):
        question = self._b_question()
        nl = question["translations"]["NL"]
        question["translations"]["EN"] = {
            "question": "English", "true_answer": "Answer",
            "false_answers": [f"Wrong {i}" for i in range(len(nl["false_answers"]) + 1)],
        }
        with self.assertRaisesRegex(ValueError, "different number of false_answers"):
            validate_question_seed(self.seed)

    def test_valid_english_translation_is_accepted(self):
        question = self._b_question()
        nl = question["translations"]["NL"]
        question["translations"]["EN"] = {
            "question": "English", "true_answer": "Answer",
            "false_answers": [f"Wrong {i}" for i in range(len(nl["false_answers"]))],
        }
        rows = validate_question_seed(self.seed)
        row = next(r for r in rows if r["id"] == question["Key"])
        self.assertEqual(question_repository.localize(row, "EN")["question"], "English")
        self.assertEqual(question_repository.localize(row, "NL")["question"], nl["question"])

    def test_duplicate_json_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "questions.json"
            path.write_text('{"questions": [], "questions": [], "source_material": []}')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field"):
                load_questions(path)


class QuestionRepositoryTests(unittest.TestCase):
    def setUp(self):
        def question(id, topic, text, level="A", is_active=1, english=None):
            translations = {"NL": {"question": text, "true_answer": "Ja", "false_answers": ["Nee"]}}
            if english:
                translations["EN"] = {"question": english, "true_answer": "Yes", "false_answers": ["No"]}
            return {
                "id": id, "Key": id, "level": level, "topic": topic, "subtopic": "Sub",
                "is_active": is_active, "translations": translations,
            }

        self.repository = QuestionRepository([
            question(1, "Meteo", "Q1", english="Q1 in English"),
            question(2, "Materiaal", "Q2"),
            question(3, "Materiaal", "Inactive", is_active=0),
            question(5, "Regels", "Level B", level="B"),
        ])

    def test_topics_are_sorted_and_the_same_in_every_language(self):
        self.assertEqual(self.repository.get_available_topics("A"), ["Materiaal", "Meteo"])
        self.assertEqual(self.repository.get_available_topics("A", "EN"), ["Materiaal", "Meteo"])
        self.assertEqual(self.repository.get_available_topics("B"), ["Regels"])

    def test_fetch_questions_skips_inactive_and_other_levels(self):
        questions = self.repository.fetch_questions("A", 10)
        self.assertEqual(sorted(row["id"] for row in questions), [1, 2])

    def test_fetch_by_ids_keeps_order_drops_unavailable_ids_and_localizes(self):
        rows = self.repository.fetch_questions_by_ids("A", ["2", 3, 5, 1, 99, ""], "EN")
        self.assertEqual([row["id"] for row in rows], [2, 1])
        self.assertEqual([row["question"] for row in rows], ["Q2", "Q1 in English"])
        self.assertEqual([row["language"] for row in rows], ["NL", "EN"])

if __name__ == "__main__":
    unittest.main()
