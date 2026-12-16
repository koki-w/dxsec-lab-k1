import io
import os
import secrets
from unittest.mock import patch

import pytest
from PIL import Image
from app import app, configure, users


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('SECRET_KEY', secrets.token_hex())
    for name in users:
        monkeypatch.setenv(name.upper() + '_PASSWORD', secrets.token_hex())
    monkeypatch.delenv('SMTP_HOST', raising=False)
    configure()
    app.config.update(TESTING=True, DATABASE=tmp_path / 'test.db')
    return app.test_client()


def post(c, path, **fields):
    with c.session_transaction() as s:
        fields['csrf'] = s['csrf']
    return c.post(path, data=fields)


def sign_in_as(c, user):
    assert c.get('/login').status_code == 200
    assert post(c, '/login', user=user, password=os.environ[user.upper() + '_PASSWORD']).status_code == 302


def save(c, path='/new', equipment='空調', result='正常', **fields):
    return post(c, path, equipment=equipment, day='2026-12-01', result=result,
                notes='点検済', **fields)


def test_permissions(client):
    c = client
    path = '/records/1'
    assert c.get('/').status_code == 302
    sign_in_as(c, 'staff1')
    assert c.get('/new').status_code == 200
    data = io.BytesIO()
    Image.new('RGB', (2000, 200)).save(data, 'PNG')
    data.seek(0)
    assert save(c, photo=(data, '../../test.png')).status_code == 302
    assert c.get(path + '/edit').status_code == 200
    assert save(c, path + '/edit', 'ポンプ').status_code == 302
    assert 'ポンプ' in c.get(path).text
    assert 'ポンプ' in c.get('/?q=ポン').text
    assert 'ポンプ' not in c.get('/?q=空調').text
    assert post(c, path + '/delete').status_code == 403
    post(c, '/logout')
    assert c.get(path + '/photo').status_code == 302
    sign_in_as(c, 'staff2')
    assert 'ポンプ' not in c.get('/').text
    for url in (path, path + '/photo', path + '/edit', '/admin'):
        assert c.get(url).status_code == 403
    assert save(c, path + '/edit').status_code == 403
    assert save(c).status_code == 302
    sign_in_as(c, 'admin')
    for name in ('ポンプ', '空調'):
        assert name in c.get('/admin').text
    im = Image.open(io.BytesIO(c.get(path + '/photo').data))
    assert im.format == 'JPEG' and im.width == 1600
    assert c.post(path + '/delete').status_code == 403
    assert c.get(path + '/delete').status_code == 200
    assert post(c, path + '/delete').status_code == 302
    assert c.get(path).status_code == 404
    assert c.get(path + '/photo').status_code == 404


def test_validation(client):
    sign_in_as(client, 'staff1')
    assert save(client, photo=(io.BytesIO(b'bad'), 'x.png')).status_code == 400
    assert save(client, photo=(io.BytesIO(bytes(2097153)), 'x.jpg')).status_code == 413
    assert save(client, result='invalid').status_code == 400


def test_mail(client, monkeypatch):
    sign_in_as(client, 'staff1')
    save(client, result='異常')
    assert '未送信' in client.get('/records/1').text
    monkeypatch.setenv('SMTP_HOST', 'smtp.example.org')
    monkeypatch.setenv('ADMIN_EMAIL', 'admin@example.org')
    monkeypatch.setenv('SMTP_FROM', 'app@example.org')
    with patch('app.smtplib.SMTP') as smtp:
        save(client, result='要注意')
        smtp.assert_not_called()
        save(client, '/records/2/edit', result='異常')
        msg = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        assert msg['To'] == 'admin@example.org' and '空調' in msg.get_content()
        smtp.side_effect = OSError
        save(client, result='異常')
        assert '送信失敗' in client.get('/records/3').text
