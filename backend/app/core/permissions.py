"""
権限（RBAC: ロール → パーミッション）。

コードでは「ロール名」ではなく「パーミッション」でチェックする:
  ❌ if user.role == "operator"   → ロールが増えるたびに全箇所を直すことになる
  ✅ require(Perm.ALARM_OPERATE)  → 対応表(ROLE_PERMISSIONS)だけ直せばよい

| 権限               | viewer | operator | engineer | admin |
|--------------------|:-----:|:--------:|:--------:|:-----:|
| read               |  ✅   |    ✅    |    ✅    |  ✅   |
| alarm:operate      |       |    ✅    |    ✅    |  ✅   |  確認(ACK)・復旧・コメント・手動発報
| mask:write         |       |    ✅    |    ✅    |  ✅   |  障害マスクの登録・取消
| facility:write     |       |          |    ✅    |  ✅   |  エリア・局舎・ノード・リンクの登録/変更/削除
| threshold:write    |       |          |          |  ✅   |
| user:manage        |       |          |          |  ✅   |  利用者・API キー
| telemetry:ingest   |  API キー専用（収集装置）                   |
| alarm:ingest       |  API キー専用（EMS / NMS からのアラーム）    |
"""
from enum import Enum


class Perm(str, Enum):
    READ = "read"
    ALARM_OPERATE = "alarm:operate"
    MASK_WRITE = "mask:write"
    FACILITY_WRITE = "facility:write"
    THRESHOLD_WRITE = "threshold:write"
    USER_MANAGE = "user:manage"
    TELEMETRY_INGEST = "telemetry:ingest"
    ALARM_INGEST = "alarm:ingest"


ROLE_PERMISSIONS: dict[str, set[Perm]] = {
    "viewer": {Perm.READ},
    "operator": {Perm.READ, Perm.ALARM_OPERATE, Perm.MASK_WRITE},
    "engineer": {Perm.READ, Perm.ALARM_OPERATE, Perm.MASK_WRITE, Perm.FACILITY_WRITE},
    "admin": {Perm.READ, Perm.ALARM_OPERATE, Perm.MASK_WRITE, Perm.FACILITY_WRITE, Perm.THRESHOLD_WRITE, Perm.USER_MANAGE},
}

# API キーに付与できる scope（機械に人の操作をさせない）
API_KEY_SCOPES: set[Perm] = {Perm.READ, Perm.TELEMETRY_INGEST, Perm.ALARM_INGEST}
