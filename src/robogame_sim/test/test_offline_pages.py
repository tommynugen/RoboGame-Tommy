"""The app's pages load with no internet: nothing comes from another host,
and the three.js the 3D pages import is served by the app itself."""

import glob
import json
import os
import re
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from robogame_sim import app_log, gamemaster

HERE = gamemaster.HERE
IMPORT = re.compile(r"""(?:from|import)\s*\(?\s*["']([^"']+)["']""")
PAGES_3D = ("arena_editor.html", "gazebo.html")


@pytest.fixture
def base():
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), gamemaster.handler(book=app_log.LogBook()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as file:
        return file.read()


def import_map(page):
    return json.loads(re.search(r'<script type="importmap">(.*?)</script>',
                                read(page), re.S).group(1))["imports"]


def test_no_page_loads_from_another_host():
    for path in glob.glob(os.path.join(HERE, "*.html")):
        page = read(path)
        loads = re.findall(r'<(?:script|link|img)\b[^>]*?(?:src|href)='
                           r'["\'](https?:[^"\']+)', page)
        loads += re.findall(r'@import[^;]*https?:[^;]+', page)
        assert not loads, os.path.basename(path)


@pytest.mark.parametrize("page", PAGES_3D)
def test_three_is_served_by_the_app(base, page):
    imports = import_map(page)
    wanted = {name for source in (read(page), read("arena_view3d.js"))
              for name in IMPORT.findall(source) if name.startswith("three")}
    assert "three" in wanted
    for name in wanted:
        url = imports.get(name) or (
            imports["three/addons/"] + name[len("three/addons/"):])
        with urllib.request.urlopen(base + url) as reply:
            assert reply.headers["Content-Type"].startswith("text/javascript")
            source = reply.read().decode()
        # What an addon imports by a relative path is there too.
        for other in IMPORT.findall(source):
            if other.startswith("."):
                path = os.path.normpath(
                    os.path.join(os.path.dirname(url), other))
                assert path in gamemaster.THREE_FILES, (name, other)


def test_nothing_else_is_served_from_the_folder(base):
    for path in ("/three/LICENSE", "/three/../gamemaster.py", "/three/"):
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(base + path)
        assert error.value.code == 404
