import ast
import os
from pathlib import Path

import pytest
import requests

# Charts are never shown during tests
os.environ.setdefault("MPLBACKEND", "Agg")

PROJECT_DIR = Path(__file__).resolve().parent.parent / "aruba-energy-prediction"
SOURCE_DIR = PROJECT_DIR / "src"
WIND_DIR = PROJECT_DIR / "data/raw/wind"
SNAPSHOT_DIR = WIND_DIR / "snapshots"


def load_definitions(script_name):
    # The project's scripts run their steps at the bottom when they are
    # loaded. For testing, only the imports, the constants (UPPER_CASE
    # names) and the function definitions are run, so no files are read
    # or written and no network requests are made.
    script_path = SOURCE_DIR / script_name
    tree = ast.parse(script_path.read_text(encoding="utf-8"))

    kept = [
        node for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef))
        or (
            isinstance(node, ast.Assign)
            and all(
                isinstance(target, ast.Name) and target.id.isupper()
                for target in node.targets
            )
        )
    ]

    namespace = {"__file__": str(script_path)}
    module = ast.Module(body=kept, type_ignores=[])
    exec(compile(module, str(script_path), "exec"), namespace)

    return namespace


@pytest.fixture(scope="session")
def scraper():
    return load_definitions("scrape_wind_sources.py")


@pytest.fixture(scope="session")
def wind_model():
    return load_definitions("build_wind_power.py")


@pytest.fixture(autouse=True)
def fresh_robots_cache(request):
    # robots.txt rules are cached per site; start every test empty
    if "scraper" in request.fixturenames:
        request.getfixturevalue("scraper")["read_robots"].cache_clear()


@pytest.fixture(scope="session")
def farm_html():
    return (SNAPSHOT_DIR / "vader_piet_wikipedia.html").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def turbine_csv():
    return (SNAPSHOT_DIR / "oedb_turbine_data.csv").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def curve_csv():
    return (SNAPSHOT_DIR / "oedb_power_curves.csv").read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def category_html():
    return (SNAPSHOT_DIR / "commons_category.html").read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, status_code, text="", content=b""):
        self.status_code = status_code
        self.text = text
        self.content = content
        self.encoding = None

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


@pytest.fixture
def fake_web(scraper, monkeypatch):
    # Replace requests.get with a lookup table of URL prefixes, and record
    # every request made
    requests_made = []

    def install(routes):
        def fake_get(url, headers=None, timeout=None):
            requests_made.append({"url": url, "headers": headers, "timeout": timeout})

            for prefix, response in routes.items():
                if url.startswith(prefix):
                    if isinstance(response, Exception):
                        raise response
                    return response

            raise AssertionError(f"Unexpected request to {url}")

        monkeypatch.setattr(scraper["requests"], "get", fake_get)

        return requests_made

    return install
