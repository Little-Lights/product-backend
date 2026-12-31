from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey, Enum, JSON, Date, Text, UniqueConstraint, create_engine, true, false
from sqlalchemy.orm import sessionmaker,relationship
from sqlalchemy.ext.declarative import declarative_base
from dotenv import load_dotenv
from datetime import datetime, date
import os 
import enum 
from passlib.context import CryptContext
import random

load_dotenv()


DATABASE_URL= os.environ['DATABASE_URL']


engine= create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_recycle=300,
)


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# Password hashing
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)

    email = Column(String(255), unique=True, nullable=False)
    password = Column(String)

    is_verified= Column(Boolean, default=False)
    is_active= Column(Boolean, default=True)
    is_admin= Column(Boolean, default=False)
    delete_requested_at = Column(DateTime, nullable=True)
    delete_after = Column(DateTime, nullable=True, index=True)

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


    # Relationship with Profile
    profile= relationship("Profile", uselist=False, back_populates="user", cascade="all, delete-orphan")
    user_feedbacks= relationship("Feedback", back_populates="user", cascade="all, delete-orphan")
    scheduled_skills= relationship("ScheduleSkillChild", back_populates="user", cascade="all, delete-orphan")
    consent = relationship("UserConsent", uselist=False, back_populates="user", cascade="all, delete-orphan")


    def verify_password(self, plain_password):
        return pwd_context.verify(plain_password, self.password)

    def set_password(self, password):
        self.password= pwd_context.hash(password)


    def __repr__(self):
        return f"{self.id}- {self.email}"

         

class RoleType(enum.IntEnum):
    PARENT= 1
    GUARDIAN= 2
    EXTERNAL_ACCESS= 3
    FAMILY= 4
    CARER= 5
    THERAPIST= 6
    SCHOOL= 7


class Profile(Base):
    __tablename__= "profiles"

    id= Column(Integer, primary_key=True)
    user_id= Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), unique=True, nullable=False)

    name= Column(String)
    role= Column(Enum(RoleType))
    avatar_url= Column(String(255), default="media/images/default.jpeg")
    avatar_art_id= Column(String(40), nullable=True)
    referral_code = Column(String(6), unique=True, nullable=True)
    total_referrals= Column(Integer, default=0, nullable=True)

    is_premium= Column(Boolean, default=False)

    user= relationship("User", back_populates="profile")
    children= relationship("Child", back_populates="profile", cascade="all, delete-orphan")
    invitations= relationship("Invitation", back_populates="profile", cascade="all, delete-orphan")

    def __init__(self, **kwargs):
        """Auto-generate referral code only if it's missing"""
        super().__init__(**kwargs)
        if not self.referral_code:
            self.referral_code = self.create_random()

    @staticmethod
    def create_random():
        return "".join([str(random.randint(0, 9)) for _ in range(6)])

    def __repr__(self):
        return f"{self.id}- {self.name}"


class Invitation(Base):
    __tablename__= "invitations"

    id= Column(Integer, primary_key=True)
    profile_id= Column(Integer, ForeignKey('profiles.id', ondelete="CASCADE"), nullable=False)
    child_id= Column(Integer, ForeignKey('children.id', ondelete="CASCADE"), nullable=True)
    email= Column(String)
    code= Column(String)
    role= Column(Enum(RoleType), nullable=False, default=RoleType.GUARDIAN)
    is_accepted= Column(Boolean, default=False)
    created_at= Column(DateTime, default=datetime.now)
    expires_at= Column(DateTime, nullable=True)
    revoked_at= Column(DateTime, nullable=True)
    accepted_at= Column(DateTime, nullable=True)
    label= Column(String(80), nullable=True)
    permissions= Column(JSON, nullable=True)

    profile= relationship("Profile", back_populates="invitations")
    child= relationship("Child", back_populates="invitations")

    def __repr__(self):
        return f"{self.id}- {self.email}"


class VerificationOTP(Base):
    __tablename__ = 'verification_otps'
    
    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False)
    otp = Column(String(10), nullable=False)
    purpose = Column(String(20), nullable=True)
    code_hash = Column(String(64), nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=datetime.now)
    expires_at = Column(DateTime, nullable=False)
    is_used = Column(Boolean, default=False)
    consumed_at = Column(DateTime, nullable=True)
    
    def is_valid(self):
        """Check if the OTP is still valid (not expired and not used)"""
        return datetime.now() < self.expires_at and not self.is_used
    
    def mark_as_used(self):
        """Mark this OTP as used"""
        self.is_used = True

    def __repr__(self):
        return f"{self.id}- {self.email}"



