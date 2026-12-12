from sqladmin import ModelView

from .models import (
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
    column_details_exclude_list = [User.password]
    form_excluded_columns = [User.password, User.created_at, User.updated_at]


class ProfileAdmin(BaseAdmin, model=Profile):
    column_list = [Profile.id, Profile.user_id, Profile.name, Profile.role, Profile.is_premium]


class InvitationAdmin(BaseAdmin, model=Invitation):
    column_list = [Invitation.id, Invitation.profile_id, Invitation.email, Invitation.is_accepted]
    column_details_exclude_list = [Invitation.code]
    form_excluded_columns = [Invitation.code]


class VerificationOTPAdmin(BaseAdmin, model=VerificationOTP):
    column_list = [VerificationOTP.id, VerificationOTP.email, VerificationOTP.is_used, VerificationOTP.expires_at]
    column_details_exclude_list = [VerificationOTP.otp]
    form_excluded_columns = [VerificationOTP.otp]


class ChildAdmin(BaseAdmin, model=Child):
    column_list = [Child.id, Child.profile_id, Child.name, Child.gender, Child.points]


class SkillAdmin(BaseAdmin, model=Skill):
    column_list = [Skill.id, Skill.title]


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
    column_list = [Game.id, Game.skill_id, Game.game_type]


class GameQuestionAdmin(BaseAdmin, model=GameQuestion):
    column_list = [GameQuestion.id, GameQuestion.game_id, GameQuestion.text]


class GameOptionAdmin(BaseAdmin, model=GameOption):
    column_list = [GameOption.id, GameOption.question_id, GameOption.text, GameOption.is_correct]


class GameAttemptAdmin(BaseAdmin, model=GameAttempt):
    column_list = [GameAttempt.id, GameAttempt.child_id, GameAttempt.game_id, GameAttempt.score, GameAttempt.completed]
