
import pandas as pd
import requests
from bs4 import BeautifulSoup
from urllib import robotparser
from urllib.parse import urlparse
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from functools import lru_cache
import math
import time
import json
import re


# Contact details (an email or project URL) for Wikimedia's User-Agent
# policy. Without them, Wikimedia refuses image file downloads (HTTP 429),
# so image details and links are collected but the files are not
# downloaded. Pages and data files are fetched either way
CONTACT = ""

# A descriptive client name, as Wikipedia's access policy asks for
USER_AGENT = (
    "aruba-digital-twin-student-project/1.0 (university coursework"
    + (f"; {CONTACT}" if CONTACT else "")
    + ")"
)
DOWNLOAD_IMAGES = bool(CONTACT)

REQUEST_TIMEOUT_S = 30

# Pause between requests to the same site, to keep the load light
REQUEST_DELAY_S = 1

# Wikimedia serves thumbnails in standard widths only
THUMBNAIL_WIDTH_PX = 500

# Farm facts: the Wikipedia article's infobox
FARM_URL = "https://en.wikipedia.org/wiki/Vader_Piet_Wind_Farm"

# Turbine data and power curve: the Open Energy Database (OEDB) wind
# turbine library, as distributed with the windpowerlib package
TURBINE_DATA_URL = (
    "https://raw.githubusercontent.com/wind-python/windpowerlib/"
    "master/windpowerlib/oedb/turbine_data.csv"
)
POWER_CURVE_URL = (
    "https://raw.githubusercontent.com/wind-python/windpowerlib/"
    "master/windpowerlib/oedb/power_curves.csv"
)

TURBINE_TYPE = "V90/3000"

# Values used by build_wind_power.py: the scraped data must confirm them
EXPECTED_FARM = {
    "number_of_turbines": 10,
    "turbine_rated_mw": 3.0,
    "capacity_mw": 30.0,
    "hub_height_m": 80.0
}


@lru_cache(maxsize=None)
def read_robots(site):
    robots_url = f"{site}/robots.txt"

    response = requests.get(
        robots_url,
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT_S
    )

    rules = robotparser.RobotFileParser()

    # No robots.txt means no restrictions
    if response.status_code == 404:
        rules.parse([])
        return rules

    response.raise_for_status()
    rules.parse(response.text.splitlines())

    return rules

def is_allowed_by_robots(url):
    parts = urlparse(url)
    rules = read_robots(f"{parts.scheme}://{parts.netloc}")

    return rules.can_fetch(USER_AGENT, url)

def download(url):
    if not is_allowed_by_robots(url):
        raise PermissionError(f"robots.txt does not allow fetching {url}")

    response = requests.get(
        url,
        headers={"User-Agent": USER_AGENT},
        timeout=REQUEST_TIMEOUT_S
    )
    response.raise_for_status()

    return response

def fetch(url):
    response = download(url)
    response.encoding = "utf-8"

    return response.text

def save_snapshot(text, output_path):
    # Keep the exact page or file that was parsed, so the result can be
    # checked later even if the source changes
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(text, encoding="utf-8", newline="")

def read_infobox(html):
    page = BeautifulSoup(html, "html.parser")
    infobox = page.find("table", class_="infobox")

    if infobox is None:
        raise ValueError("No infobox found on the wind farm page.")

    fields = {}

    for row in infobox.find_all("tr"):
        label = row.find("th")
        value = row.find("td")

        if label is not None and value is not None:
            # Labels can contain non-breaking spaces
            key = " ".join(label.get_text(" ", strip=True).split())
            fields[key] = value.get_text(" ", strip=True)

    coordinates = infobox.find(class_="geo")

    if coordinates is None:
        raise ValueError("No coordinates found in the infobox.")

    fields["geo"] = coordinates.get_text(strip=True)

    return fields

def first_number(text, field):
    match = re.search(r"\d+(?:\.\d+)?", text)

    if match is None:
        raise ValueError(f"No number found in the '{field}' field: {text!r}")

    return float(match.group())

