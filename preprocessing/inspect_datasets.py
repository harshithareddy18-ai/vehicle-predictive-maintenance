
import pandas as pd
from pathlib import Path

# Project paths
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "datasets"
REPORT_DIR = BASE_DIR / "preprocessing" / "reports"

REPORT_DIR.mkdir(parents=True, exist_ok=True)

# Dataset files
dataset_files = {
    "Aircraft": DATA_DIR / "aircraft" / "aircraft_telemetry_synthetic.csv",
    "Truck": DATA_DIR / "truck" / "truck_telemetry_synthetic.csv",
    "EV": DATA_DIR / "ev" / "ev_telemetry_synthetic.csv"
}

# Master data
vehicles = pd.read_csv(DATA_DIR / "master_data" / "vehicles.csv")
components = pd.read_csv(DATA_DIR / "master_data" / "components.csv")

all_summaries = []

def inspect_dataset(name, file_path):

    print("\n" + "=" * 65)
    print(f"        {name.upper()} DATASET INSPECTION")
    print("=" * 65)

    # Load dataset
    df = pd.read_csv(file_path)

    print("\n1. BASIC INFORMATION")
    print("-" * 40)
    print("Total records:", len(df))
    print("Total columns:", len(df.columns))
    print("Vehicles:", df["vehicle_id"].nunique())

    print("\n2. COLUMN NAMES")
    print("-" * 40)
    print(df.columns.tolist())

    print("\n3. DATA TYPES")
    print("-" * 40)
    print(df.dtypes)

    print("\n4. MISSING VALUES")
    print("-" * 40)
    missing = df.isnull().sum()
    print(missing)

    print("\n5. DUPLICATE RECORDS")
    print("-" * 40)
    duplicates = df.duplicated().sum()
    print("Duplicate rows:", duplicates)

    print("\n6. FAILURE DISTRIBUTION")
    print("-" * 40)
    print(df["failure_within_next_24h"].value_counts())
    print("\nFailure percentage:")
    print(
        df["failure_within_next_24h"]
        .value_counts(normalize=True)
        .mul(100)
        .round(2)
    )

    print("\n7. ANOMALY DISTRIBUTION")
    print("-" * 40)
    print(df["anomaly_label"].value_counts())

    print("\n8. FOREIGN KEY VALIDATION")
    print("-" * 40)

    invalid_vehicles = set(df["vehicle_id"]) - set(
        vehicles["vehicle_id"]
    )

    invalid_components = set(df["component_id"]) - set(
        components["component_id"]
    )

    print("Invalid vehicle IDs:", len(invalid_vehicles))
    print("Invalid component IDs:", len(invalid_components))

    # Timestamp validation
    timestamps = pd.to_datetime(df["timestamp"], errors="coerce")
    invalid_timestamps = timestamps.isna().sum()

    print("\n9. TIMESTAMP VALIDATION")
    print("-" * 40)
    print("Invalid timestamps:", invalid_timestamps)

    # Numerical summary
    print("\n10. NUMERICAL STATISTICS")
    print("-" * 40)
    print(df.describe().round(2).to_string())

    # Save individual data quality report
    report = pd.DataFrame({
        "column": df.columns,
        "data_type": [str(dtype) for dtype in df.dtypes],
        "missing_values": df.isnull().sum().values,
        "unique_values": df.nunique().values
    })

    report.to_csv(
        REPORT_DIR / f"{name.lower()}_quality_report.csv",
        index=False
    )

    all_summaries.append({
        "Dataset": name,
        "Records": len(df),
        "Columns": len(df.columns),
        "Vehicles": df["vehicle_id"].nunique(),
        "Missing Values": int(df.isnull().sum().sum()),
        "Duplicate Rows": int(duplicates),
        "Failure Records": int(df["failure_within_next_24h"].sum()),
        "Anomaly Records": int(df["anomaly_label"].sum()),
        "Invalid Vehicle IDs": len(invalid_vehicles),
        "Invalid Component IDs": len(invalid_components),
        "Invalid Timestamps": int(invalid_timestamps)
    })


# Inspect all three datasets
for name, path in dataset_files.items():

    if path.exists():
        inspect_dataset(name, path)
    else:
        print(f"Dataset not found: {path}")


# Final summary
print("\n" + "=" * 65)
print("             FINAL DATASET SUMMARY")
print("=" * 65)

summary_df = pd.DataFrame(all_summaries)

print(summary_df.to_string(index=False))

summary_df.to_csv(
    REPORT_DIR / "overall_dataset_report.csv",
    index=False
)

print("\nInspection completed successfully!")
print("Reports saved inside preprocessing/reports/")
