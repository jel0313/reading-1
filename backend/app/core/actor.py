"""ログイン中のユーザー（操作する人＝actor）を表す型。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Actor:
    id: int
    email: str
    display_name: str
    role: str  # "user" | "admin"
    ip: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"