class ChildCategory(str, enum.Enum):
    # Neurodevelopmental Conditions
    AUTISM = "Autism Spectrum Disorder (ASD)"
    ADHD = "Attention Deficit Hyperactivity Disorder (ADHD)"
    GDD = "Global Developmental Delay"
    INTELLECTUAL_DISABILITY = "Intellectual Disability"
    TOURETTE = "Tourette Syndrome"

    # Learning Differences
    DYSLEXIA = "Dyslexia"
    DYSCALCULIA = "Dyscalculia"
    DYSGRAPHIA = "Dysgraphia"
    DYSPRAXIA = "Dyspraxia (DCD)"

    # Genetic and Physical Conditions
    DOWN_SYNDROME = "Down Syndrome"
    FRAGILE_X = "Fragile X Syndrome"
    CEREBRAL_PALSY = "Cerebral Palsy"

    # Speech and Communication Conditions
    SPEECH_DELAY = "Speech and Language Delay"
    DLD = "Developmental Language Disorder"
    SELECTIVE_MUTISM = "Selective Mutism"
    STUTTERING = "Stuttering"

    # Sensory Conditions
    SPD = "Sensory Processing Difficulties"
    APD = "Auditory Processing Disorder"
    VISUAL_IMPAIRMENT = "Visual Impairment"
    HEARING_IMPAIRMENT = "Hearing Impairment"

    # Mental Health Conditions
    ANXIETY = "Anxiety Disorder"
    DEPRESSION = "Depression"
    OCD = "Obsessive Compulsive Disorder"
    PTSD = "Post-Traumatic Stress Disorder"

    # Behavioural Conditions
    ODD = "Oppositional Defiant Disorder"
    CONDUCT_DISORDER = "Conduct Disorder"
    DMDD = "Disruptive Mood Dysregulation Disorder"
    EMOTIONAL_REGULATION = "Emotional Regulation Difficulties"

    # Feeding and Eating Conditions
    ARFID = "Avoidant Restrictive Food Intake Disorder"
    PICA = "Pica"

    # General Categories
    NEURODIVERGENT = "Neurodivergent (Unspecified)"
    UNDER_ASSESSMENT = "Currently Under Assessment"
    OTHER = "Other"
    NONE = "No Known Conditions"
    NO_ANSWER = "Prefer Not to Say"


class GenderType(enum.IntEnum):
    MALE= 1
    FEMALE= 2
    OTHER= 3


class Child(Base): 
    __tablename__= "children"

    id= Column(Integer, primary_key=True)
    profile_id= Column(Integer, ForeignKey('profiles.id', ondelete="CASCADE"), nullable=False)
    
    name= Column(String)
    gender= Column(Enum(GenderType))
    birth_date= Column(Date)
    points= Column(Integer, default=100)
    
    avatar_url= Column(String(255), default="media/images/default.jpeg")
    avatar_art_id= Column(String(40), nullable=True)
    pronouns= Column(String(40), nullable=True)
    calls_you= Column(String(40), nullable=True)
    story= Column(JSON, nullable=True)
    story_note= Column(Text, nullable=True)
    loves= Column(JSON, nullable=True)
    communication= Column(JSON, nullable=True)
    communication_note= Column(Text, nullable=True)

    personalization_questions= Column(JSON, nullable=True)
    badges= Column(JSON, nullable=True)
    categories= Column(JSON, nullable=True, default=list)
    

    profile= relationship("Profile", back_populates="children")
    invitations= relationship("Invitation", back_populates="child")
    scheduled_skills= relationship("ScheduleSkillChild", back_populates="child", cascade="all, delete-orphan")
    game_attempts= relationship("GameAttempt", back_populates="child", cascade="all, delete-orphan")

    @property
    def age(self):
        if not self.birth_date:
            return None

        today = date.today()
        return today.year - self.birth_date.year - (
            (today.month, today.day) <
            (self.birth_date.month, self.birth_date.day)
        )

    def __repr__(self):
        return f"{self.id}- {self.name}"



class Category(Base):
    __tablename__= "categories"
    id= Column(Integer, primary_key=True)
    name= Column(String(255), unique=True, nullable=False)
    description= Column(Text, nullable=False)
    thumbnail_url= Column(String(255))


    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)
    
    skills= relationship("Skill", back_populates="category", cascade="all, delete-orphan")

    def __repr__(self):
        return f"{self.id}- {self.name}"



