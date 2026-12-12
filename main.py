from fastapi import FastAPI, HTTPException
from utils.settings import SECRET_KEY
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from fastapi.staticfiles import StaticFiles
import os
import sqladmin
import shutil
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from db.models import engine, Base
from pathlib import Path
from utils.admin_auth import AdminAuth, AdminIPMiddleware
from utils.errors import http_exception_handler, unhandled_handler
from utils.rate_limit import RateLimitedError, rate_limited_handler


app= FastAPI()
app.add_exception_handler(RateLimitedError, rate_limited_handler)
app.add_exception_handler(HTTPException, http_exception_handler)
app.add_exception_handler(Exception, unhandled_handler) 

app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    session_cookie="session_cookie",
    max_age=1800000000000  # 30 minutes in seconds
)

# CORS middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_middleware(HTTPSRedirectMiddleware)
app.add_middleware(AdminIPMiddleware)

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
##### ROUTERS #####
from routers import child, games, learning, users

app.include_router(users.router)
app.include_router(child.router)
app.include_router(learning.router)
app.include_router(games.router)



##### SQLADMIN #####
from sqladmin import Admin
from db.admin import (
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