def parse_farm_facts(fields):
    required = [
        "Location",
        "Commission date",
        "Hub height",
        "Rotor diameter",
        "Rated wind speed",
        "Units operational",
        "Make and model",
        "Nameplate capacity"
    ]

    missing = [field for field in required if field not in fields]

    if missing:
        raise ValueError(f"Infobox fields missing: {missing}")

    # "10 × 3 MW": number of units and the rating of each
    units = re.search(
        r"(\d+)\s*[×x]\s*(\d+(?:\.\d+)?)\s*MW",
        fields["Units operational"]
    )

    if units is None:
        raise ValueError(
            f"Cannot read the units field: {fields['Units operational']!r}"
        )

    latitude, longitude = (
        float(value) for value in fields["geo"].split(";")
    )

    return {
        "name": "Vader Piet Wind Farm",
        "location": fields["Location"],
        "latitude": latitude,
        "longitude": longitude,
        "commissioned": fields["Commission date"],
        "number_of_turbines": int(units.group(1)),
        "turbine_rated_mw": float(units.group(2)),
        "capacity_mw": first_number(fields["Nameplate capacity"], "Nameplate capacity"),
        "turbine_model": fields["Make and model"],
        "hub_height_m": first_number(fields["Hub height"], "Hub height"),
        "rotor_diameter_m": first_number(fields["Rotor diameter"], "Rotor diameter"),
        "rated_wind_speed_ms": first_number(fields["Rated wind speed"], "Rated wind speed")
    }

def validate_farm_facts(facts):
    for key, expected in EXPECTED_FARM.items():
        if facts[key] != expected:
            raise ValueError(
                f"Scraped {key} is {facts[key]}, but the model assumes {expected}."
            )

    if facts["number_of_turbines"] * facts["turbine_rated_mw"] != facts["capacity_mw"]:
        raise ValueError("Turbine count × rating does not match the farm capacity.")

    if "V90" not in facts["turbine_model"]:
        raise ValueError(f"Unexpected turbine model: {facts['turbine_model']}")

def parse_turbine_data(csv_text):
    turbines = pd.read_csv(StringIO(csv_text))
    turbine = turbines[turbines["turbine_type"] == TURBINE_TYPE]

    if len(turbine) != 1:
        raise ValueError(f"Expected one {TURBINE_TYPE} row, found {len(turbine)}.")

    turbine = turbine.iloc[0]

    return {
        "turbine_type": TURBINE_TYPE,
        "manufacturer": turbine["manufacturer"],
        "name": turbine["name"],
        "nominal_power_kw": float(turbine["nominal_power"]) / 1000,
        "rotor_diameter_m": float(turbine["rotor_diameter"]),
        "rotor_area_m2": float(turbine["rotor_area"]),
        "has_power_curve": bool(turbine["has_power_curve"]),
        "original_sources": str(turbine["source"]).split()
    }

def parse_power_curve(csv_text):
    curves = pd.read_csv(StringIO(csv_text), index_col="turbine_type")

    if TURBINE_TYPE not in curves.index:
        raise ValueError(f"No power curve for {TURBINE_TYPE}.")

    # One row per turbine; columns are wind speeds, values are watts.
    # Empty cells are speeds the source does not list
    row = curves.loc[TURBINE_TYPE].dropna()

    curve = pd.DataFrame({
        "wind_speed_ms": row.index.astype(float),
        "power_kw": row.to_numpy(dtype=float) / 1000
    })

    # Every point below the last zero is also zero: keep from that point on,
    # so the first row marks the cut-in
    last_zero = curve.index[curve["power_kw"] == 0].max()

    return curve.loc[last_zero:].reset_index(drop=True)

def validate_power_curve(curve, turbine):
    if len(curve) < 10:
        raise ValueError("Power curve has too few points.")

    if not curve["wind_speed_ms"].is_monotonic_increasing:
        raise ValueError("Power curve wind speeds are not increasing.")

    if not curve["power_kw"].is_monotonic_increasing:
        raise ValueError("Power curve output decreases with wind speed.")

    if curve["power_kw"].max() != turbine["nominal_power_kw"]:
        raise ValueError("Power curve maximum does not match the nominal power.")

    if curve["power_kw"].iloc[0] != 0:
        raise ValueError("Power curve does not start at zero output.")

