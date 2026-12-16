# 設備点検台帳

Python 3.11 以上を使います。リポジトリ直下で初回に仮想環境を作成してください。
CI と同じ Python 3.12 を使う場合は python3.11 を python3.12 に置き換えます。

    python3.11 -m venv ../dxsec-lab-venv
    source ../dxsec-lab-venv/bin/activate
    python3 -m pip install -r app/requirements.txt

起動時はリポジトリ直下から次を実行します。検査も同じ仮想環境で実行してください。

    source ../dxsec-lab-venv/bin/activate
    cd app
    python3 app.py

http://127.0.0.1:8080/ を開きます。終了は Ctrl+C です。
未設定のパスワードは起動ごとに生成され、起動端末だけに表示されます。画面共有はブラウザだけにしてください。
固定する場合は起動前に ADMIN_PASSWORD、STAFF1_PASSWORD、STAFF2_PASSWORD、SECRET_KEY を環境変数で指定します。
記録と写真は app/records.db に残ります。端末とファイルにアクセスできる人を限定してください。

## デモの流れ

1. staff1 で「記録を追加」から設備名、点検日、結果、所見を入力し、写真を選んで保存します。詳細で写真を確認し「修正する」で結果を異常に変更します。
2. ログアウトし staff2 で同じ設備名を検索します。staff1 の記録は表示されません。別の記録を登録します。
3. admin で両方の記録とメールの状態を確認します。詳細の「削除の確認」から削除すると写真も消えます。

## メール

異常として保存するたびに通知します。起動前に SMTP_HOST、SMTP_FROM、ADMIN_EMAIL を環境変数として指定してください。
STARTTLS 対応サーバーを使用し、SMTP_PORT の既定値は 587 です。認証が必要な場合は SMTP_USER と SMTP_PASSWORD も指定します。
未設定や失敗時にも記録は残り、一覧と詳細に状態が出ます。自動再送はありません。設定後に異常のまま再保存すると送信できます。