class Skill(Base):
    __tablename__= "skills"
    id= Column(Integer, primary_key=True)
    category_id= Column(Integer, ForeignKey('categories.id', ondelete="CASCADE"), nullable=False)

    title= Column(String(255), unique=True, nullable=False)
    overview= Column(Text, nullable=False)
    thumbnail_url= Column(String(255))
    video_url= Column(String(255))
    
    categories= Column(JSON)
    category_ids= Column(JSON, nullable=True)
    age_min= Column(Integer, nullable=True)
    age_max= Column(Integer, nullable=True)
    created_by= Column(Integer, ForeignKey('users.id', ondelete="SET NULL"), nullable=True)
    
    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    category= relationship("Category", back_populates="skills")
    steps= relationship("Step", back_populates="skill", cascade="all, delete-orphan")
    skill_feedbacks= relationship("Feedback", back_populates="skill", cascade="all, delete-orphan")
    scheduled_skills= relationship("ScheduleSkillChild", back_populates="skill", cascade="all, delete-orphan")
    game= relationship("Game", back_populates="skill", uselist=False, cascade="all, delete-orphan")

    

    def __repr__(self):
        return f"{self.id}- {self.title}"


class Step(Base):
    __tablename__= "steps"

    id= Column(Integer, primary_key=True)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), nullable=False)

    title= Column(String(255))
    description= Column(Text)
    thumbnail_url= Column(String(255))
    categories= Column(JSON)
    likes= Column(Integer, default=0)
    views= Column(Integer, default=0)

    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    skill= relationship("Skill", back_populates="steps")
    step_feedbacks= relationship("Feedback", back_populates="step", cascade="all, delete-orphan")

    def __repr__(self):
        return f"{self.id}- {self.title}"


class FeedbackCategory(enum.IntEnum):
    REPORT= 1
    COURSE_REQUEST= 2


class Feedback(Base):
    __tablename__= "feedbacks"

    id= Column(Integer, primary_key=True)
    user_id= Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), nullable=False)
    category= Column(Enum(FeedbackCategory), nullable=False, default=FeedbackCategory.REPORT)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), nullable=True)
    step_id= Column(Integer, ForeignKey('steps.id', ondelete="CASCADE"), nullable=True)
    feedback= Column(Text)
    media_url= Column(String(255), nullable=True)
    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    step= relationship("Step", back_populates="step_feedbacks")
    user= relationship("User", back_populates="user_feedbacks")
    skill= relationship("Skill", back_populates="skill_feedbacks")

    def __repr__(self):
        return f"{self.id}- {self.feedback}"


class TimeOfDay(enum.IntEnum):
    MORNING= 1
    AFTER_DINNER= 2
    BEDTIME= 3


class ScheduleSkillChild(Base):
    __tablename__= "schedule_skill_children"

    id= Column(Integer, primary_key=True)
    user_id= Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), nullable=False)
    child_id= Column(Integer, ForeignKey('children.id', ondelete="CASCADE"), nullable=False)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), nullable=False)

    days= Column(JSON, nullable=True, default=list)
    time_of_day= Column(Enum(TimeOfDay))

    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    user= relationship("User", back_populates="scheduled_skills")
    child= relationship("Child", back_populates="scheduled_skills")
    skill= relationship("Skill", back_populates="scheduled_skills")

    def __repr__(self):
        return f"{self.id}- child {self.child_id} skill {self.skill_id}"


class GameType(enum.IntEnum):
    QUIZ= 1
    SPELLING= 2
    DRAWING= 3
    IMAGE_GUESS= 4
    HYBRID= 5


class Game(Base):
    __tablename__= "games"

    id= Column(Integer, primary_key=True)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), unique=True, nullable=False)

    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    skill= relationship("Skill", back_populates="game")
    questions= relationship("GameQuestion", back_populates="game", cascade="all, delete-orphan")
    attempts= relationship("GameAttempt", back_populates="game", cascade="all, delete-orphan")

    def __repr__(self):
        return f"{self.id}- skill {self.skill_id}"


class GameQuestion(Base):
    __tablename__= "game_questions"

    id= Column(Integer, primary_key=True)
    game_id= Column(Integer, ForeignKey('games.id', ondelete="CASCADE"), nullable=False)

    text= Column(Text, nullable=False)
    image_url= Column(String(255), nullable=True)
    hint= Column(Text, nullable=True)
    answer= Column(String(255), nullable=True)
    letters= Column(JSON, nullable=True)
    question_type= Column(Enum(GameType), nullable=False)

    created_at= Column(DateTime, default=datetime.now)

    game= relationship("Game", back_populates="questions")
    options= relationship("GameOption", back_populates="question", cascade="all, delete-orphan")

    def __repr__(self):
        return f"{self.id}- {self.text}"


