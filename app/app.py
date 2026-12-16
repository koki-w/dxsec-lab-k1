import io
import os
import secrets
import smtplib
import sqlite3
import ssl
from datetime import date
from email.message import EmailMessage
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from PIL import Image, ImageOps
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__, static_folder=None)
users = ('admin', 'staff1', 'staff2')
results = ('正常', '要注意', '異常')
limit = 2 * 1024 * 1024
app.config.update(DATABASE=Path(__file__).with_name('records.db'),
                  MAX_CONTENT_LENGTH=limit + 65536, SESSION_COOKIE_SAMESITE='Lax')


def configure():
    app.secret_key = os.environ['SECRET_KEY']
    app.config['ACCOUNTS'] = {
        name: generate_password_hash(os.environ[name.upper() + '_PASSWORD'])
        for name in users
    }


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('''CREATE TABLE IF NOT EXISTS records(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT, equipment TEXT,
            day TEXT, result TEXT, notes TEXT, photo BLOB, delivery TEXT)''')
    return g.db


@app.teardown_appcontext
def close_db(error):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


@app.before_request
def authorize():
    g.user = session.get('user')
    g.admin = g.user == 'admin'
    if request.endpoint != 'login' and g.user not in users:
        return redirect('/login')
    if request.method == 'POST':
        token = session.get('csrf')
        if not token or request.form.get('csrf') != token:
            abort(403)
    session.setdefault('csrf', secrets.token_hex(24))


@app.after_request
def headers(response):
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    return response


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        name = request.form.get('user')
        if name in users and check_password_hash(
                app.config['ACCOUNTS'][name], request.form.get('password', '')):
            session.clear()
            session['user'] = name
            session['csrf'] = secrets.token_hex(24)
            return redirect('/')
        flash('ユーザー名またはパスワードが違います。')
    return render_template('main.html', mode='login')


@app.post('/logout')
def logout():
    session.clear()
    return redirect('/login')


@app.get('/')
@app.get('/admin')
def index():
    if request.path == '/admin' and not g.admin:
        abort(403)
    q = request.args.get('q', '').strip()
    rows = db().execute('''SELECT id, owner, equipment, day, result, delivery
        FROM records WHERE (owner=? OR ?=1) AND instr(lower(equipment),lower(?))>0
        ORDER BY day DESC,id DESC''', (g.user, g.admin, q)).fetchall()
    return render_template('main.html', mode='list', rows=rows, q=q)


def record(rid):
    row = db().execute('''SELECT id,owner,equipment,day,result,notes,delivery,
        photo IS NOT NULL AS pictured FROM records WHERE id=?''', (rid,)).fetchone()
    if row is None:
        abort(404)
    if row['owner'] != g.user and not g.admin:
        abort(403)
    return row


@app.get('/records/<int:rid>')
def detail(rid):
    return render_template('main.html', mode='detail', r=record(rid))


@app.get('/records/<int:rid>/photo')
def photo(rid):
    record(rid)
    data = db().execute('SELECT photo FROM records WHERE id=?', (rid,)).fetchone()
    if not data or not data[0]:
        abort(404)
    return Response(data[0], mimetype='image/jpeg')


def read_photo():
    upload = request.files.get('photo')
    if not upload:
        return None
    fmt = {'.jpg': 'JPEG', '.jpeg': 'JPEG', '.png': 'PNG',
           '.webp': 'WEBP'}.get(Path(upload.filename).suffix.lower())
    if not fmt:
        abort(400, 'JPEG・PNG・WebP を選んでください。')
    data = upload.read(limit + 1)
    if len(data) > limit:
        abort(413)
    try:
        with Image.open(io.BytesIO(data), formats=[fmt]) as im:
            if im.width * im.height > 25000000:
                abort(400, '写真は2500万画素以内にしてください。')
            im.thumbnail((1600, 1600))
            output = io.BytesIO()
            ImageOps.exif_transpose(im).convert('RGB').save(output, 'JPEG', quality=85)
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        abort(400, '写真の形式または内容を確認してください。')


def notify(rid, equipment, day, notes):
    host = os.getenv('SMTP_HOST')
    recipient = os.getenv('ADMIN_EMAIL')
    sender = os.getenv('SMTP_FROM')
    if not all((host, recipient, sender)):
        return '未送信（メール未設定）'
    try:
        msg = EmailMessage()
        msg['To'], msg['From'] = recipient, sender
        msg['Subject'] = f'【異常】設備点検 #{rid}'
        msg.set_content(f'{day}  {equipment}  担当 {g.user}\n{notes}')
        with smtplib.SMTP(host, int(os.getenv('SMTP_PORT', '587')), timeout=5) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.getenv('SMTP_USER'):
                smtp.login(os.environ['SMTP_USER'], os.environ['SMTP_PASSWORD'])
            smtp.send_message(msg)
        return '送信済み'
    except (OSError, ValueError, KeyError, smtplib.SMTPException):
        return '送信失敗'


@app.route('/new', methods=['GET', 'POST'])
@app.route('/records/<int:rid>/edit', methods=['GET', 'POST'])
def edit(rid=None):
    if g.admin:
        abort(403)
    old = record(rid) if rid is not None else None
    if request.method == 'GET':
        return render_template('main.html', mode='edit', r=old or {},
                               today=date.today().isoformat(), results=results)
    equipment, day, result, notes = (request.form.get(k, '').strip()
                                     for k in ('equipment', 'day', 'result', 'notes'))
    try:
        day = date.fromisoformat(day).isoformat()
    except ValueError:
        abort(400, '点検日を確認してください。')
    if not 1 <= len(equipment) <= 100 or len(notes) > 4000 or result not in results:
        abort(400, '設備名・結果・所見を確認してください。')
    values = (equipment, day, result, notes, read_photo())
    with db() as conn:
        if old:
            cur = conn.execute('''UPDATE records SET equipment=?,day=?,result=?,notes=?,
                photo=coalesce(?,photo),delivery=NULL WHERE id=? AND owner=?''',
                               (*values, rid, g.user))
            if not cur.rowcount:
                abort(404)
        else:
            rid = conn.execute('''INSERT INTO records(equipment,day,result,notes,photo,owner)
                VALUES(?,?,?,?,?,?)''', (*values, g.user)).lastrowid
    flash('記録を保存しました。')
    if result == '異常':
        status = notify(rid, equipment, day, notes)
        with db() as conn:
            conn.execute('UPDATE records SET delivery=? WHERE id=?', (status, rid))
    return redirect(url_for('detail', rid=rid))


@app.route('/records/<int:rid>/delete', methods=['GET', 'POST'])
def delete(rid):
    if not g.admin:
        abort(403)
    row = record(rid)
    if request.method == 'GET':
        return render_template('main.html', mode='delete', r=row)
    with db() as conn:
        conn.execute('DELETE FROM records WHERE id=?', (rid,))
    flash('記録を削除しました。')
    return redirect('/')


if __name__ == '__main__':
    os.environ.setdefault('SECRET_KEY', secrets.token_urlsafe(48))
    for user in users:
        key = user.upper() + '_PASSWORD'
        if not os.getenv(key):
            if not os.isatty(1):
                raise SystemExit('端末から起動するか、各アカウントの環境変数を設定してください。')
            os.environ[key] = secrets.token_urlsafe(12)
            print(user, os.environ[key])
    configure()
    app.run(host='127.0.0.1', port=8080, debug=False)
