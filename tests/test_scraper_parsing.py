import json

import pandas as pd
import pytest

from conftest import WIND_DIR, SNAPSHOT_DIR


# Reading the saved pages gives the expected values

def test_farm_facts_from_wikipedia_page(scraper, farm_html):
    facts = scraper["parse_farm_facts"](scraper["read_infobox"](farm_html))

    assert facts["number_of_turbines"] == 10
    assert facts["turbine_rated_mw"] == 3.0
    assert facts["capacity_mw"] == 30.0
    assert facts["hub_height_m"] == 80.0
    assert facts["rotor_diameter_m"] == 90.0
    assert "V90" in facts["turbine_model"]
    assert facts["latitude"] == pytest.approx(12.474, abs=0.01)
    assert facts["longitude"] == pytest.approx(-69.891, abs=0.01)

    scraper["validate_farm_facts"](facts)


def test_turbine_data_and_power_curve(scraper, turbine_csv, curve_csv):
    turbine = scraper["parse_turbine_data"](turbine_csv)
    curve = scraper["parse_power_curve"](curve_csv)

    assert turbine["nominal_power_kw"] == 3000
    assert turbine["rotor_diameter_m"] == 90

    # Starts at the last zero-output speed, ends at cut-out
    assert curve["wind_speed_ms"].iloc[0] == 3.0
    assert curve["power_kw"].iloc[0] == 0
    assert curve["wind_speed_ms"].iloc[-1] == 25.0
    assert curve.set_index("wind_speed_ms").loc[10.0, "power_kw"] == 1710
    assert curve["power_kw"].max() == 3000

    scraper["validate_power_curve"](curve, turbine)


def test_commons_category_lists_image_pages(scraper, farm_html, category_html):
    category = scraper["find_commons_category"](farm_html)
    files = scraper["list_category_files"](category_html)

    assert category.endswith("Category:Vader_Piet_Wind_Farm")
    assert len(files) == 13
    assert len(set(files)) == len(files)
    assert all(f.startswith("https://commons.wikimedia.org/wiki/File:") for f in files)


def test_image_page_fields(scraper):
    html = """
    <html>
      <div class="fullMedia"><a href="https://upload.wikimedia.org/wikipedia/commons/a/ab/Farm.jpg?x=1">f</a></div>
      <table>
        <tr><td id="fileinfotpl_desc">Description</td><td>English: Turbines at the farm</td></tr>
        <tr><td id="fileinfotpl_date">Date</td><td><time datetime="2020-05-01 10:00">1 May 2020</time></td></tr>
        <tr><td id="fileinfotpl_aut">Author</td><td>A. Photographer</td></tr>
      </table>
      <span class="geo">12.47; -69.89</span>
      <span class="licensetpl_short">CC BY-SA 4.0</span>
      <span class="licensetpl_link">https://creativecommons.org/licenses/by-sa/4.0</span>
      <span class="licensetpl_attr_req">true</span>
    </html>
    """
    image = scraper["parse_image_page"](html, "https://commons.wikimedia.org/wiki/File:Farm_photo.jpg")

    assert image["title"] == "Farm photo.jpg"
    assert image["description"] == "Turbines at the farm"
    assert image["date_taken"] == "2020-05-01 10:00"
    assert image["author"] == "A. Photographer"
    assert image["licence"] == "CC BY-SA 4.0"
    assert image["attribution_required"] is True
    assert (image["camera_latitude"], image["camera_longitude"]) == (12.47, -69.89)
    # Tracking parameters are removed from the file link
    assert image["image_url"] == "https://upload.wikimedia.org/wikipedia/commons/a/ab/Farm.jpg"


def test_thumbnail_url(scraper):
    url = "https://upload.wikimedia.org/wikipedia/commons/1/17/Windpark_Vaderpiet.jpg"

    assert scraper["thumbnail_url"](url) == (
        "https://upload.wikimedia.org/wikipedia/commons/thumb/1/17/"
        "Windpark_Vaderpiet.jpg/500px-Windpark_Vaderpiet.jpg"
    )


def test_distance(scraper):
    # Farm to San Nicolaas station: about 4.5 km
    assert scraper["distance_km"](12.4743, -69.8915, 12.4364, -69.909) == pytest.approx(4.6, abs=0.3)
    assert scraper["distance_km"](12.5, -70.0, 12.5, -70.0) == 0


def test_images_linked_to_farm_and_nearest_station(scraper):
    farm = {"latitude": 12.4743, "longitude": -69.8915}
    stations = [
        {"code": "NEAR", "latitude": 12.4364, "longitude": -69.909},
        {"code": "FAR", "latitude": 12.6, "longitude": -70.05}
    ]
    images = [
        {"camera_latitude": 12.47, "camera_longitude": -69.89},
        {"camera_latitude": None, "camera_longitude": None}
    ]

    linked = scraper["link_images_to_dataset"](images, farm, stations)

    assert linked[0]["nearest_station_code"] == "NEAR"
    assert linked[0]["distance_to_farm_km"] < 1
    # A photo without a camera location is kept, just not linked
    assert linked[1]["nearest_station_code"] is None
    assert linked[1]["distance_to_farm_km"] is None