class GameOption(Base):
    __tablename__= "game_options"

    id= Column(Integer, primary_key=True)
    question_id= Column(Integer, ForeignKey('game_questions.id', ondelete="CASCADE"), nullable=False)

    text= Column(String(255), nullable=False)
    is_correct= Column(Boolean, default=False)

    question= relationship("GameQuestion", back_populates="options")

    def __repr__(self):
        return f"{self.id}- {self.text}"


class GameAttempt(Base):
    __tablename__= "game_attempts"

    id= Column(Integer, primary_key=True)
    child_id= Column(Integer, ForeignKey('children.id', ondelete="CASCADE"), nullable=False)
    game_id= Column(Integer, ForeignKey('games.id', ondelete="CASCADE"), nullable=False)

    score= Column(Integer, default=0)
    completed= Column(Boolean, default=False)
    hints_used= Column(Integer, nullable=False, default=0, server_default="0")
    hint_question_ids= Column(JSON, nullable=True)
    correct_answers= Column(Integer, nullable=True)
    total_questions= Column(Integer, nullable=True)
    created_at= Column(DateTime, default=datetime.now)
    completed_at= Column(DateTime, nullable=True)

    child= relationship("Child", back_populates="game_attempts")
    game= relationship("Game", back_populates="attempts")

    def __repr__(self):
        return f"{self.id}- child {self.child_id} game {self.game_id}"


def _now():
    return datetime.now()


class RateLimit(Base):
    __tablename__ = "rate_limits"

    key = Column(String(200), primary_key=True)
    window_start = Column(DateTime, nullable=False, default=_now)
    count = Column(Integer, nullable=False, default=0, server_default="0")
    locked_until = Column(DateTime, nullable=True)


