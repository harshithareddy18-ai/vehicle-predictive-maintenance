
import os
import joblib
import pandas as pd
import matplotlib.pyplot as plt

DOMAINS = ["aircraft", "truck", "ev"]
MODELS = ["random_forest", "xgboost"]

MODEL_DIR = "ml_models/saved_models"
DATA_DIR = "ml_models/data"
OUTPUT_DIR = "ml_models/reports/feature_importance"

os.makedirs(OUTPUT_DIR, exist_ok=True)


def analyze_model(domain, model_name):
    model_path = f"{MODEL_DIR}/{domain}_{model_name}.joblib"
    data_path = f"{DATA_DIR}/{domain}_data.csv"

    model = joblib.load(model_path)
    df = pd.read_csv(data_path)

    excluded_columns = [
        "record_id",
        "vehicle_id",
        "component_id",
        "timestamp",
        "failure_within_next_24h"
    ]

    feature_columns = [
        col for col in df.columns
        if col not in excluded_columns
    ]

    importance = model.feature_importances_

    importance_df = pd.DataFrame({
        "feature": feature_columns,
        "importance": importance
    })

    importance_df = importance_df.sort_values(
        by="importance",
        ascending=False
    )

    print(f"\n{domain.upper()} - {model_name.upper()}")
    print("-" * 45)
    print(importance_df.to_string(index=False))

    csv_path = (
        f"{OUTPUT_DIR}/{domain}_{model_name}_importance.csv"
    )

    importance_df.to_csv(csv_path, index=False)

    plt.figure(figsize=(10, 6))

    plt.barh(
        importance_df["feature"],
        importance_df["importance"]
    )

    plt.xlabel("Feature Importance")
    plt.ylabel("Sensor Features")

    plt.title(
        f"{domain.upper()} - {model_name.replace('_', ' ').title()}"
    )

    plt.gca().invert_yaxis()
    plt.tight_layout()

    graph_path = (
        f"{OUTPUT_DIR}/{domain}_{model_name}_importance.png"
    )

    plt.savefig(graph_path, dpi=300)
    plt.close()

    print(f"Saved chart: {graph_path}")


def main():
    for domain in DOMAINS:
        for model_name in MODELS:
            analyze_model(domain, model_name)

    print("\nFeature importance analysis completed!")


if __name__ == "__main__":
    main()
