import base64
import threading
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer

import pytest

from confbackup.errors import ConfigError
from confbackup.web import RequestHandler, WebApp, serve


@pytest.fixture
def app(project):
    return WebApp(project.config_path, clock=project.clock)


def post(app, url, **form):
    return app.post(url, {"csrf": app.csrf_token, **form})


@pytest.mark.parametrize(
    "path",
    ["/", "/sources/app", "/sources/new", "/sources/app/edit", "/sources/app/delete", "/log",
     "/api/status"],
)
def test_pages(app, path):
    assert app.get(path).status == 200


@pytest.mark.parametrize("path", ["/nothing", "/sources/nope", "/backups/99"])
def test_not_found(app, path):
    assert app.get(path).status == 404


def test_run_verify_restore(app, project):
    assert post(app, "/run", source="app", back="/sources/app").status == 303
    page = app.get("/backups/1")
    assert "a.conf" in page.body
    assert "kind=ok" in post(app, "/backups/1/verify").headers["Location"]
    assert "kind=ok" in post(app, "/backups/1/restore").headers["Location"]
    assert list((project.root / "backups" / "restore").iterdir())
    assert "№1" in app.get("/").body


def test_csrf_is_required(app):
    assert app.post("/run", {}).status == 403
    assert app.post("/run", {"csrf": "wrong"}).status == 403


def test_back_parameter_cannot_redirect_elsewhere(app):
    location = post(app, "/run", back="//evil.example").headers["Location"]
    assert location.startswith("/?")


def test_form_errors_keep_values(app):
    response = post(app, "/sources", name="x", path="/etc", enabled="on")
    assert response.status == 400 and "вне разрешённых" in response.body
    assert 'value="/etc"' in response.body


def test_create_edit_delete(app, project):
    (project.root / "src" / "x").mkdir()
    assert post(app, "/sources", name="x", path="src/x", keep_last="2", enabled="on").status == 303
    assert post(app, "/sources/x", path="src/x", description="<script>").status == 303
    assert "&lt;script&gt;" in app.get("/sources/x").body
    assert post(app, "/sources/x/delete").status == 303
    assert app.get("/sources/x").status == 404


def test_editing_needs_allowed_roots(app, project):
    del project.data["allowed_source_roots"]
    project.save()
    assert app.get("/sources/new").status == 403


def test_broken_config_shows_error_page(app, project):
    project.config_path.write_text("{")
    response = app.get("/")
    assert response.status == 500 and "Ошибка JSON" in response.body


@pytest.mark.parametrize(
    ("header", "allowed"),
    [(None, False), ("Bearer x", False), ("Basic !!!", False),
     ("Basic " + base64.b64encode(b"a:wrong").decode(), False),
     ("Basic " + base64.b64encode(b"admin:secret").decode(), True)],
)
def test_password(project, header, allowed):
    assert WebApp(project.config_path, password="secret").authorized(header) is allowed


def test_public_address_needs_password(project):
    with pytest.raises(ConfigError, match="CONFBACKUP_WEB_PASSWORD"):
        serve(project.config_path, host="0.0.0.0")


def test_http_server(project):
    app = WebApp(project.config_path, password="p")
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(RequestHandler, app=app))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with pytest.raises(urllib.error.HTTPError) as error:
            opener.open(url, timeout=5)
        assert error.value.code == 401
        auth = "Basic " + base64.b64encode(b"u:p").decode()
        with opener.open(urllib.request.Request(url, headers={"Authorization": auth}),
                         timeout=5) as response:
            assert response.status == 200 and "confbackup" in response.read().decode()
    finally:
        server.shutdown()
        server.server_close()