class ChildModePin(Base):
    __tablename__ = "child_mode_pins"

    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("profiles.id", ondelete="CASCADE"), unique=True, nullable=False)
    pin_hash = Column(String(255), nullable=False)
    set_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class InviteRequest(Base):
    __tablename__ = "invite_requests"

    id = Column(Integer, primary_key=True)
    requester_name = Column(String(80), nullable=False)
    requester_email = Column(String(255), nullable=False, index=True)
    parent_email = Column(String(255), nullable=False, index=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    handled_at = Column(DateTime, nullable=True)
    outcome = Column(String(20), nullable=True)
    handled_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class GameHintUse(Base):
    __tablename__ = "game_hint_uses"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    question_id = Column(Integer, ForeignKey("game_questions.id", ondelete="CASCADE"), nullable=False)
    attempt_id = Column(Integer, ForeignKey("game_attempts.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)


class Routine(Base):
    __tablename__ = "routines"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(80), nullable=False)
    pic = Column(String(40), nullable=True)
    coins = Column(Integer, nullable=False, default=0, server_default="0")
    bonus = Column(Integer, nullable=False, default=0, server_default="0")
    help_level = Column(String(20), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)

    steps = relationship("RoutineStep", back_populates="routine", cascade="all, delete-orphan", order_by="RoutineStep.position")


class RoutineStep(Base):
    __tablename__ = "routine_steps"

    id = Column(Integer, primary_key=True)
    routine_id = Column(Integer, ForeignKey("routines.id", ondelete="CASCADE"), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    text = Column(String(200), nullable=False, default="")
    say = Column(String(200), nullable=True)
    pic = Column(String(40), nullable=True)
    photo_url = Column(String(255), nullable=True)

    routine = relationship("Routine", back_populates="steps")


class DayItem(Base):
    __tablename__ = "day_items"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    routine_id = Column(Integer, ForeignKey("routines.id", ondelete="CASCADE"), nullable=True)
    title = Column(String(120), nullable=False)
    icon = Column(String(40), nullable=True)
    detail = Column(String(200), nullable=True)
    days = Column(JSON, nullable=True)
    on_date = Column(Date, nullable=True)
    time_local = Column(String(5), nullable=False)
    timezone = Column(String(64), nullable=False)
    remind = Column(Boolean, nullable=False, default=False, server_default="0")
    remind_before_min = Column(Integer, nullable=True)
    location = Column(String(200), nullable=True)
    with_name = Column(String(120), nullable=True)
    outcome = Column(String(200), nullable=True)
    notes = Column(Text, nullable=True)
    who = Column(JSON, nullable=True)
    paused = Column(Boolean, nullable=False, default=False, server_default="0")
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class Note(Base):
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    kind = Column(String(10), nullable=False, default="note")
    body = Column(Text, nullable=False)
    tag = Column(String(40), nullable=True)
    skill_id = Column(Integer, ForeignKey("skills.id", ondelete="SET NULL"), nullable=True, index=True)
    day_item_id = Column(Integer, ForeignKey("day_items.id", ondelete="SET NULL"), nullable=True)
    happened_on = Column(Date, nullable=True)
    photo_url = Column(String(255), nullable=True)
    visible_to_family = Column(Boolean, nullable=False, default=True, server_default="1")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class PushToken(Base):
    __tablename__ = "push_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token = Column(String(255), nullable=False, unique=True)
    device_id = Column(String(100), nullable=True)
    platform = Column(String(20), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    last_seen_at = Column(DateTime, nullable=False, default=_now)
    disabled_at = Column(DateTime, nullable=True)


class ReminderSend(Base):
    __tablename__ = "reminder_sends"
    __table_args__ = (UniqueConstraint("day_item_id", "user_id", "due_at_utc", name="uq_reminder_sends_item_user_due"),)

    id = Column(Integer, primary_key=True)
    day_item_id = Column(Integer, ForeignKey("day_items.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    due_at_utc = Column(DateTime, nullable=False)
    sent_at = Column(DateTime, nullable=False, default=_now)
    tokens_sent = Column(Integer, nullable=False, default=0, server_default="0")


class Occurrence(Base):
    __tablename__ = "occurrences"
    __table_args__ = (UniqueConstraint("day_item_id", "on_date", name="uq_occurrences_item_date"),)

    id = Column(Integer, primary_key=True)
    day_item_id = Column(Integer, ForeignKey("day_items.id", ondelete="CASCADE"), nullable=False, index=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    routine_id = Column(Integer, ForeignKey("routines.id", ondelete="SET NULL"), nullable=True, index=True)
    on_date = Column(Date, nullable=False, index=True)
    state = Column(String(10), nullable=False)
    help = Column(String(20), nullable=True)
    note = Column(String(300), nullable=True)
    win = Column(Boolean, nullable=False, default=False, server_default="0")
    by_user = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CoinPrefs(Base):
    __tablename__ = "coin_prefs"

    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), primary_key=True)
    coins = Column(Integer, nullable=False, default=0, server_default="0")
    auto_approve = Column(Boolean, nullable=False, default=False, server_default="0")
    goal_reward_id = Column(Integer, nullable=True)
    wear = Column(String(40), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_now)


class CoinRequest(Base):
    __tablename__ = "coin_requests"

    id = Column(String(36), primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    routine_id = Column(Integer, ForeignKey("routines.id", ondelete="SET NULL"), nullable=True)
    day_item_id = Column(Integer, ForeignKey("day_items.id", ondelete="SET NULL"), nullable=True)
    on_date = Column(Date, nullable=False, index=True)
    help_choice = Column(String(10), nullable=False)
    coins = Column(Integer, nullable=False)
    bonus = Column(Integer, nullable=False, default=0, server_default="0")
    status = Column(String(10), nullable=False)
    requested_at = Column(DateTime, nullable=False, default=_now)
    decided_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    decided_via = Column(String(12), nullable=True)


class CoinLedger(Base):
    __tablename__ = "coin_ledger"
    __table_args__ = (UniqueConstraint("kind", "ref_id", name="uq_coin_ledger_kind_ref"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    delta = Column(Integer, nullable=False)
    kind = Column(String(20), nullable=False)
    ref_id = Column(String(36), nullable=False)
    subject_id = Column(String(40), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)


class ChildItem(Base):
    __tablename__ = "child_items"
    __table_args__ = (UniqueConstraint("child_id", "item_id", name="uq_child_items_child_item"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    item_id = Column(String(40), nullable=False)
    bought_at = Column(DateTime, nullable=False, default=_now)


class Reward(Base):
    __tablename__ = "rewards"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(40), nullable=False)
    pic = Column(String(40), nullable=False)
    cost = Column(Integer, nullable=False)
    giver_label = Column(String(40), nullable=False)
    active = Column(Boolean, nullable=False, default=True, server_default="1")
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)


class TreatRequest(Base):
    __tablename__ = "treat_requests"

    id = Column(String(36), primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    reward_id = Column(Integer, ForeignKey("rewards.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(10), nullable=False)
    asked_at = Column(DateTime, nullable=False, default=_now)
    done_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    done_at = Column(DateTime, nullable=True)


class Cheer(Base):
    __tablename__ = "cheers"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    from_user = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    text = Column(String(300), nullable=True)
    media_url = Column(String(255), nullable=True)
    media_kind = Column(String(10), nullable=True)
    media_type = Column(String(40), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    seen_at = Column(DateTime, nullable=True)


class MiniGamePlay(Base):
    __tablename__ = "mini_game_plays"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    game_key = Column(String(20), nullable=False)
    won = Column(Boolean, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_now)


class CareLighthouse(Base):
    __tablename__ = "care_lighthouses"
    __table_args__ = (UniqueConstraint("child_id", name="uq_care_lighthouses_child_id"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    bio = Column(Text, nullable=False, default="", server_default="")
    things_loved = Column(JSON, nullable=False, default=list)
    sensory_and_comfort = Column(JSON, nullable=False, default=list)
    daily_care_and_aids = Column(JSON, nullable=False, default=list)
    communication = Column(JSON, nullable=False, default=list)
    phrases = Column(JSON, nullable=False, default=list)
    talk_guidance = Column(Text, nullable=False, default="", server_default="")
    gp_name = Column(String(120), nullable=False, default="", server_default="")
    gp_phone = Column(String(40), nullable=False, default="", server_default="")
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareAllergy(Base):
    __tablename__ = "care_allergies"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    severity = Column(String(20), nullable=False)
    note = Column(Text, nullable=False, default="", server_default="")
    is_food_allergy = Column(Boolean, nullable=False, default=True, server_default=true())
    is_medicine_allergy = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareEmergencyStep(Base):
    __tablename__ = "care_emergency_steps"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    step_order = Column(Integer, nullable=False, default=0, server_default="0")
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareEmergencyContact(Base):
    __tablename__ = "care_emergency_contacts"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(80), nullable=False)
    role = Column(String(40), nullable=False)
    phone = Column(String(40), nullable=False)
    clinic = Column(String(120), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareSafeFood(Base):
    __tablename__ = "care_safe_foods"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    note = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareMealtimeTip(Base):
    __tablename__ = "care_mealtime_tips"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareMealCheckIn(Base):
    __tablename__ = "care_meal_check_ins"
    __table_args__ = (UniqueConstraint("child_id", "date_iso", name="uq_care_meal_check_ins_child_date"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    date_iso = Column(String(10), nullable=False)
    feeling = Column(String(32), nullable=False)
    logged_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    logged_by_name = Column(String(120), nullable=False, default="", server_default="")
    saved_at = Column(DateTime, nullable=False, default=_now)


class CareMedicine(Base):
    __tablename__ = "care_medicines"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    dose = Column(String(120), nullable=False)
    schedule_type = Column(String(20), nullable=False)
    scheduled_time = Column(String(40), nullable=True)
    max_in_24h = Column(Integer, nullable=False, default=1, server_default="1")
    prescribed_by = Column(String(120), nullable=True)
    notify_parents = Column(Boolean, nullable=False, default=True, server_default=true())
    show_on_lighthouse = Column(Boolean, nullable=False, default=True, server_default=true())
    archived = Column(Boolean, nullable=False, default=False, server_default=false())
    icon_key = Column(String(40), nullable=False, default="medicine", server_default="medicine")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareDoseLog(Base):
    __tablename__ = "care_dose_logs"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    medicine_id = Column(Integer, ForeignKey("care_medicines.id", ondelete="CASCADE"), nullable=False, index=True)
    dose = Column(String(120), nullable=False)
    logged_at = Column(DateTime, nullable=False, default=_now, index=True)
    logged_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    logged_by_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now)


class CareCalmPlan(Base):
    __tablename__ = "care_calm_plans"
    __table_args__ = (UniqueConstraint("child_id", name="uq_care_calm_plans_child_id"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    signs = Column(JSON, nullable=False, default=list)
    what_helps = Column(JSON, nullable=False, default=list)
    try_saying = Column(JSON, nullable=False, default=list)
    please_dont = Column(Text, nullable=False, default="", server_default="")
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareJourneyMoment(Base):
    __tablename__ = "care_journey_moments"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    body = Column(Text, nullable=False, default="", server_default="")
    tag = Column(String(32), nullable=False)
    date_iso = Column(String(10), nullable=False)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name = Column(String(120), nullable=False, default="", server_default="")
    photo_key = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareDocument(Base):
    __tablename__ = "care_documents"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    category = Column(String(32), nullable=False)
    source = Column(String(120), nullable=False, default="", server_default="")
    kind = Column(String(16), nullable=False)
    file_key = Column(String(500), nullable=True)
    size_bytes = Column(Integer, nullable=False, default=0, server_default="0")
    page_count = Column(Integer, nullable=True)
    added_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    added_by_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareNote(Base):
    __tablename__ = "care_notes"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(160), nullable=False)
    body = Column(Text, nullable=False, default="", server_default="")
    tag = Column(String(32), nullable=False)
    visibility = Column(String(32), nullable=False, default="parents", server_default="parents")
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareObservation(Base):
    __tablename__ = "care_observations"
    __table_args__ = (
        UniqueConstraint("child_id", "kind", "period_start", name="uq_care_observations_child_kind_period"),
    )

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(16), nullable=False)
    period_start = Column(String(10), nullable=False)
    mood = Column(String(32), nullable=False)
    sleep = Column(String(32), nullable=False)
    communication = Column(String(40), nullable=False)
    meals = Column(String(32), nullable=False)
    behaviour = Column(String(40), nullable=False)
    note = Column(Text, nullable=False, default="", server_default="")
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareShareLink(Base):
    __tablename__ = "care_share_links"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    recipient = Column(String(120), nullable=False)
    expiry = Column(String(20), nullable=False)
    sections = Column(JSON, nullable=False, default=dict)
    expires_at = Column(DateTime, nullable=True)
    revoked_at = Column(DateTime, nullable=True)
    view_count = Column(Integer, nullable=False, default=0, server_default="0")
    last_opened_at = Column(DateTime, nullable=True)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_name = Column(String(120), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now)
    token_encrypted = Column(Text, nullable=True)


class CareCondition(Base):
    __tablename__ = "care_conditions"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    note = Column(Text, nullable=False, default="", server_default="")
    kind = Column(String(20), nullable=False, default="condition", server_default="condition")
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareSeizurePlan(Base):
    __tablename__ = "care_seizure_plans"
    __table_args__ = (UniqueConstraint("child_id", name="uq_care_seizure_plans_child_id"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    banner_title = Column(String(160), nullable=False, default="", server_default="")
    banner_body = Column(String(240), nullable=False, default="", server_default="")
    looks_like = Column(JSON, nullable=False, default=list)
    steps = Column(JSON, nullable=False, default=list)
    medicine_location = Column(Text, nullable=False, default="", server_default="")
    rescue_medicine_id = Column(Integer, ForeignKey("care_medicines.id", ondelete="SET NULL"), nullable=True)
    updated_by_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class CareAccessEvent(Base):
    __tablename__ = "care_access_events"

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    actor_name = Column(String(120), nullable=False, default="", server_default="")
    share_id = Column(Integer, ForeignKey("care_share_links.id", ondelete="SET NULL"), nullable=True)
    kind = Column(String(40), nullable=False)
    title = Column(String(160), nullable=False)
    detail = Column(String(240), nullable=False, default="", server_default="")
    created_at = Column(DateTime, nullable=False, default=_now, index=True)


class NotificationPrefs(Base):
    __tablename__ = "notification_prefs"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    push_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    in_app_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    email_enabled = Column(Boolean, nullable=False, default=True, server_default=true())
    guardian = Column(Boolean, nullable=False, default=True, server_default=true())
    learning = Column(Boolean, nullable=False, default=True, server_default=true())
    calendar = Column(Boolean, nullable=False, default=True, server_default=true())
    care = Column(Boolean, nullable=False, default=True, server_default=true())
    safety = Column(Boolean, nullable=False, default=True, server_default=true())
    activity = Column(Boolean, nullable=False, default=True, server_default=true())
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    category = Column(String(20), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    title = Column(String(120), nullable=False)
    body = Column(String(300), nullable=False, default="", server_default="")
    href = Column(String(200), nullable=True)
    data = Column(JSON, nullable=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_now, index=True)


class NotificationSend(Base):
    __tablename__ = "notification_sends"
    __table_args__ = (
        UniqueConstraint("kind", "ref_id", "user_id", "due_at_utc", name="uq_notification_sends_kind_ref_user_due"),
    )

    id = Column(Integer, primary_key=True)
    kind = Column(String(40), nullable=False)
    ref_id = Column(Integer, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    due_at_utc = Column(DateTime, nullable=False)
    sent_at = Column(DateTime, nullable=False, default=_now)
class UserConsent(Base):
    __tablename__ = "user_consents"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    privacy_policy_version = Column(String(40), nullable=False, default="2026-12")
    terms_accepted_at = Column(DateTime, nullable=True)
    privacy_accepted_at = Column(DateTime, nullable=True)
    data_processing_agreed = Column(Boolean, nullable=False, default=False)
    product_updates_agreed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = relationship("User", back_populates="consent")

    def __repr__(self):
        return f"UserConsent(user_id={self.user_id}, version={self.privacy_policy_version})"


class GameTopic(Base):
    __tablename__ = "game_topics"

    slug = Column(String(80), primary_key=True)
    name = Column(String(120), nullable=False)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    icon_url = Column(String(255), nullable=True)


class LearnGame(Base):
    __tablename__ = "learn_games"

    slug = Column(String(80), primary_key=True)
    topic_slug = Column(String(80), ForeignKey("game_topics.slug"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    short_description = Column(String(200), nullable=False, default="", server_default="")
    kind = Column(String(20), nullable=False)
    tile_url = Column(String(255), nullable=True)
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    min_age = Column(Integer, nullable=True)
    max_age = Column(Integer, nullable=True)
    status = Column(String(20), nullable=False, default="coming_soon", server_default="coming_soon")
    uses_lessons = Column(Boolean, nullable=False, default=False, server_default=false())
    is_path = Column(Boolean, nullable=False, default=False, server_default=false())


class LearnGameStop(Base):
    __tablename__ = "learn_game_stops"
    __table_args__ = (UniqueConstraint("game_slug", "index", name="uq_learn_game_stops_game_index"),)

    id = Column(Integer, primary_key=True)
    game_slug = Column(String(80), ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False, index=True)
    stop_index = Column("index", Integer, nullable=False)
    slug = Column(String(80), nullable=False)
    title = Column(String(120), nullable=False)
    parent_description = Column(String(240), nullable=False, default="", server_default="")
    levels = Column(Integer, nullable=False, default=3, server_default="3")
    rules = Column(JSON, nullable=False, default=dict)


class LearnGamePack(Base):
    """Published game instances from the studio chat. Catalog packs are shared; personal packs belong to one grown-up."""

    __tablename__ = "learn_game_packs"

    id = Column(Integer, primary_key=True)
    game_slug = Column(String(80), ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)
    slug = Column(String(80), nullable=False)
    title = Column(String(120), nullable=False)
    parent_description = Column(String(240), nullable=False, default="", server_default="")
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(String(20), nullable=False, default="live", server_default="live")
    scope = Column(String(20), nullable=False, default="catalog", server_default="catalog")
    owner_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    created_at = Column(DateTime, nullable=False, default=_now)


class ChildGameProgress(Base):
    __tablename__ = "child_game_progress"
    __table_args__ = (UniqueConstraint("child_id", "game_slug", name="uq_child_game_progress_child_game"),)

    id = Column(Integer, primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    game_slug = Column(String(80), ForeignKey("learn_games.slug", ondelete="CASCADE"), nullable=False)
    current_stop = Column(Integer, nullable=False, default=1, server_default="1")
    current_level = Column(Integer, nullable=False, default=1, server_default="1")
    correct_streak = Column(Integer, nullable=False, default=0, server_default="0")
    wrong_streak = Column(Integer, nullable=False, default=0, server_default="0")
    completed_stops = Column(JSON, nullable=False, default=list)
    last_played_at = Column(DateTime, nullable=True)


class PlaySession(Base):
    __tablename__ = "play_sessions"

    id = Column(String(36), primary_key=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    started_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    game_slug = Column(String(80), ForeignKey("learn_games.slug", ondelete="SET NULL"), nullable=True)
    lesson_id = Column(Integer, ForeignKey("skills.id", ondelete="SET NULL"), nullable=True)
    mode = Column(String(20), nullable=False)
    planned_minutes = Column(Integer, nullable=True)
    tz = Column(String(64), nullable=True)
    started_at = Column(DateTime, nullable=False, default=_now)
    ended_at = Column(DateTime, nullable=True)
    end_reason = Column(String(20), nullable=True)
    stars_earned = Column(Integer, nullable=False, default=0, server_default="0")
    answers_correct = Column(Integer, nullable=False, default=0, server_default="0")
    answers_total = Column(Integer, nullable=False, default=0, server_default="0")
    round_progress = Column(Integer, nullable=False, default=0, server_default="0")
    start_stop = Column(Integer, nullable=True)
    end_stop = Column(Integer, nullable=True)


class AnswerEvent(Base):
    __tablename__ = "answer_events"

    id = Column(Integer, primary_key=True)
    session_id = Column(String(36), ForeignKey("play_sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    child_id = Column(Integer, ForeignKey("children.id", ondelete="CASCADE"), nullable=False, index=True)
    client_event_id = Column(String(64), nullable=False, unique=True)
    question_key = Column(String(120), nullable=False)
    stop_index = Column(Integer, nullable=False)
    level = Column(Integer, nullable=False)
    correct = Column(Boolean, nullable=False)
    used_hint = Column(Boolean, nullable=False, default=False, server_default=false())
    answered_at = Column(DateTime, nullable=False, default=_now)
    stars = Column(Integer, nullable=False, default=0, server_default="0")
    local_date = Column(Date, nullable=False, index=True)


class LearnSettings(Base):
    __tablename__ = "learn_settings"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    default_play_minutes = Column(Integer, nullable=False, default=15, server_default="15")
    timezone = Column(String(64), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_now, onupdate=_now)
