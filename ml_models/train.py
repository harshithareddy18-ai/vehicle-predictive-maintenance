
import os
import sys
import joblib
import pandas as pd

from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score,
    classification_report,
    confusion_matrix
)

from xgboost import XGBClassifier


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

# Absolute paths so the script works from any directory.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(PROJECT_ROOT, "ml_models", "data")
MODEL_DIR = os.path.join(PROJECT_ROOT, "ml_models", "saved_models")
REPORT_DIR = os.path.join(PROJECT_ROOT, "ml_models", "reports")

DOMAINS = ["aircraft", "truck", "ev"]


# --------------------------------------------------
# DATA PREPARATION AND VEHICLE-WISE SPLITTING
# --------------------------------------------------

def prepare_dataset(domain):

    file_path = f"{DATA_DIR}/{domain}_data.csv"
    df = pd.read_csv(file_path)

    target = "failure_within_next_24h"

    # Assign complete vehicles to separate datasets
    train_vehicles = [
        f"{domain.upper()}-{i:03d}"
        for i in [1, 2, 3, 4, 5, 6, 8, 11]
    ]

    validation_vehicles = [
        f"{domain.upper()}-{i:03d}"
        for i in [7, 9]
    ]

    test_vehicles = [
        f"{domain.upper()}-{i:03d}"
        for i in [10, 12]
    ]

    # Verify all vehicles are present
    assigned_vehicles = (
        train_vehicles +
        validation_vehicles +
        test_vehicles
    )

    actual_vehicles = sorted(df["vehicle_id"].unique())

    if set(assigned_vehicles) != set(actual_vehicles):
        raise ValueError(
            f"{domain}: Vehicle split does not match dataset."
        )

    # Separate records using vehicle IDs
    train_df = df[
        df["vehicle_id"].isin(train_vehicles)
    ]

    val_df = df[
        df["vehicle_id"].isin(validation_vehicles)
    ]

    test_df = df[
        df["vehicle_id"].isin(test_vehicles)
    ]

    # Remove identifiers and target from input features
    excluded_columns = [
        "record_id",
        "vehicle_id",
        "component_id",
        "timestamp",
        target
    ]

    feature_columns = [
        col for col in df.columns
        if col not in excluded_columns
    ]

    X_train = train_df[feature_columns]
    y_train = train_df[target]

    X_val = val_df[feature_columns]
    y_val = val_df[target]

    X_test = test_df[feature_columns]
    y_test = test_df[target]

    # Verify that all splits contain both classes
    for name, labels in [
        ("Training", y_train),
        ("Validation", y_val),
        ("Testing", y_test)
    ]:

        if labels.nunique() < 2:
            raise ValueError(
                f"{domain}: {name} split does not contain both classes."
            )

    # Display split information
    print("\nVehicle-wise split:")

    print("Training vehicles:", train_vehicles)
    print("Validation vehicles:", validation_vehicles)
    print("Testing vehicles:", test_vehicles)

    print("\nFailure distribution:")

    print("Training:", y_train.value_counts().to_dict())
    print("Validation:", y_val.value_counts().to_dict())
    print("Testing:", y_test.value_counts().to_dict())

    return (
        X_train, y_train,
        X_val, y_val,
        X_test, y_test,
        feature_columns
    )


# --------------------------------------------------
# MODEL EVALUATION
# --------------------------------------------------

def evaluate_model(model, X, y, model_name):

    predictions = model.predict(X)

    probabilities = model.predict_proba(X)[:, 1]

    results = {
        "model": model_name,

        "accuracy": round(
            accuracy_score(y, predictions), 4
        ),

        "precision": round(
            precision_score(
                y, predictions, zero_division=0
            ), 4
        ),

        "recall": round(
            recall_score(
                y, predictions, zero_division=0
            ), 4
        ),

        "f1_score": round(
            f1_score(
                y, predictions, zero_division=0
            ), 4
        ),

        "roc_auc": round(
            roc_auc_score(y, probabilities), 4
        ),

        "pr_auc": round(
            average_precision_score(y, probabilities), 4
        )
    }

    print(f"\n{model_name} Results")
    print("-" * 50)

    for metric, value in results.items():
        print(f"{metric}: {value}")

    print("\nClassification Report:")

    print(
        classification_report(
            y,
            predictions,
            zero_division=0
        )
    )

    print("Confusion Matrix:")

    print(
        confusion_matrix(y, predictions)
    )

    return results


