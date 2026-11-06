import pandas as pd
from pathlib import Path

def load_data(file_path):
    df = pd.load_json(file_path)
    return df

readings = load_data("data/raw/aruba_readings_20260924.json")
stations = load_data("data/raw/aruba_stations.json")

print(stations.shape)