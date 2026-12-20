from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import InputModel


class RegisterRequest(InputModel):
    email: EmailStr  # EmailStr は email-validator ライブラリで形式チェックしてくれる
    password: str = Field(min_length=1, max_length=200)  # 強度チェックは security.py で行う
    display_name: str = Field(min_length=1, max_length=50)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # 秒


class ChangePasswordRequest(InputModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)
