import pytest
import requests

from conftest import FakeResponse


# Simulated responses: no internet needed

def test_requests_identify_the_client_and_use_a_timeout(scraper, fake_web):
    made = fake_web({
        "https://site.test/robots.txt": FakeResponse(200, ""),
        "https://site.test/": FakeResponse(200, "page")
    })

    scraper["fetch"]("https://site.test/page")

    for request in made:
        assert "aruba-digital-twin" in request["headers"]["User-Agent"]
        assert request["timeout"]


def test_robots_disallow_blocks_the_request(scraper, fake_web):
    made = fake_web({
        "https://site.test/robots.txt": FakeResponse(200, "User-agent: *\nDisallow: /private/\n"),
        "https://site.test/": FakeResponse(200, "page")
    })

    with pytest.raises(PermissionError):
        scraper["fetch"]("https://site.test/private/page")

    # The page itself was never requested
    assert [r["url"] for r in made] == ["https://site.test/robots.txt"]

    assert scraper["fetch"]("https://site.test/public/page") == "page"


def test_missing_robots_file_means_allowed(scraper, fake_web):
    fake_web({
        "https://site.test/robots.txt": FakeResponse(404),
        "https://site.test/": FakeResponse(200, "ok")
    })

    assert scraper["fetch"]("https://site.test/anything") == "ok"


def test_robots_file_read_once_per_site(scraper, fake_web):
    made = fake_web({
        "https://site.test/robots.txt": FakeResponse(200, ""),
        "https://site.test/": FakeResponse(200, "x")
    })

    for number in range(5):
        scraper["fetch"](f"https://site.test/page{number}")

    assert sum(r["url"].endswith("robots.txt") for r in made) == 1


def test_unreadable_robots_file_stops_the_script(scraper, fake_web):
    fake_web({"https://site.test/robots.txt": FakeResponse(500)})

    with pytest.raises(requests.HTTPError):
        scraper["fetch"]("https://site.test/page")


@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_http_errors_stop_the_script(scraper, fake_web, status):
    fake_web({
        "https://site.test/robots.txt": FakeResponse(200, ""),
        "https://site.test/": FakeResponse(status)
    })

    with pytest.raises(requests.HTTPError):
        scraper["fetch"]("https://site.test/page")


def test_no_network_stops_the_script(scraper, fake_web):
    fake_web({"https://site.test/": requests.ConnectionError("network unreachable")})

    with pytest.raises(requests.ConnectionError):
        scraper["fetch"]("https://site.test/page")


def test_images_not_downloaded_without_contact(scraper):
    # Wikimedia refuses image files to clients without contact details
    if not scraper["CONTACT"]:
        assert scraper["DOWNLOAD_IMAGES"] is False


# Real requests: run with  python -m pytest -m network

@pytest.mark.network
def test_live_farm_page_still_parses(scraper):
    html = scraper["fetch"](scraper["FARM_URL"])
    facts = scraper["parse_farm_facts"](scraper["read_infobox"](html))

    scraper["validate_farm_facts"](facts)


@pytest.mark.network
def test_live_power_curve_still_parses(scraper):
    turbine = scraper["parse_turbine_data"](scraper["fetch"](scraper["TURBINE_DATA_URL"]))
    curve = scraper["parse_power_curve"](scraper["fetch"](scraper["POWER_CURVE_URL"]))

    scraper["validate_power_curve"](curve, turbine)


@pytest.mark.network
def test_live_missing_page_gives_http_error(scraper):
    with pytest.raises(requests.HTTPError):
        scraper["fetch"]("https://en.wikipedia.org/wiki/This_page_does_not_exist_xq7")


@pytest.mark.network
def test_live_unreachable_host_gives_connection_error(scraper):
    with pytest.raises(requests.ConnectionError):
        scraper["fetch"]("http://127.0.0.1:9/page")


@pytest.mark.network
def test_live_commons_api_refused_by_robots(scraper):
    with pytest.raises(PermissionError):
        scraper["fetch"]("https://commons.wikimedia.org/w/api.php?action=query")
