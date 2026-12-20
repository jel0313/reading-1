"""
モデル層: データベースから取り出したデータの「形」。

- リポジトリ（SQL）が DB の行をここのクラスに詰めて返し、サービス・コントローラーはこのクラスを受け渡す
- API の入出力の形（スキーマ層 app/schemas）とは別物。
  例: models.Alarm には並び替え用の sev_rank があるが、API のレスポンス（schemas.AlarmOut）には出さない
- ORM は使っていない（SQL は生で書く）ので、ただの dataclass
"""