# Changes in page layout or content are caught

def test_page_without_infobox_rejected(scraper):
    with pytest.raises(ValueError, match="infobox"):
        scraper["read_infobox"]("<html><body><p>No table</p></body></html>")


def test_infobox_missing_field_rejected(scraper, farm_html):
    fields = scraper["read_infobox"](farm_html)
    del fields["Hub height"]

    with pytest.raises(ValueError, match="Hub height"):
        scraper["parse_farm_facts"](fields)


def test_unreadable_units_rejected(scraper, farm_html):
    fields = scraper["read_infobox"](farm_html)
    fields["Units operational"] = "ten turbines"

    with pytest.raises(ValueError):
        scraper["parse_farm_facts"](fields)


@pytest.mark.parametrize("changes", [
    {"hub_height_m": 95.0},
    {"number_of_turbines": 15, "capacity_mw": 45.0},
    {"turbine_rated_mw": 2.0, "capacity_mw": 20.0},
    {"turbine_model": "Enercon E-70"}
])
def test_farm_values_that_differ_from_the_model_rejected(scraper, farm_html, changes):
    facts = scraper["parse_farm_facts"](scraper["read_infobox"](farm_html))
    facts.update(changes)

    with pytest.raises(ValueError):
        scraper["validate_farm_facts"](facts)


def test_turbine_missing_from_tables_rejected(scraper, turbine_csv, curve_csv):
    def without_v90(text):
        return "\n".join(
            line for line in text.splitlines() if not line.startswith("V90/3000,")
        )

    with pytest.raises(ValueError):
        scraper["parse_turbine_data"](without_v90(turbine_csv))

    with pytest.raises(ValueError):
        scraper["parse_power_curve"](without_v90(curve_csv))


@pytest.mark.parametrize("breakage", ["dip", "doubled", "too_short", "not_from_zero"])
def test_broken_power_curves_rejected(scraper, turbine_csv, curve_csv, breakage):
    turbine = scraper["parse_turbine_data"](turbine_csv)
    curve = scraper["parse_power_curve"](curve_csv)

    if breakage == "dip":
        curve.loc[10, "power_kw"] = 100
    elif breakage == "doubled":
        curve["power_kw"] = curve["power_kw"] * 2
    elif breakage == "too_short":
        curve = curve.head(5)
    elif breakage == "not_from_zero":
        curve = curve.iloc[1:].reset_index(drop=True)

    with pytest.raises(ValueError):
        scraper["validate_power_curve"](curve, turbine)


def test_image_page_without_licence_rejected(scraper):
    html = (
        '<html><div class="fullMedia"><a href="https://upload.wikimedia.org/'
        'wikipedia/commons/1/17/X.jpg">x</a></div></html>'
    )

    with pytest.raises(ValueError, match="licence"):
        scraper["parse_image_page"](html, "https://commons.wikimedia.org/wiki/File:X.jpg")


def test_image_page_without_file_link_rejected(scraper):
    with pytest.raises(ValueError, match="image file link"):
        scraper["parse_image_page"]("<html></html>", "https://commons.wikimedia.org/wiki/File:X.jpg")


@pytest.mark.parametrize("html", [
    "<html><div id='mw-category-media'></div></html>",
    "<html><body></body></html>"
])
def test_empty_commons_category_rejected(scraper, html):
    with pytest.raises(ValueError):
        scraper["list_category_files"](html)


def test_missing_commons_link_rejected(scraper):
    with pytest.raises(ValueError):
        scraper["find_commons_category"]("<html><a href='/wiki/X'>x</a></html>")


# The files written by the last run agree with each other

def test_saved_outputs_consistent():
    sources = json.loads((WIND_DIR / "wind_sources.json").read_text(encoding="utf-8"))
    images = pd.read_csv(WIND_DIR / "farm_images.csv")
    curve = pd.read_csv(WIND_DIR / "v90_3000_power_curve.csv")

    assert sources["images"]["count"] == len(images)
    assert sources["images"]["with_camera_location"] == images["camera_latitude"].notna().sum()
    assert images["licence"].notna().all()
    assert images["author"].notna().all()
    assert images["file_page_url"].is_unique
    assert sources["power_curve"]["points"] == len(curve)
    assert sources["farm"]["capacity_mw"] == 30.0


def test_snapshots_saved_unchanged():
    # Saved copies must keep the source's line endings byte for byte
    assert b"\r\n" not in (SNAPSHOT_DIR / "oedb_power_curves.csv").read_bytes()
    assert b"\r\n" not in (SNAPSHOT_DIR / "oedb_turbine_data.csv").read_bytes()
