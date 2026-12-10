
import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "datasets"
OUTPUT_DIR = BASE_DIR / "preprocessing" / "reports" / "graphs"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

sns.set_theme(style="whitegrid")

datasets = {
    "Aircraft": DATA_DIR / "aircraft" / "aircraft_telemetry_synthetic.csv",
    "Truck": DATA_DIR / "truck" / "truck_telemetry_synthetic.csv",
    "EV": DATA_DIR / "ev" / "ev_telemetry_synthetic.csv"
}

for name, path in datasets.items():

    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"])

    print(f"Generating graphs for {name}...")

    # 1. Failure distribution
    plt.figure(figsize=(7, 5))
    sns.countplot(data=df, x="failure_within_next_24h")
    plt.title(f"{name} - Failure Distribution")
    plt.xlabel("Failure within next 24 hours")
    plt.ylabel("Number of Records")
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / f"{name.lower()}_failure.png")
    plt.close()

    # 2. Anomaly distribution
    plt.figure(figsize=(7, 5))
    sns.countplot(data=df, x="anomaly_label")
    plt.title(f"{name} - Anomaly Distribution")
    plt.xlabel("Anomaly Label")
    plt.ylabel("Number of Records")
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / f"{name.lower()}_anomaly.png")
    plt.close()

    # 3. Correlation heatmap
    numeric_df = df.select_dtypes(include="number")

    # Exclude target labels from sensor correlations
    sensor_df = numeric_df.drop(
        columns=[
            "failure_within_next_24h",
            "anomaly_label"
        ],
        errors="ignore"
    )

    plt.figure(figsize=(12, 9))
    sns.heatmap(
        sensor_df.corr(),
        annot=True,
        cmap="coolwarm",
        fmt=".2f"
    )
    plt.title(f"{name} - Sensor Correlation Heatmap")
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / f"{name.lower()}_correlation.png")
    plt.close()

    # 4. Temperature trend
    df = df.sort_values("timestamp")

    plt.figure(figsize=(12, 5))
    plt.plot(
        df["timestamp"],
        df["component_temperature_c"],
        linewidth=1
    )
    plt.title(f"{name} - Component Temperature Trend")
    plt.xlabel("Timestamp")
    plt.ylabel("Temperature (°C)")
    plt.xticks(rotation=30)
    plt.tight_layout()
    plt.savefig(OUTPUT_DIR / f"{name.lower()}_temperature.png")
    plt.close()

print("\nAll visualizations generated successfully!")
print("Graphs saved in:", OUTPUT_DIR)
