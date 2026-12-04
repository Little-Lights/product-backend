from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey,Enum,JSON,Date,Text ,create_engine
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

    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now, onupdate=datetime.now)


    # Relationship with Profile
    profile= relationship("Profile", uselist=False, back_populates="user", cascade="all, delete-orphan")
    user_feedbacks= relationship("Feedback", back_populates="user", cascade="all, delete-orphan")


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


class Profile(Base):
    __tablename__= "profiles"

    id= Column(Integer, primary_key=True)
    user_id= Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), unique=True, nullable=False)

    name= Column(String)
    role= Column(Enum(RoleType))
    avatar_url= Column(String(255), default="media/images/default.jpeg")
    referral_code = Column(String(6), unique=True, nullable=True)
    total_referrals= Column(Integer, default=0, nullable=True)

    is_premium= Column(Boolean, default=False)

    user= relationship("User", back_populates="profile")
    children= relationship("Child", back_populates="profile")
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
    email= Column(String)
    code= Column(String)
    is_accepted= Column(Boolean, default=False)
    created_at= Column(DateTime, default=datetime.now)

    profile= relationship("Profile", back_populates="invitations")

    def __repr__(self):
        return f"{self.id}- {self.email}"


class VerificationOTP(Base):
    __tablename__ = 'verification_otps'
    
    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False)
    otp = Column(String(10), nullable=False)
    created_at = Column(DateTime, default=datetime.now)
    expires_at = Column(DateTime, nullable=False)
    is_used = Column(Boolean, default=False)
    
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

    personalization_questions= Column(JSON, nullable=True)
    badges= Column(JSON, nullable=True)
    categories= Column(JSON, nullable=True, default=list)
    

    profile= relationship("Profile", back_populates="children")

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




class Skill(Base):
    __tablename__= "skills"
    id= Column(Integer, primary_key=True)

    title= Column(String(255), unique=True, nullable=False) 
    overview= Column(Text, nullable=False)
    thumbnail_url= Column(String(255))
    
    categories= Column(JSON)
    
    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    steps= relationship("Step", back_populates="skill", cascade="all, delete-orphan")
    skill_feedbacks= relationship("Feedback", back_populates="skill", cascade="all, delete-orphan")

    

    def __repr__(self):
        return f"{self.id}- {self.title}"


class Step(Base):
    __tablename__= "steps"

    id= Column(Integer, primary_key=True)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), nullable=False)

    title= Column(String(255))
    description= Column(Text)
    thumbnail_url= Column(String(255))
    video_url= Column(String(255))
    categories= Column(JSON)
    likes= Column(Integer, default=0)
    views= Column(Integer, default=0)

    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    skill= relationship("Skill", back_populates="steps")
    step_feedbacks= relationship("Feedback", back_populates="step", cascade="all, delete-orphan")

    def __repr__(self):
        return f"{self.id}- {self.title}"


class Feedback(Base):
    __tablename__= "feedbacks"

    id= Column(Integer, primary_key=True)
    user_id= Column(Integer, ForeignKey('users.id', ondelete="CASCADE"), nullable=False)
    skill_id= Column(Integer, ForeignKey('skills.id', ondelete="CASCADE"), nullable=False)
    step_id= Column(Integer, ForeignKey('steps.id', ondelete="CASCADE"), nullable=False)
    feedback= Column(Text)
    media_url= Column(String(255), nullable=True)
    created_at= Column(DateTime, default=datetime.now)
    updated_at= Column(DateTime, default=datetime.now, onupdate=datetime.now)

    step= relationship("Step", back_populates="step_feedbacks")
    user= relationship("User", back_populates="user_feedbacks")
    skill= relationship("Skill", back_populates="skill_feedbacks")

    def __repr__(self):
        return f"{self.id}- {self.feedback}"



