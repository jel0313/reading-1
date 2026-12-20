from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.api.schemas import InputModel


class RegisterIn(InputModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    display_name: str = Field(min_length=1, max_length=50)


class TokenOut(BaseModel):
    """
    ログイン結果。2FA が有効なユーザーは access_token の代わりに mfa_token が返る。
    → フロントは mfa_required を見て、認証コード入力画面に進む。
    """

    access_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    mfa_required: bool = False
    mfa_token: str | None = None


class MfaLoginIn(InputModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=20, description="6桁の認証コード または リカバリーコード")


class TokenIn(InputModel):
    token: str = Field(min_length=10, max_length=200)


class EmailIn(InputModel):
    email: EmailStr


class ResetPasswordIn(InputModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class ChangePasswordIn(InputModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str  # これを QR コードにして認証アプリで読み取る


class MfaCodeIn(InputModel):
    code: str = Field(pattern=r"^\d{6}$")


class MfaDisableIn(InputModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(pattern=r"^\d{6}$")


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]  # 平文を見せるのはこの 1 回だけ


class SessionOut(BaseModel):
    id: str
    user_agent: str | None
    ip_address: str | None
    last_used_at: datetime
    expires_at: datetime
    current: bool = False


class OAuthStartOut(BaseModel):
    authorize_url: str


class OAuthCallbackIn(InputModel):
    code: str = Field(min_length=1, max_length=500)
    state: str = Field(min_length=1, max_length=200)
