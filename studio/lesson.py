from collections import Counter
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator

from utils.age_ranges import normalize_age_fields, range_for_key


class GameKind(str, Enum):
    QUIZ = "QUIZ"
    SPELLING = "SPELLING"
    DRAWING = "DRAWING"
    IMAGE_GUESS = "IMAGE_GUESS"


CHOICE_KINDS = {GameKind.QUIZ, GameKind.IMAGE_GUESS}


class Choice(BaseModel):
    text: str
    is_correct: bool = False


class StepDraft(BaseModel):
    title: str
    description: str
    thumbnail_prompt: str = Field(description="Detailed picture prompt: same characters, place, action, hands, and light. No text.")


class QuestionDraft(BaseModel):
    question_type: Optional[GameKind] = Field(
        default=None,
        description="QUIZ, IMAGE_GUESS, SPELLING, or DRAWING. Each question has its own type.",
    )
    text: str
    hint: Optional[str] = Field(default=None, description="A short hint that helps without giving the answer away.")
    answer: Optional[str] = None
    letters: Optional[List[str]] = None
    image_prompt: Optional[str] = Field(default=None, description="Detailed picture prompt with the same characters. No text.")
    options: List[Choice] = Field(default_factory=list)


def infer_question_type(question: dict, fallback: str = None) -> str:
    kind = (question.get("question_type") or "").strip()
    if kind in {item.value for item in GameKind}:
        return kind
    if fallback and fallback in {item.value for item in GameKind}:
        return fallback
    if question.get("letters"):
        return GameKind.SPELLING.value
    if question.get("image_prompt") or question.get("image_url"):
        return GameKind.IMAGE_GUESS.value
    if question.get("options"):
        return GameKind.QUIZ.value
    if question.get("answer"):
        return GameKind.DRAWING.value
    return GameKind.QUIZ.value


def normalize_lesson(lesson: dict) -> dict:
    if not lesson:
        return lesson
    packed = dict(lesson)
    packed = normalize_age_fields(packed)
    fallback = packed.pop("game_type", None)
    questions = []
    for question in packed.get("questions") or []:
        item = dict(question)
        item["question_type"] = infer_question_type(item, fallback)
        questions.append(item)
    packed["questions"] = questions
    return packed


class LessonDraft(BaseModel):
    category_name: str
    age_range: str = Field(description="One age range key from the given list, for example 3-6.")
    age_min: int = Field(ge=1, le=18)
    age_max: int = Field(ge=1, le=18)
    title: str
    overview: str
    thumbnail_prompt: str = Field(description="Detailed picture prompt: same characters, place, action, hands, and light. No text.")
    narration: str
    scene_prompts: List[str] = Field(
        min_length=3,
        max_length=3,
        description="Three detailed video shots in story order, same characters and place. No text.",
    )
    steps: List[StepDraft] = Field(min_length=3, max_length=5)
    questions: List[QuestionDraft] = Field(min_length=4, max_length=4)

    @model_validator(mode="before")
    @classmethod
    def fill_question_types(cls, data):
        if isinstance(data, dict):
            return normalize_lesson(data)
        return data

    @model_validator(mode="after")
    def check_game(self):
        for step in self.steps:
            if not (step.thumbnail_prompt or "").strip():
                raise ValueError("Each step needs a picture prompt")
        for question in self.questions:
            kind = question.question_type
            if kind is None:
                raise ValueError("Each question needs its own type")
            if not (question.hint or "").strip():
                raise ValueError("Each question needs a short hint")
            if kind in CHOICE_KINDS:
                correct = [item for item in question.options if item.is_correct]
                if len(question.options) != 4 or len(correct) != 1:
                    raise ValueError("A choice question needs 4 options and one correct answer")
                if any(not (item.text or "").strip() for item in question.options):
                    raise ValueError("Each option needs text")
                if kind == GameKind.IMAGE_GUESS and not (question.image_prompt or "").strip():
                    raise ValueError("A picture question needs a picture prompt")
            elif kind == GameKind.SPELLING:
                answer = (question.answer or "").strip()
                letters = [str(item).strip() for item in (question.letters or []) if str(item).strip()]
                if not answer or not letters:
                    raise ValueError("Spelling needs a word and letter tiles")
                needed = Counter(char.lower() for char in answer if char.isalnum())
                have = Counter(char.lower() for char in letters)
                if needed - have:
                    raise ValueError("Spelling tiles must include every letter of the word")
            elif not (question.answer or "").strip():
                raise ValueError("Drawing needs the letter or word to trace")
        chosen = range_for_key(self.age_range)
        if chosen is None:
            raise ValueError("Pick an age range from the list")
        if self.age_min != chosen["age_min"] or self.age_max != chosen["age_max"]:
            raise ValueError("Age range does not match the chosen band")
        if self.age_min > self.age_max:
            raise ValueError("Age range is backwards")
        return self