# --------------------------------------------------
# TRAIN MODELS FOR EACH VEHICLE DOMAIN
# --------------------------------------------------

def train_domain(domain):

    print("\n" + "=" * 60)
    print(f"TRAINING MODELS FOR: {domain.upper()}")
    print("=" * 60)

    (
        X_train, y_train,
        X_val, y_val,
        X_test, y_test,
        feature_columns
    ) = prepare_dataset(domain)

    print(f"\nTraining records: {len(X_train)}")
    print(f"Validation records: {len(X_val)}")
    print(f"Testing records: {len(X_test)}")

    print(f"Number of features: {len(feature_columns)}")

    # Calculate class imbalance ratio for XGBoost
    scale_pos_weight = (
        (y_train == 0).sum() /
        max((y_train == 1).sum(), 1)
    )

    # Define machine learning models
    models = {

        "random_forest": RandomForestClassifier(
            n_estimators=200,
            max_depth=12,
            class_weight="balanced",
            random_state=42,
            n_jobs=-1
        ),

        "xgboost": XGBClassifier(
            n_estimators=200,
            max_depth=5,
            learning_rate=0.05,
            subsample=0.8,
            colsample_bytree=0.8,
            scale_pos_weight=scale_pos_weight,
            eval_metric="logloss",
            random_state=42,
            n_jobs=4
        )
    }

    results = []

    # Train and evaluate each model
    for model_name, model in models.items():

        print(f"\nTraining {model_name}...")

        model.fit(X_train, y_train)

        # Validation evaluation
        print("\nValidation performance:")

        evaluate_model(
            model,
            X_val,
            y_val,
            f"{domain}_{model_name}_validation"
        )

        # Final test evaluation
        print("\nTest performance:")

        metrics = evaluate_model(
            model,
            X_test,
            y_test,
            f"{domain}_{model_name}_test"
        )

        # Save trained model
        model_path = (
            f"{MODEL_DIR}/{domain}_{model_name}.joblib"
        )

        joblib.dump(model, model_path)

        results.append(metrics)

        print(f"\nSaved model: {model_path}")

    return results


# --------------------------------------------------
# MAIN EXECUTION
# --------------------------------------------------

def existing_model_files():
    paths = [
        os.path.join(MODEL_DIR, f"{domain}_{name}.joblib")
        for domain in DOMAINS
        for name in ("random_forest", "xgboost")
    ]
    return [path for path in paths if os.path.exists(path)]


def main():

    # SAFETY: retraining overwrites the existing trained artifacts.
    existing = existing_model_files()
    if existing and "--overwrite-existing-models" not in sys.argv:
        print(
            "Refusing to retrain: these trained models already exist and "
            "would be overwritten:"
        )
        for path in existing:
            print("  ", os.path.relpath(path, PROJECT_ROOT))
        print(
            "\nBack them up first, then rerun with "
            "--overwrite-existing-models if you really intend to replace them."
        )
        sys.exit(1)

    os.makedirs(MODEL_DIR, exist_ok=True)
    os.makedirs(REPORT_DIR, exist_ok=True)

    all_results = []

    # Train models for Aircraft, Truck and EV
    for domain in DOMAINS:

        results = train_domain(domain)

        for result in results:

            result["domain"] = domain

            all_results.append(result)

    # Create model comparison report
    results_df = pd.DataFrame(all_results)

    results_df = results_df[
        [
            "domain",
            "model",
            "accuracy",
            "precision",
            "recall",
            "f1_score",
            "roc_auc",
            "pr_auc"
        ]
    ]

    report_path = (
        f"{REPORT_DIR}/model_comparison.csv"
    )

    results_df.to_csv(
        report_path,
        index=False
    )

    # Display final comparison
    print("\n" + "=" * 60)
    print("FINAL MODEL COMPARISON")
    print("=" * 60)

    print(
        results_df.to_string(index=False)
    )

    print(f"\nComparison report saved: {report_path}")

    print("\nAll models trained successfully!")


# --------------------------------------------------
# PROGRAM ENTRY POINT
# --------------------------------------------------

if __name__ == "__main__":

    main()

