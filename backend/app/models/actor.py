"""「このリクエストを送ってきたのは誰か」。依存関係（app/dependencies.py）が作り、サービスに渡す。"""
from dataclasses import dataclass, field

from app.core.permissions import Perm


@dataclass(frozen=True)
class Actor:
    kind: str                       # "user"（人）| "api_key"（機械）
    id: int
    name: str
    role: str | None                # 人のときだけ
    perms: frozenset[Perm] = field(default_factory=frozenset)
    ip: str | None = None
    session_id: str | None = None

    def can(self, perm: Perm) -> bool:
        return perm in self.perms

    @property
    def user_id(self) -> int | None:
        """人なら利用者 ID、機械なら None（アラームの履歴などで「誰が」を記録するとき用）。"""
        return self.id if self.kind == "user" else None
