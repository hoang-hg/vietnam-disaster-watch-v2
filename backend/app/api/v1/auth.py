"""Authentication API routes - Clean Architecture with Service Layer."""

from fastapi import APIRouter, Depends, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, model_validator
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncSession

from ...core import auth
from ...core.database import get_db
from ...core.exceptions import AuthenticationError, ValidationError
from ...models import User as UserModel
from ...repositories.user_repository import UserRepository
from ...services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])
limiter = Limiter(key_func=get_remote_address)


def get_auth_service(db: AsyncSession = Depends(get_db)) -> AuthService:
    """Dependency to get AuthService instance."""
    repository = UserRepository(db)
    return AuthService(repository)


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    full_name: str | None = None
    favorite_province: str | None = None


class UserOut(BaseModel):
    id: int
    email: str
    full_name: str | None
    role: str
    favorite_province: str | None

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    token_type: str
    user: UserOut


@router.post(
    "/register",
    response_model=UserOut,
    summary="Register user",
    description="Create a new user account. Rate limited to 3 registrations per hour.",
    response_description="Created user information",
)
@limiter.limit("3/hour")  # Max 3 registrations per hour to prevent spam
async def register(
    request: Request,
    user_in: UserCreate,
    service: AuthService = Depends(get_auth_service),
):
    """
    Register a new user.

    Uses AuthService for business logic (Clean Architecture).
    """
    try:
        new_user = await service.register_user(
            email=user_in.email,
            password=user_in.password,
            full_name=user_in.full_name,
            favorite_province=user_in.favorite_province,
        )
        return new_user
    except ValueError as e:
        raise ValidationError(message=str(e), details={"field": "registration"})


@router.post(
    "/login",
    response_model=Token,
    summary="Login",
    description="Authenticate user and receive JWT access token. Rate limited to 5 attempts per 15 minutes.",
    response_description="Access token and user information",
)
@limiter.limit("5/15minute")  # Strict Anti-Spam (5 attempts per 15 mins)
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    service: AuthService = Depends(get_auth_service),
):
    """
    Login user and return JWT token.

    Uses AuthService for business logic (Clean Architecture).
    """
    user = await service.authenticate_user(form_data.username, form_data.password)
    if not user:
        raise AuthenticationError(
            message="Email hoặc mật khẩu không chính xác.", details={"field": "credentials"}
        )

    access_token = await service.create_access_token_for_user(user)
    return {"access_token": access_token, "token_type": "bearer", "user": user}


@router.post(
    "/logout",
    summary="Logout",
    description="Logout endpoint. While JWT is stateless, this can be used for logging or future-proofing blocklists.",
    response_description="Success message",
)
async def logout(current_user: UserModel = Depends(auth.get_current_user)):
    """
    Standard logout endpoint. While JWT is stateless,
    this can be used for logging or future-proofing blocklists.
    """
    return {"message": "Đăng xuất thành công."}


@router.get(
    "/me",
    response_model=UserOut,
    summary="Get current user",
    description="Get information about the currently authenticated user",
    response_description="Current user information",
)
async def read_users_me(current_user: UserModel = Depends(auth.get_current_user)):
    """Get information about the currently authenticated user."""
    return current_user


class UserUpdate(BaseModel):
    favorite_province: str | None = None


@router.put(
    "/me/preferences",
    response_model=UserOut,
    summary="Update user preferences",
    description="Update user preferences such as favorite province",
    response_description="Updated user information",
)
async def update_user_preferences(
    update_in: UserUpdate,
    current_user: UserModel = Depends(auth.get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """
    Update user preferences.

    Uses AuthService for business logic (Clean Architecture).
    """
    updated_user = await service.update_user_preferences(
        user_id=current_user.id,
        favorite_province=update_in.favorite_province,
    )
    if not updated_user:
        raise NotFoundError(message="User not found", details={"user_id": current_user.id})
    return updated_user


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8)
    confirm_password: str

    @model_validator(mode="after")
    def check_passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Mật khẩu mới không khớp nhau.")
        return self


@router.post("/change-password", status_code=200)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: UserModel = Depends(auth.get_current_user),
    service: AuthService = Depends(get_auth_service),
):
    """
    Change user password.

    Uses AuthService for business logic (Clean Architecture).
    """
    try:
        await service.change_password(
            user_id=current_user.id,
            current_password=payload.current_password,
            new_password=payload.new_password,
        )
        return {"message": "Đổi mật khẩu thành công. Các phiên đăng nhập khác đã bị hủy."}
    except ValueError as e:
        raise ValidationError(message=str(e), details={"field": "password"})


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    new_password: str = Field(..., min_length=8)
    confirm_password: str

    admin_secret: str | None = None

    @model_validator(mode="after")
    def check_passwords_match(self):
        if self.new_password != self.confirm_password:
            raise ValueError("Mật khẩu xác nhận không khớp.")
        return self


@router.post("/reset-password", status_code=200)
@limiter.limit("5/hour")
async def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    service: AuthService = Depends(get_auth_service),
):
    """
    Reset user password (admin only).

    Uses AuthService for business logic (Clean Architecture).
    """
    if not payload.admin_secret:
        from ...core.exceptions import AuthorizationError

        raise AuthorizationError(
            message="Chức năng tự đặt lại mật khẩu đang tạm khóa (chưa có Email SMTP). Vui lòng liên hệ Admin để cấp lại mật khẩu.",
            details={"feature": "password_reset"},
        )

    try:
        await service.reset_password(
            email=payload.email,
            new_password=payload.new_password,
            admin_secret=payload.admin_secret,
        )
        return {
            "message": "Mật khẩu đã được đặt lại thành công. Các phiên đăng nhập cũ đã hết hiệu lực."
        }
    except ValueError as e:
        error_msg = str(e)
        if "tạm khóa" in error_msg:
            from ...core.exceptions import AuthorizationError

            raise AuthorizationError(message=error_msg)
        raise NotFoundError(message=error_msg)
