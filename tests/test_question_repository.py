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

    def test_duplicate_json_field_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "questions.json"
            path.write_text('{"questions": [], "questions": [], "source_material": []}')
            with self.assertRaisesRegex(ValueError, "Duplicate JSON field"):
                load_questions(path)


class QuestionRepositoryTests(unittest.TestCase):
    def setUp(self):
        base = {
            "level": "A", "language": "NL", "subtopic": "Sub", "is_active": 1,
            "true_answer": "Ja", "false_answers": "[]",
        }
        self.repository = QuestionRepository([
            {**base, "id": 1, "topic": "Meteo", "question": "Q1"},
            {**base, "id": 2, "topic": "Materiaal", "question": "Q2"},
            {**base, "id": 3, "topic": "Materiaal", "question": "Inactive", "is_active": 0},
            {**base, "id": 4, "topic": "Equipment", "question": "English", "language": "EN"},
            {**base, "id": 5, "topic": "Regels", "question": "Level B", "level": "B"},
        ])

    def test_topics_are_sorted_and_filtered(self):
        self.assertEqual(self.repository.get_available_topics("A"), ["Materiaal", "Meteo"])
        self.assertEqual(self.repository.get_available_topics("A", "EN"), ["Equipment"])
        self.assertEqual(self.repository.get_available_topics("B"), ["Regels"])

    def test_fetch_questions_skips_inactive_other_levels_and_languages(self):
        questions = self.repository.fetch_questions("A", 10)
        self.assertEqual(sorted(row["id"] for row in questions), [1, 2])

    def test_fetch_by_ids_keeps_order_and_drops_unavailable_ids(self):
        rows = self.repository.fetch_questions_by_ids("A", ["2", 3, 4, 1, 99, ""])
        self.assertEqual([row["id"] for row in rows], [2, 1])


if __name__ == "__main__":
    unittest.main()
