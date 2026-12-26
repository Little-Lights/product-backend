from fastapi import APIRouter, Depends, Request, HTTPException, status, UploadFile, File, Form
from db.models import get_db, User, Profile, VerificationOTP, Invitation, RoleType
from sqlalchemy.orm import Session
from sqlalchemy import desc, func
from schemas.users import (
    UserCreateModel,
    LoginModel,
    ProfileUpdate,
    UserEmailUpdate,
    UserPasswordChange,
    EmailVerificationRequest,
    ResendVerificationRequest,
    PasswordResetRequest,
    PasswordResetVerification,
)
from fastapi.responses import JSONResponse
from db.models import pwd_context
from utils.auth import get_current_user, create_session, end_session
from utils.notify import announce_invite_accepted
from utils.file_handler import save_image, delete_file, get_file_url
from utils.email_sender import generate_otp, send_verification_email, send_password_reset_email
from datetime import datetime, timedelta

router = APIRouter(prefix="/api/auth")


@router.post('/create-user')
async def create_user(request: Request, data: UserCreateModel, db: Session = Depends(get_db)):
    if data.password != data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match"
        )

    elif db.query(User).filter(User.email == data.email).first():
        return JSONResponse(
            {"detail": "Email already exists"},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    elif len(data.password) < 8:
        return JSONResponse(
            {"detail": "Password must be at least 8 characters long"},
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    invitation = None
    role = RoleType.PARENT
    if data.invitation_code:
        invitation = db.query(Invitation).filter(
            Invitation.code == data.invitation_code,
            Invitation.is_accepted == False,
        ).first()
        if not invitation:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation not found"
            )
        if invitation.email.lower() != data.email.lower():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This invitation was sent to a different email"
            )
        role = invitation.role

    new_user = User(
        email=data.email
    )
    new_user.set_password(data.password)
    db.add(new_user)
    try:
        db.commit()
        db.refresh(new_user)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    new_profile = Profile(
        user_id=new_user.id,
        name=data.name,
        role=role,
    )
    db.add(new_profile)
    if invitation:
        invitation.is_accepted = True
    try:
        db.commit()
        db.refresh(new_profile)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    await send_verification_otp(new_user.email, db)
    create_session(request, new_user)

    return JSONResponse({
        'detail': 'User created. Please check your email for verification code.',
        'user': {
            'id': new_user.id,
            'email': new_user.email,
            'is_verified': new_user.is_verified,
            'role': new_profile.role.name if new_profile.role else None,
        }
    }, status_code=status.HTTP_201_CREATED)


async def send_verification_otp(email: str, db: Session):
    """Generate and send a verification OTP to the user's email"""
    otp = generate_otp(6)
    expires_at = datetime.now() + timedelta(minutes=10)
    verification_otp = VerificationOTP(
        email=email,
        otp=otp,
        expires_at=expires_at
    )
    db.add(verification_otp)
    try:
        db.commit()
        send_verification_email(email, otp)
    except Exception as e:
        db.rollback()
        print(f"Error sending verification email: {e}")


async def send_password_reset_otp(email: str, db: Session):
    """Generate and send a password reset OTP to the user's email"""
    otp = generate_otp(6)
    expires_at = datetime.now() + timedelta(minutes=10)
    verification_otp = VerificationOTP(
        email=email,
        otp=otp,
        expires_at=expires_at
    )
    db.add(verification_otp)
    try:
        db.commit()
        send_password_reset_email(email, otp)
    except Exception as e:
        db.rollback()
        print(f"Error sending password reset email: {e}")


@router.post('/verify-email')
async def verify_email(data: EmailVerificationRequest, db: Session = Depends(get_db)):
    """Verify user's email using the provided OTP"""
    verification = db.query(VerificationOTP).filter(
        VerificationOTP.email == data.email,
        VerificationOTP.is_used == False
    ).order_by(desc(VerificationOTP.created_at)).first()

    if not verification:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No verification code found for this email"
        )

    if not verification.is_valid():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Please request a new one."
        )

    if verification.otp != data.otp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid verification code"
        )

    verification.mark_as_used()
    user = db.query(User).filter(User.email == data.email).first()
    if user:
        user.is_verified = True

    try:
        db.commit()
        return {"message": "Email verified successfully"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.post('/resend-verification')
async def resend_verification(data: ResendVerificationRequest, db: Session = Depends(get_db)):
    """Resend verification OTP to an existing user's email"""
    user = db.query(User).filter(User.email == data.email).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found with this email"
        )

    if user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already verified"
        )

    await send_verification_otp(user.email, db)
    return {"message": "Verification code sent. Please check your email."}


@router.delete('/delete-user')
async def delete_user(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    my_user = db.query(User).filter(User.id == current_user.id).first()
    if not my_user:
        raise HTTPException(detail="User not found, Unexpected error", status_code=status.HTTP_404_NOT_FOUND)
    db.delete(my_user)
    db.commit()
    return JSONResponse({'detail': "User deleted"}, status_code=status.HTTP_200_OK)


@router.post("/login")
def login(request: Request, data: LoginModel, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email).first()

    if not user or not user.verify_password(data.password):
        return JSONResponse(
            {'detail': "Invalid email or password is invalid"},
            status_code=status.HTTP_401_UNAUTHORIZED
        )

    create_session(request, user)
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "is_verified": user.is_verified,
        },
        "profile": {
            "id": profile.id if profile else None,
            "name": profile.name if profile else None,
            "role": profile.role.name if profile and profile.role else None,
        },
        "message": "Login successful"
    }


@router.post("/logout")
def logout(request: Request, current_user: User = Depends(get_current_user)):
    end_session(request)
    return {"message": "Logged out successfully"}


