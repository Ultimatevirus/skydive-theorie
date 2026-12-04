"""In-memory question selection, loaded from the versioned JSON seed."""

import random
from pathlib import Path

from db import load_seed_json, validate_record
from quiz import (
    ALLOWED_LANGUAGES,
    distribute_question_counts,
    normalize_answer_value,
    normalize_language,
    normalize_selected_topics,
)


DEFAULT_QUESTION_SEED = Path(__file__).resolve().parent / "seed" / "questions.json"

QUESTION_FIELDS = ("Key", "level", "topic", "subtopic", "is_active")
TRANSLATION_FIELDS = ("question", "true_answer", "false_answers")
SOURCE_LANGUAGE = "NL"
IMAGE_FIELDS = (
    "image_key", "image_full_name", "image_local_source",
    "image_original_source", "start_date", "end_date",
)
SOURCE_FIELDS = ("source", "start_date", "end_date")
YES_NO = {"ja", "nee"}


def _validate_translation(text, level, label):
    """Validate one language block of a question and return it unchanged."""
    if not isinstance(text, dict) or set(text) != set(TRANSLATION_FIELDS):
        raise ValueError(f"{label} must contain exactly: {', '.join(TRANSLATION_FIELDS)}")
    for field in ("question", "true_answer"):
        if not isinstance(text[field], str) or not text[field].strip():
            raise ValueError(f"{label}.{field} must be a non-empty string")
    options = text["false_answers"]
    if (
        not isinstance(options, list)
        or not options
        or not all(isinstance(item, str) and item.strip() for item in options)
    ):
        raise ValueError(f"{label}.false_answers must be a non-empty list of strings")
    keys = [normalize_answer_value(item) for item in options]
    true_key = normalize_answer_value(text["true_answer"])
    if len(set(keys)) != len(keys) or true_key in keys:
        raise ValueError(
            f"{label}.false_answers must be unique and must not contain the true answer"
        )
    if level == "A" and ({true_key, *keys} != YES_NO or len(keys) != 1):
        raise ValueError(f"{label}: level A answers must be Ja/Nee (or Yes/No)")
    return text


def _validate_translations(translations, level, key):
    label = f"question {key} translations"
    if not isinstance(translations, dict) or SOURCE_LANGUAGE not in translations:
        raise ValueError(f"{label} must contain {SOURCE_LANGUAGE}")
    unknown = set(translations) - set(ALLOWED_LANGUAGES)
    if unknown:
        raise ValueError(f"{label} has unsupported languages: {', '.join(sorted(unknown))}")
    for language, text in translations.items():
        _validate_translation(text, level, f"{label}.{language}")
    source = translations[SOURCE_LANGUAGE]
    for language, text in translations.items():
        # Translations must keep the same answer (A) or number of options (B).
        if level == "A" and normalize_answer_value(text["true_answer"]) != normalize_answer_value(source["true_answer"]):
            raise ValueError(f"{label}.{language} has a different answer than {SOURCE_LANGUAGE}")
        if len(text["false_answers"]) != len(source["false_answers"]):
            raise ValueError(
                f"{label}.{language} has a different number of false_answers than {SOURCE_LANGUAGE}"
            )
    return {language: dict(text) for language, text in translations.items()}


