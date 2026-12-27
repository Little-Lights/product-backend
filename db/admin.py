from sqladmin import ModelView

from .models import (
    Category,
    Child,
    Feedback,
    Game,
    GameAttempt,
    GameOption,
    GameQuestion,
    Invitation,
    Profile,
    ScheduleSkillChild,
    Skill,
    Step,
    User,
    VerificationOTP,
)


class BaseAdmin(ModelView):
    """Show columns and foreign keys. Skip relationship() fields."""

    def get_form_columns(self):
        return [name for name in super().get_form_columns() if name not in self._relation_names]

    def get_details_columns(self):
        return [name for name in super().get_details_columns() if name not in self._relation_names]


class UserAdmin(BaseAdmin, model=User):
    column_list = [User.id, User.email, User.is_verified, User.is_active, User.is_admin]
    form_excluded_columns = [User.password, User.created_at, User.updated_at]


class ProfileAdmin(BaseAdmin, model=Profile):
    column_list = [Profile.id, Profile.user_id, Profile.name, Profile.role, Profile.is_premium]


class InvitationAdmin(BaseAdmin, model=Invitation):
    column_list = [Invitation.id, Invitation.profile_id, Invitation.email, Invitation.code, Invitation.is_accepted]


class VerificationOTPAdmin(BaseAdmin, model=VerificationOTP):
    column_list = [VerificationOTP.id, VerificationOTP.email, VerificationOTP.is_used, VerificationOTP.expires_at]


class ChildAdmin(BaseAdmin, model=Child):
    column_list = [Child.id, Child.profile_id, Child.name, Child.gender, Child.points]


class CategoryAdmin(BaseAdmin, model=Category):
    column_list = [Category.id, Category.name, Category.description]


class SkillAdmin(BaseAdmin, model=Skill):
    column_list = [Skill.id, Skill.category_id, Skill.title, Skill.age_min, Skill.age_max, Skill.created_by]


class StepAdmin(BaseAdmin, model=Step):
    column_list = [Step.id, Step.skill_id, Step.title]


class FeedbackAdmin(BaseAdmin, model=Feedback):
    column_list = [Feedback.id, Feedback.user_id, Feedback.skill_id, Feedback.step_id]


class ScheduleSkillChildAdmin(BaseAdmin, model=ScheduleSkillChild):
    column_list = [
        ScheduleSkillChild.id,
        ScheduleSkillChild.user_id,
        ScheduleSkillChild.child_id,
        ScheduleSkillChild.skill_id,
        ScheduleSkillChild.time_of_day,
    ]


class GameAdmin(BaseAdmin, model=Game):
    column_list = [Game.id, Game.skill_id]


class GameQuestionAdmin(BaseAdmin, model=GameQuestion):
    column_list = [GameQuestion.id, GameQuestion.game_id, GameQuestion.question_type, GameQuestion.text]


class GameOptionAdmin(BaseAdmin, model=GameOption):
    column_list = [GameOption.id, GameOption.question_id, GameOption.text, GameOption.is_correct]


class GameAttemptAdmin(BaseAdmin, model=GameAttempt):
    column_list = [GameAttempt.id, GameAttempt.child_id, GameAttempt.game_id, GameAttempt.score, GameAttempt.completed]
