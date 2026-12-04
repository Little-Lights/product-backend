from sqladmin import ModelView

from .models import Child, Profile, User, Invitation


class UserAdmin(ModelView, model=User):
    column_list = [User.id, User.email, User.is_verified, User.is_active, User.is_admin]
    form_excluded_columns = [User.password, User.created_at, User.updated_at]


class ProfileAdmin(ModelView, model=Profile):
    column_list = [Profile.id, Profile.name, Profile.role, Profile.is_premium]


class InvitationAdmin(ModelView, model=Invitation):
    column_list = [Invitation.id, Invitation.email, Invitation.code, Invitation.is_accepted]

class ChildAdmin(ModelView, model=Child):
    column_list = [Child.id, Child.name, Child.gender, Child.points]