def validate_question_seed(seed):
    """Validate the question seed and return flattened question rows.

    Each row holds the language-independent question fields, ``id`` (the stable
    ``Key``), the image fields, ``source``, and ``translations`` (question text
    and answers per language). Invalid or inconsistent seeds raise ValueError.
    """
    if not isinstance(seed, dict) or set(seed) != {"questions", "source_material"}:
        raise ValueError("Question seed must contain questions and source_material")
    if not all(isinstance(seed[name], list) for name in seed):
        raise ValueError("Question seed collections must be lists")

    sources = {}
    for source in seed["source_material"]:
        validate_record(source, SOURCE_FIELDS, "source_material", required=("source",))
        key = source["source"]
        if key in sources:
            raise ValueError(f"Duplicate source_material: {key}")
        sources[key] = source

    images = {}
    rows = []
    question_ids = set()
    fields = QUESTION_FIELDS + ("translations", "image", "source_material")
    for question in seed["questions"]:
        if not isinstance(question, dict) or set(question) != set(fields):
            raise ValueError(f"Question must contain exactly: {', '.join(fields)}")
        row = {field: question[field] for field in QUESTION_FIELDS}
        validate_record(
            row, QUESTION_FIELDS, "question", required=("Key", "level", "topic"),
            integers=("Key", "is_active"),
        )
        key = question["Key"]
        if key <= 0 or key in question_ids:
            raise ValueError(f"Invalid or duplicate question Key: {key}")
        question_ids.add(key)
        row["translations"] = _validate_translations(
            question["translations"], question["level"], key
        )

        image = question["image"]
        if image is not None:
            validate_record(
                image, IMAGE_FIELDS, "image", required=("image_key", "image_full_name"),
            )
            image_key = image["image_key"]
            if image_key in images and images[image_key] != image:
                raise ValueError(f"Conflicting image metadata: {image_key}")
            images[image_key] = image
        source = question["source_material"]
        if source is not None:
            validate_record(
                source, SOURCE_FIELDS, "question.source_material", required=("source",),
            )
            if sources.get(source["source"]) != source:
                raise ValueError(f"Missing or conflicting source metadata: {source['source']}")

        row["id"] = key
        row["image_key"] = image["image_key"] if image else None
        row["image_local_source"] = image["image_local_source"] if image else None
        row["image_original_source"] = image["image_original_source"] if image else None
        row["source"] = source["source"] if source else None
        rows.append(row)
    return rows


def localize(row, language):
    """Return a copy of a question row with the text in ``language``.

    Falls back to Dutch when no translation exists; ``language`` in the result
    is the language actually shown.
    """
    translations = row["translations"]
    language = normalize_language(language)
    if language not in translations:
        language = SOURCE_LANGUAGE
    return {**row, **translations[language], "language": language}


def load_questions(seed_path=None):
    """Read and validate the question seed file."""
    return validate_question_seed(load_seed_json(seed_path or DEFAULT_QUESTION_SEED))


def _sort_key(value):
    """Sort like SQLite: NULL before any text."""
    return (value is not None, value or "")


class QuestionRepository:
    """Select quiz questions from an immutable, in-memory list of question rows."""

    def __init__(self, questions):
        self._questions = tuple(questions)

    @classmethod
    def from_seed(cls, seed_path=None):
        return cls(load_questions(seed_path))

    def _active(self, level):
        return [
            row for row in self._questions
            if row["level"] == level and row.get("is_active", 1) == 1
        ]

    def get_available_topics(self, level, language="NL"):
        # Topics are language-independent (Dutch) keys; templates translate them.
        return sorted({row["topic"] for row in self._active(level)}, key=_sort_key)

    def get_topic_counts_for_level(
        self, level, amount, selected_topics=None, language="NL"
    ):
        selected_topics = normalize_selected_topics(selected_topics)
        available_by_topic = {}
        for row in sorted(
            self._active(level), key=lambda r: (_sort_key(r["topic"]), _sort_key(r["subtopic"]))
        ):
            if selected_topics and row["topic"] not in selected_topics:
                continue
            subtopics = available_by_topic.setdefault(row["topic"], {})
            subtopics[row["subtopic"]] = subtopics.get(row["subtopic"], 0) + 1
        return distribute_question_counts(available_by_topic, amount)

    def fetch_questions(self, level, amount, selected_topics=None, language="NL"):
        topic_counts, selected_total = self.get_topic_counts_for_level(
            level, amount, selected_topics, language
        )
        if selected_total == 0:
            return []

        rows_by_subtopic = {}
        for row in self._active(level):
            rows_by_subtopic.setdefault((row["topic"], row["subtopic"]), []).append(row)

        selected_rows = []
        for topic, subtopic_counts in topic_counts.items():
            for subtopic, count in subtopic_counts.items():
                if count <= 0:
                    continue
                candidates = rows_by_subtopic.get((topic, subtopic), [])
                selected_rows.extend(random.sample(candidates, min(count, len(candidates))))
        random.shuffle(selected_rows)
        return [localize(row, language) for row in selected_rows]

    def fetch_questions_by_ids(self, level, question_ids, language="NL"):
        normalized_ids = [
            int(question_id) for question_id in question_ids if str(question_id).strip()
        ]
        if not normalized_ids:
            return []
        row_map = {row["id"]: row for row in self._active(level)}
        return [localize(row_map[item], language) for item in normalized_ids if item in row_map]