def find_commons_category(farm_html):
    page = BeautifulSoup(farm_html, "html.parser")

    for link in page.find_all("a", href=True):
        if link["href"].startswith("https://commons.wikimedia.org/wiki/Category:"):
            return link["href"]

    raise ValueError("No Wikimedia Commons category linked from the farm page.")

def list_category_files(category_html):
    page = BeautifulSoup(category_html, "html.parser")
    media = page.find(id="mw-category-media")

    if media is None:
        raise ValueError("The Commons category has no media section.")

    file_urls = []

    for link in media.find_all("a", href=True):
        url = "https://commons.wikimedia.org" + link["href"]

        if link["href"].startswith("/wiki/File:") and url not in file_urls:
            file_urls.append(url)

    if not file_urls:
        raise ValueError("The Commons category lists no images.")

    return file_urls

def information_field(page, field_id):
    # Commons "Information" table: the label cell has a known id and the
    # value is in the next cell
    label = page.find("td", id=field_id)

    if label is None:
        return ""

    value = label.find_next_sibling("td")

    return " ".join(value.get_text(" ", strip=True).split()) if value else ""

def first_text(page, css_class):
    element = page.find(class_=css_class)

    return element.get_text(strip=True) if element else ""

def parse_image_page(html, page_url):
    page = BeautifulSoup(html, "html.parser")

    original = page.select_one("div.fullMedia a[href]")

    if original is None:
        raise ValueError(f"No image file link on {page_url}")

    image_url = original["href"].split("?")[0]

    # Machine-readable licence details that Commons adds to every file
    licence = first_text(page, "licensetpl_short")

    if not licence:
        raise ValueError(f"No licence found on {page_url}")

    date = page.select_one("td#fileinfotpl_date ~ td time[datetime]")

    # Camera location, when the photographer recorded one
    latitude = longitude = None
    location = page.find(class_="geo")

    if location is not None:
        latitude, longitude = (
            float(value) for value in location.get_text().split(";")
        )

    description = information_field(page, "fileinfotpl_desc")
    description = re.sub(r"^English:\s*", "", description)

    return {
        "title": page_url.rsplit("File:", 1)[1].replace("_", " "),
        "description": description,
        "date_taken": date["datetime"] if date else information_field(page, "fileinfotpl_date"),
        "author": information_field(page, "fileinfotpl_aut"),
        "licence": licence,
        "licence_url": first_text(page, "licensetpl_link"),
        "attribution_required": first_text(page, "licensetpl_attr_req") == "true",
        "camera_latitude": latitude,
        "camera_longitude": longitude,
        "file_page_url": page_url,
        "image_url": image_url
    }

def thumbnail_url(image_url):
    # .../commons/1/17/Name.jpg -> .../commons/thumb/1/17/Name.jpg/500px-Name.jpg
    base, path = image_url.split("/wikipedia/commons/", 1)
    file_name = path.rsplit("/", 1)[1]

    return (
        f"{base}/wikipedia/commons/thumb/{path}/"
        f"{THUMBNAIL_WIDTH_PX}px-{file_name}"
    )

def distance_km(latitude_1, longitude_1, latitude_2, longitude_2):
    # Great-circle (haversine) distance
    earth_radius_km = 6371.0

    phi_1, phi_2 = math.radians(latitude_1), math.radians(latitude_2)
    delta_phi = phi_2 - phi_1
    delta_lambda = math.radians(longitude_2 - longitude_1)

    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_1) * math.cos(phi_2) * math.sin(delta_lambda / 2) ** 2
    )

    return 2 * earth_radius_km * math.asin(math.sqrt(a))

def link_images_to_dataset(images, farm, stations):
    # Connect each photo to the rest of the dataset: how far it was taken
    # from the farm and which weather station is closest to that spot
    for image in images:
        image["distance_to_farm_km"] = None
        image["nearest_station_code"] = None
        image["nearest_station_km"] = None

        if image["camera_latitude"] is None:
            continue

        image["distance_to_farm_km"] = round(distance_km(
            image["camera_latitude"], image["camera_longitude"],
            farm["latitude"], farm["longitude"]
        ), 2)

        distances = {
            station["code"]: distance_km(
                image["camera_latitude"], image["camera_longitude"],
                station["latitude"], station["longitude"]
            )
            for station in stations
        }

        nearest = min(distances, key=distances.get)
        image["nearest_station_code"] = nearest
        image["nearest_station_km"] = round(distances[nearest], 2)

    return images

