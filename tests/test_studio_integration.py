from fastapi.testclient import TestClient


def test_both_studios_registered(tmp_path, monkeypatch):
    import app
    media = tmp_path / 'media'
    media.mkdir()
    monkeypatch.setattr(app, 'DATA', tmp_path)
    monkeypatch.setattr(app, 'MEDIA', media)
    monkeypatch.setattr(app, 'DB', tmp_path / 'studio.db')
    with TestClient(app.app, base_url='http://127.0.0.1') as client:
        home = client.get('/')
        assert home.status_code == 200
        assert '/creative-suite' in home.text
        assert '/static/clipper.html' in home.text
        assert client.get('/creative-suite').status_code == 200
        assert client.get('/static/clipper.html').status_code == 200
        assert client.post('/api/clipper/render').status_code == 422
