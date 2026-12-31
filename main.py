from fastapi import FastAPI 
from utils.auth import SECRET_KEY
from utils.child_mode_guard import ChildModeGuard
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from fastapi.staticfiles import StaticFiles
import os
import sqladmin
import shutil
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from dotenv import load_dotenv
from db.models import engine, Base
from pathlib import Path

load_dotenv()


app= FastAPI() 

# Added before SessionMiddleware so it runs inside it and can read the session.
app.add_middleware(ChildModeGuard)
# Render serves HTTPS. The web app is often on another origin, so the session
# cookie must be SameSite=None; Secure there. Local HTTP keeps Lax.
_session_https = bool(os.getenv("RENDER") or os.getenv("SESSION_HTTPS"))
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="session_cookie",
    max_age=1800000000000,  # 30 minutes in seconds
    same_site="none" if _session_https else "lax",
    https_only=_session_https,
)

# CORS middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Render terminates TLS in front of the app. Local uvicorn is HTTP only, and a
# redirect to https://localhost:8000 breaks the emulator and Expo Go.
if os.getenv("RENDER"):
    app.add_middleware(HTTPSRedirectMiddleware)

static_path = Path("static")
static_path.mkdir(exist_ok=True)

# Path to sqladmin's statics directory
sqladmin_static_path = os.path.join(os.path.dirname(sqladmin.__file__), "statics")

# Copy files from sqladmin/statics to your static/ dir
for item in os.listdir(sqladmin_static_path):
    src = os.path.join(sqladmin_static_path, item)
    dest = os.path.join(static_path, item)
    if os.path.isdir(src):
        shutil.copytree(src, dest, dirs_exist_ok=True)
    else:
        shutil.copy2(src, dest)

# Mount your static directory
app.mount("/static", StaticFiles(directory="static"), name="static")

media_path = Path("media")
media_path.mkdir(exist_ok=True)
app.mount("/media", StaticFiles(directory="media"), name="media")


##### DATABASE #####
Base.metadata.create_all(bind=engine)
from sqlalchemy import inspect, text

_pref_columns = {column["name"] for column in inspect(engine).get_columns("notification_prefs")} if "notification_prefs" in inspect(engine).get_table_names() else set()
if _pref_columns and "email_enabled" not in _pref_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE notification_prefs ADD COLUMN email_enabled BOOLEAN NOT NULL DEFAULT TRUE"))
_invite_columns = {column["name"] for column in inspect(engine).get_columns("invitations")} if "invitations" in inspect(engine).get_table_names() else set()
if _invite_columns and "permissions" not in _invite_columns:
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE invitations ADD COLUMN permissions JSON"))
##### ROUTERS #####
from routers import (
    account,
    care_access_history,
    care_calm_plan,
    care_documents,
    care_food,
    care_journey,
    care_lighthouse,
    care_medical_history,
    care_medicines,
    care_notes,
    care_observations,
    care_seizure_plan,
    care_share,
    cheers,
    child,
    child_mode,
    child_profile,
    coins,
    email_auth,
    family,
    game_play,
    games,
    games_catalog,
    grown_up_reset,
    learn_settings,
    learning,
    studio,
    learning_extra,
    notes,
    notifications,
    play_sessions,
    profile_photo,
    push,
    routine,
    today,
    users,
)

app.include_router(users.router)
app.include_router(email_auth.router)
app.include_router(profile_photo.router)
app.include_router(child_mode.router)
app.include_router(child_profile.router)
app.include_router(notes.router)
app.include_router(care_lighthouse.router)
app.include_router(care_food.router)
app.include_router(care_medicines.router)
app.include_router(care_calm_plan.router)
app.include_router(care_journey.router)
app.include_router(care_documents.router)
app.include_router(care_notes.router)
app.include_router(care_observations.router)
app.include_router(care_medical_history.router)
app.include_router(care_seizure_plan.router)
app.include_router(care_access_history.router)
app.include_router(care_share.router)
app.include_router(care_share.search_router)
app.include_router(care_share.public_router)
app.include_router(care_share.page_router)
app.include_router(today.router)
app.include_router(routine.router)
app.include_router(coins.router)
app.include_router(cheers.router)
app.include_router(push.router)
app.include_router(notifications.router)
app.include_router(account.router)
# Before child.router, so /family and /invite-requests are not read as /{child_id}.
app.include_router(family.router)
app.include_router(child.router)
app.include_router(learning_extra.router)
app.include_router(learning.router)
app.include_router(games_catalog.router)
app.include_router(games_catalog.children_router)
app.include_router(play_sessions.router)
app.include_router(learn_settings.router)
app.include_router(grown_up_reset.router)
app.include_router(studio.router)
from studio.engine import fail_interrupted_jobs
fail_interrupted_jobs()
app.include_router(game_play.router)
app.include_router(games.router)



##### SQLADMIN #####
from sqladmin import Admin
from utils.admin_auth import AdminAuth
from db.admin import (
    CategoryAdmin,
    ChildAdmin,
    FeedbackAdmin,
    GameAdmin,
    GameAttemptAdmin,
    GameOptionAdmin,
    GameQuestionAdmin,
    InvitationAdmin,
    ProfileAdmin,
    ScheduleSkillChildAdmin,
    SkillAdmin,
    StepAdmin,
    UserAdmin,
    VerificationOTPAdmin,
)

admin = Admin(app, engine, authentication_backend=AdminAuth())
admin.add_view(UserAdmin)
admin.add_view(ProfileAdmin)
admin.add_view(InvitationAdmin)
admin.add_view(VerificationOTPAdmin)
admin.add_view(ChildAdmin)
admin.add_view(CategoryAdmin)
admin.add_view(SkillAdmin)
admin.add_view(StepAdmin)
admin.add_view(FeedbackAdmin)
admin.add_view(ScheduleSkillChildAdmin)
admin.add_view(GameAdmin)
admin.add_view(GameQuestionAdmin)
admin.add_view(GameOptionAdmin)
admin.add_view(GameAttemptAdmin)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app)