@router.patch("/profile/update")
async def update_profile(
    name: str = Form(None),
    avatar_file: UploadFile = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    update_data = {}
    if name is not None:
        update_data["name"] = name

    if update_data:
        try:
            validated_data = ProfileUpdate(**update_data)
            update_data = {k: v for k, v in validated_data.dict().items() if v is not None}
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Validation error: {str(e)}")

    old_avatar = None
    if avatar_file:
        old_avatar = profile.avatar_url
        update_data["avatar_url"] = await save_image(avatar_file)

    if not update_data:
        raise HTTPException(status_code=400, detail="No valid fields to update")

    db.query(Profile).filter(Profile.user_id == current_user.id).update(update_data)

    try:
        db.commit()
        db.refresh(profile)
        if name is not None and (profile.name or "").strip():
            accepted = (
                db.query(Invitation)
                .filter(
                    func.lower(Invitation.email) == (current_user.email or "").strip().lower(),
                    Invitation.is_accepted == True,  # noqa: E712
                )
                .all()
            )
            for invitation in accepted:
                announce_invite_accepted(db, invitation, current_user, profile)
        if old_avatar and avatar_file and old_avatar != "media/images/default.jpeg":
            delete_file(old_avatar)
        return {
            "id": profile.id,
            "name": profile.name,
            "role": profile.role.name if profile.role else None,
            "avatar_url": get_file_url(profile.avatar_url),
            "referral_code": profile.referral_code,
            "is_premium": profile.is_premium,
        }
    except Exception as e:
        db.rollback()
        if avatar_file and "avatar_url" in update_data:
            delete_file(update_data["avatar_url"])
        raise HTTPException(status_code=400, detail=str(e))


@router.patch("/profile/update/user-email")
async def update_user_profile(
    data: UserEmailUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    my_user = db.query(User).filter(User.id == current_user.id).first()

    if not my_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already exists")

    my_user.email = data.email
    db.commit()
    db.refresh(my_user)
    return {"message": "Email updated successfully", "email": my_user.email}


@router.post('/change-password')
async def change_password(
    data: UserPasswordChange,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    my_user = db.query(User).filter(User.id == current_user.id).first()

    if not my_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User Not Found"
        )

    if not pwd_context.verify(data.current_password, my_user.password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect password"
        )

    if data.new_password != data.confirm_new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password and Confirm Password didn't match"
        )

    if len(data.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long"
        )

    my_user.password = pwd_context.hash(data.new_password)
    db.commit()
    db.refresh(my_user)
    return {"message": "Password changed successfully."}


@router.get("/user/me")
def get_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Get the current user's profile"""
    profile = db.query(Profile).filter(Profile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Profile not found")

    return {
        "user": {
            "id": current_user.id,
            "email": current_user.email,
            "is_verified": current_user.is_verified,
            "is_active": current_user.is_active,
            "is_admin": current_user.is_admin,
            "created_at": current_user.created_at,
        },
        "profile": {
            "id": profile.id,
            "name": profile.name,
            "role": profile.role.name if profile.role else None,
            "avatar_url": get_file_url(profile.avatar_url),
            "referral_code": profile.referral_code,
            "total_referrals": profile.total_referrals,
            "is_premium": profile.is_premium,
        }
    }


def user_card(user: User, include_email: bool = False):
    profile = user.profile
    card = {
        "id": user.id,
        "name": profile.name if profile else None,
        "role": profile.role.name if profile and profile.role else None,
        "avatar_url": get_file_url(profile.avatar_url) if profile else None,
        "is_verified": user.is_verified,
    }
    if include_email:
        card["email"] = user.email
    return card


@router.get("/users")
def get_users(
    skip: int = 0,
    limit: int = 20,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Public cards for accounts. Emails stay off this list."""
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 100")
    total = db.query(User).count()
    users = db.query(User).order_by(User.id).offset(skip).limit(limit).all()
    return {
        "users": [user_card(user) for user in users],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/user/{user_id}")
def get_user(
    user_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Look up one account. Email is included."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user_card(user, include_email=True)


@router.post('/request-password-reset')
async def request_password_reset(data: PasswordResetRequest, db: Session = Depends(get_db)):
    """Send password reset OTP to user's email"""
    user = db.query(User).filter(User.email == data.email).first()

    if not user:
        return {"message": "If your email is registered with us, you will receive a password reset code shortly."}

    await send_password_reset_otp(user.email, db)
    return {"message": "If your email is registered with us, you will receive a password reset code shortly."}


@router.post('/reset-password')
async def reset_password(data: PasswordResetVerification, db: Session = Depends(get_db)):
    """Reset user password using OTP verification"""
    if data.new_password != data.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match"
        )

    if len(data.new_password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long"
        )

    verification = db.query(VerificationOTP).filter(
        VerificationOTP.email == data.email,
        VerificationOTP.is_used == False
    ).order_by(desc(VerificationOTP.created_at)).first()

    if not verification:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No valid password reset code found for this email"
        )

    if not verification.is_valid():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset code has expired. Please request a new one."
        )

    if verification.otp != data.otp:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid password reset code"
        )

    user = db.query(User).filter(User.email == data.email).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    verification.mark_as_used()
    user.set_password(data.new_password)

    try:
        db.commit()
        return {"message": "Password reset successfully"}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/verification-status")
def check_verification_status(current_user: User = Depends(get_current_user)):
    """Check if the current user's email is verified"""
    return {
        "is_verified": current_user.is_verified,
        "email": current_user.email,
        "message": "Your email is verified." if current_user.is_verified else "Your email is not verified. Please verify your email."
    }