def download_thumbnails(images, output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)

    for image in images:
        file_name = re.sub(r"[^A-Za-z0-9._-]+", "_", image["title"])
        content = download(thumbnail_url(image["image_url"])).content

        (output_dir / file_name).write_bytes(content)
        image["local_file"] = f"images/{file_name}"

        time.sleep(REQUEST_DELAY_S)

    return images

def export_power_curve(curve, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    curve.to_csv(output_path, index=False)

def export_images(images, output_path):
    columns = [
        "title", "description", "date_taken", "author", "licence",
        "licence_url", "attribution_required", "camera_latitude",
        "camera_longitude", "distance_to_farm_km", "nearest_station_code",
        "nearest_station_km", "local_file", "file_page_url", "image_url"
    ]

    table = pd.DataFrame(images).reindex(columns=columns)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output_path, index=False)

def export_sources(farm, turbine, curve, images, category_url, retrieved_at, output_path):
    sources = {
        "retrieved_at_utc": retrieved_at,
        "user_agent": USER_AGENT,
        "farm": {**farm, "source_url": FARM_URL},
        "turbine": {**turbine, "source_url": TURBINE_DATA_URL},
        "power_curve": {
            "source_url": POWER_CURVE_URL,
            "points": len(curve),
            # Output is zero up to this speed and starts rising after it
            "zero_output_up_to_ms": float(curve["wind_speed_ms"].iloc[0]),
            "rated_power_from_ms": float(
                curve.loc[curve["power_kw"].idxmax(), "wind_speed_ms"]
            ),
            "last_listed_speed_ms": float(curve["wind_speed_ms"].iloc[-1])
        },
        "images": {
            "source_url": category_url,
            "count": len(images),
            "with_camera_location": sum(
                image["camera_latitude"] is not None for image in images
            ),
            "files_downloaded": DOWNLOAD_IMAGES
        }
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(sources, file, indent=4, ensure_ascii=False)


project_root = Path(__file__).resolve().parent.parent

wind_dir = project_root / "data/raw/wind"
snapshot_dir = wind_dir / "snapshots"
stations_path = project_root / "data/raw/aruba_stations.json"

retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# Download, keeping a copy of everything that is parsed
farm_html = fetch(FARM_URL)
turbine_csv = fetch(TURBINE_DATA_URL)
curve_csv = fetch(POWER_CURVE_URL)

save_snapshot(farm_html, snapshot_dir / "vader_piet_wikipedia.html")
save_snapshot(turbine_csv, snapshot_dir / "oedb_turbine_data.csv")
save_snapshot(curve_csv, snapshot_dir / "oedb_power_curves.csv")

# Farm facts from the infobox, checked against the model's assumptions
farm_facts = parse_farm_facts(read_infobox(farm_html))
validate_farm_facts(farm_facts)

# Turbine data and power curve
turbine_data = parse_turbine_data(turbine_csv)
power_curve = parse_power_curve(curve_csv)
validate_power_curve(power_curve, turbine_data)

# Photos of the farm: the Commons category linked from the farm page.
# Each file page gives the licence, author, date and camera location
category_url = find_commons_category(farm_html)
category_html = fetch(category_url)
save_snapshot(category_html, snapshot_dir / "commons_category.html")

images = []

for file_page_url in list_category_files(category_html):
    time.sleep(REQUEST_DELAY_S)
    images.append(parse_image_page(fetch(file_page_url), file_page_url))

with open(stations_path, encoding="utf-8") as file:
    stations = json.load(file)

images = link_images_to_dataset(images, farm_facts, stations)

if DOWNLOAD_IMAGES:
    images = download_thumbnails(images, wind_dir / "images")

# Export: build_wind_power.py reads the power curve file
export_power_curve(power_curve, wind_dir / "v90_3000_power_curve.csv")
export_images(images, wind_dir / "farm_images.csv")
export_sources(
    farm_facts,
    turbine_data,
    power_curve,
    images,
    category_url,
    retrieved_at,
    wind_dir / "wind_sources.json"
)

print("Wind sources scraped successfully. Power curve, image data and source data exported.")
