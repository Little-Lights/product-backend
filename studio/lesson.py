from collections import Counter
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator


class GameKind(str, Enum):
    QUIZ = "QUIZ"
    SPELLING = "SPELLING"
    DRAWING = "DRAWING"
    IMAGE_GUESS = "IMAGE_GUESS"


class Choice(BaseModel):
    text: str
    is_correct: bool = False


class StepDraft(BaseModel):
    title: str
    description: str
    thumbnail_prompt: str = Field(description="Detailed picture prompt: same characters, place, action, hands, and light. No text.")


class QuestionDraft(BaseModel):
    text: str
    hint: Optional[str] = Field(default=None, description="A short hint that helps without giving the answer away.")
    answer: Optional[str] = None
    letters: Optional[List[str]] = None
    image_prompt: Optional[str] = Field(default=None, description="Detailed picture prompt with the same characters. No text.")
    options: List[Choice] = Field(default_factory=list)


class LessonDraft(BaseModel):
    category_name: str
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
    game_type: GameKind
    questions: List[QuestionDraft] = Field(min_length=4, max_length=4)

    @model_validator(mode="after")
    def check_game(self):
        for step in self.steps:
            if not (step.thumbnail_prompt or "").strip():
                raise ValueError("Each step needs a picture prompt")
        choice = self.game_type in (GameKind.QUIZ, GameKind.IMAGE_GUESS)
        for question in self.questions:
            if not (question.hint or "").strip():
                raise ValueError("Each question needs a short hint")
            if choice:
                correct = [item for item in question.options if item.is_correct]
                if len(question.options) != 4 or len(correct) != 1:
                    raise ValueError("A choice question needs 4 options and one correct answer")
                if self.game_type == GameKind.IMAGE_GUESS and not (question.image_prompt or "").strip():
                    raise ValueError("Image guess needs a picture prompt")
            elif self.game_type == GameKind.SPELLING:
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
        return self
