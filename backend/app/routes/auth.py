"""
Authentication Router for FIXORA API.
Exposes endpoints for user registration, login (JWT token generation),
and current authenticated user profile retrieval.
"""
import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import User
from app.schemas.auth import TokenResponse, UserLoginRequest, UserRegisterRequest, UserResponse
from app.security.authentication import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)

logger = logging.getLogger("fixora.routes.auth")

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register New User Account",
    responses={
        201: {"description": "User account successfully created"},
        400: {"description": "Email already registered or validation failure"},
        422: {"description": "Input validation error (e.g. weak password, invalid email format)"},
    },
)
def register_user(
    payload: UserRegisterRequest,
    db: Session = Depends(get_db),
) -> User:
    """
    Register a new user account:
    - Validates email address format
    - Enforces strong password criteria (uppercase, lowercase, number, symbol, min 8 chars)
    - Verifies that email is not already registered
    - Hashes password securely using Argon2
    - Stores new user in database and returns profile without password hash
    """
    normalized_email = payload.email.lower().strip()

    # Check if email is already taken
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered. Please log in or use a different email.",
        )

    # Hash password securely using Argon2
    hashed = hash_password(payload.password)

    new_user = User(
        full_name=payload.full_name.strip(),
        email=normalized_email,
        password_hash=hashed,
        is_active=True,
    )

    try:
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        logger.info("Successfully registered user id=%s with email=%s", new_user.id, normalized_email)
        return new_user
    except IntegrityError as exc:
        db.rollback()
        logger.warning("Database integrity error during user registration: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already registered",
        )
    except Exception as exc:
        db.rollback()
        logger.error("Unexpected error during user registration: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while creating user account",
        )


@router.post(
    "/login",
    response_model=TokenResponse,
    status_code=status.HTTP_200_OK,
    summary="Authenticate User and Generate Access Token",
    responses={
        200: {"description": "Successfully authenticated; returns JWT access token"},
        401: {"description": "Invalid email or password credentials"},
        403: {"description": "User account is inactive"},
    },
)
def login_user(
    payload: UserLoginRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """
    Authenticate user credentials and generate a JWT access token:
    - Verifies email and password using Argon2 constant-time verification
    - Ensures user account is active
    - Issues a signed JWT access token with expiration
    """
    normalized_email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == normalized_email).first()

    # Generic invalid credentials error to prevent user enumeration
    invalid_creds_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid email or password",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if not user or not verify_password(payload.password, user.password_hash):
        logger.warning("Failed login attempt for email=%s", normalized_email)
        raise invalid_creds_exception

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive. Please contact support.",
        )

    # Issue signed JWT token
    access_token = create_access_token(
        data={"sub": str(user.id), "email": user.email}
    )
    logger.info("User id=%s successfully logged in", user.id)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
    )


@router.get(
    "/me",
    response_model=UserResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve Current Authenticated User Profile",
    responses={
        200: {"description": "Current user profile retrieved successfully"},
        401: {"description": "Missing, invalid, or expired JWT token"},
        403: {"description": "Account is inactive"},
    },
)
def get_current_user_profile(
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Retrieve profile details of the currently authenticated user.
    Requires a valid JWT Bearer token in the Authorization header.
    Can be tested in Swagger UI using the Authorize button.
    """
    return current_user
