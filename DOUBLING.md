# 運用版候補の起動と制限
このブランチは、以前のサンプルラボを残しながら、招待制・履歴保存型の /workspace を追加します。保存型のテストは SQLite/localhost で実施。Vercelのファイルシステムは永続DBに使わず、接続未設定なら503で停止します。

## Vercel Previewに必要な準備
1. 既存サービスと別の専用Postgresを作成し、空の専用DBのみに migrations/001_init.sql を適用。
2. `FD_DATABASE_URL` を Sensitive でPreviewのこのブランチだけに設定。プール接続＆TLS。本番切替や既存DBには同じ接続を使わない。
3. `FD_WORKSPACES_JSON` を Sensitive で同スコープに設定。形式は `{"workspace_id":"招待キーのSHA-256小文字16進64桁"}`。キーは24〜256文字のランダムな値。SHA-256のダイジェストだけを設定し、鍵そのものは本人に安全な経路で渡す。1キー1ワークスペース。VercelのDeployment Protectionも保持。
4. Google APIキーは既存設定を利用し、モデルIDを該当ブランチにも設定。Decisionの費用は1ワークスペース1日最大5呼出し。プレビュー初期値はオフ。曖昧な既知QAスキーマだけ判定、成功時はモデルバージョン・スキーマ別に再利用。継続課金は未設定。
5. `FD_LIVE_ENABLED=0` のまま、まず架空データで通し確認する。42種等の他社フォームの汎用対応や、第三者への無差別送信は実装対象ではない。

## 実送信の試験を承認したときだけ
受信側が機械送信を承認し、JSONで受付を返す公式HTTPS窓口に限定。相手の承認、送信者、目的、期限、受信条件を確認する。設定はサーバー管理者のみ。`FD_LIVE_ROUTES_JSON` の形式は `{"workspace_id":{"host.example":{"purpose":"資料請求","automation_consent":true,"endpoint":"https://host.example/authorized/intake"}}}`。許可済みURLと受信側実申出の対応を確認し、個別の台帳も登録したうえで、実行するキャンペーンの固定文面・宛先を確認して明示承認する。上限は初期3社/日、1回3社。相手側が `{"accepted":true,"idempotency_key":"リクエストと同じ値","receipt":"受付番号"}` を返した場合のみ成功。結果不明は自動再送しない。リダイレクト・内部ネットワーク宛ての送信なし。一般のWebフォーム・CAPTCHA・営業不可の窓口にはアクセスしない。
