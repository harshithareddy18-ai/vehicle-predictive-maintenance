
import os
import joblib
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from sklearn.metrics import (
    confusion_matrix,
    ConfusionMatrixDisplay,
    roc_curve,
    auc,
    precision_recall_curve,
    average_precision_score
)


# --------------------------------------------------
# PROJECT CONFIGURATION
# --------------------------------------------------

DATA_DIR = "ml_models/data"
MODEL_DIR = "ml_models/saved_models"

REPORT_DIR = "ml_models/reports"
GRAPH_DIR = os.path.join(REPORT_DIR, "evaluation")

DOMAINS = ["aircraft", "truck", "ev"]

os.makedirs(GRAPH_DIR, exist_ok=True)


# --------------------------------------------------
# VEHICLE-WISE TEST DATA
# --------------------------------------------------

def load_test_data(domain):

    file_path = f"{DATA_DIR}/{domain}_data.csv"

    df = pd.read_csv(file_path)

    target = "failure_within_next_24h"

    # Use the exact same test vehicles as train.py
    test_vehicles = [
        f"{domain.upper()}-{i:03d}"
        for i in [10, 12]
    ]

    test_df = df[
        df["vehicle_id"].isin(test_vehicles)
    ].copy()

    if set(test_df["vehicle_id"].unique()) != set(test_vehicles):
        raise ValueError(
            f"{domain}: Expected test vehicles are missing."
        )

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

    X_test = test_df[feature_columns]
    y_test = test_df[target]

    print(f"\n{domain.upper()} test data loaded")
    print("Test records:", len(X_test))
    print("Test vehicles:", test_vehicles)
    print("Failure distribution:", y_test.value_counts().to_dict())

    return X_test, y_test, feature_columns


# --------------------------------------------------
# LOAD TRAINED MODELS
# --------------------------------------------------

def load_model(domain, model_name):

    model_path = (
        f"{MODEL_DIR}/{domain}_{model_name}.joblib"
    )

    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Model not found: {model_path}"
        )

    model = joblib.load(model_path)

    print(f"Loaded: {model_path}")

    return model


# --------------------------------------------------
# CONFUSION MATRIX
# --------------------------------------------------

def plot_confusion_matrix(
    model,
    X_test,
    y_test,
    domain,
    model_name
):

    predictions = model.predict(X_test)

    cm = confusion_matrix(
        y_test,
        predictions,
        labels=[0, 1]
    )

    fig, ax = plt.subplots(figsize=(7, 6))

    display = ConfusionMatrixDisplay(
        confusion_matrix=cm,
        display_labels=[
            "Normal",
            "Failure"
        ]
    )

    display.plot(
        ax=ax,
        cmap="Blues",
        values_format="d",
        colorbar=False
    )

    ax.set_title(
        f"{domain.upper()} - {model_name.upper()}\nConfusion Matrix",
        fontsize=13,
        fontweight="bold"
    )

    ax.set_xlabel("Predicted Label")
    ax.set_ylabel("Actual Label")

    plt.tight_layout()

    filename = (
        f"{domain}_{model_name}_confusion_matrix.png"
    )

    plt.savefig(
        os.path.join(GRAPH_DIR, filename),
        dpi=300,
        bbox_inches="tight"
    )

    plt.close()

    print("Saved:", filename)


# --------------------------------------------------
# ROC CURVES
# --------------------------------------------------

def plot_roc_curve(
    models,
    X_test,
    y_test,
    domain
):

    fig, ax = plt.subplots(figsize=(8, 6))

    for model_name, model in models.items():

        probabilities = model.predict_proba(X_test)[:, 1]

        fpr, tpr, _ = roc_curve(
            y_test,
            probabilities
        )

        roc_auc = auc(fpr, tpr)

        ax.plot(
            fpr,
            tpr,
            linewidth=2,
            label=f"{model_name.upper()} (AUC = {roc_auc:.3f})"
        )

    ax.plot(
        [0, 1],
        [0, 1],
        linestyle="--",
        label="Random Classifier"
    )

    ax.set_title(
        f"{domain.upper()} - ROC Curve",
        fontsize=14,
        fontweight="bold"
    )

    ax.set_xlabel("False Positive Rate")
    ax.set_ylabel("True Positive Rate")

    ax.legend(loc="lower right")
    ax.grid(alpha=0.3)

    plt.tight_layout()

    filename = f"{domain}_roc_curve.png"

    plt.savefig(
        os.path.join(GRAPH_DIR, filename),
        dpi=300,
        bbox_inches="tight"
    )

    plt.close()

    print("Saved:", filename)


# --------------------------------------------------
# PRECISION-RECALL CURVES
# --------------------------------------------------

def plot_precision_recall_curve(
    models,
    X_test,
    y_test,
    domain
):

    fig, ax = plt.subplots(figsize=(8, 6))

    for model_name, model in models.items():

        probabilities = model.predict_proba(X_test)[:, 1]

        precision, recall, _ = precision_recall_curve(
            y_test,
            probabilities
        )

        pr_auc = average_precision_score(
            y_test,
            probabilities
        )

        ax.plot(
            recall,
            precision,
            linewidth=2,
            label=f"{model_name.upper()} (AP = {pr_auc:.3f})"
        )

    baseline = y_test.mean()

    ax.axhline(
        y=baseline,
        linestyle="--",
        label=f"Positive Class Baseline ({baseline:.3f})"
    )

    ax.set_title(
        f"{domain.upper()} - Precision-Recall Curve",
        fontsize=14,
        fontweight="bold"
    )

    ax.set_xlabel("Recall")
    ax.set_ylabel("Precision")

    ax.legend(loc="best")
    ax.grid(alpha=0.3)

    plt.tight_layout()

    filename = f"{domain}_precision_recall_curve.png"

    plt.savefig(
        os.path.join(GRAPH_DIR, filename),
        dpi=300,
        bbox_inches="tight"
    )

    plt.close()

    print("Saved:", filename)


# --------------------------------------------------
# MODEL PERFORMANCE COMPARISON
# --------------------------------------------------

def plot_model_comparison():

    report_path = (
        f"{REPORT_DIR}/model_comparison.csv"
    )

    if not os.path.exists(report_path):
        raise FileNotFoundError(
            "model_comparison.csv not found. Run train.py first."
        )

    df = pd.read_csv(report_path)

    metrics = [
        "accuracy",
        "precision",
        "recall",
        "f1_score",
        "roc_auc",
        "pr_auc"
    ]

    for domain in DOMAINS:

        domain_df = df[
            df["domain"] == domain
        ].copy()

        if domain_df.empty:
            raise ValueError(
                f"No comparison results found for {domain}."
            )

        plot_df = domain_df.set_index("model")[metrics]

        ax = plot_df.T.plot(
            kind="bar",
            figsize=(11, 6),
            width=0.75
        )

        ax.set_title(
            f"{domain.upper()} - Model Performance Comparison",
            fontsize=14,
            fontweight="bold"
        )

        ax.set_xlabel("Evaluation Metrics")
        ax.set_ylabel("Score")

        ax.set_ylim(0, 1.1)

        ax.legend(
            title="Model",
            labels=[
                name.replace(f"{domain}_", "").replace("_test", "").upper()
                for name in plot_df.index
            ]
        )

        ax.grid(
            axis="y",
            alpha=0.3
        )

        plt.xticks(rotation=0)
        plt.tight_layout()

        filename = f"{domain}_model_comparison.png"

        plt.savefig(
            os.path.join(GRAPH_DIR, filename),
            dpi=300,
            bbox_inches="tight"
        )

        plt.close()

        print("Saved:", filename)


# --------------------------------------------------
# MAIN EXECUTION
# --------------------------------------------------

def main():

    print("\n" + "=" * 60)
    print("VEHICLE PREDICTIVE MAINTENANCE - MODEL EVALUATION")
    print("=" * 60)

    for domain in DOMAINS:

        print("\n" + "-" * 60)
        print(f"EVALUATING: {domain.upper()}")
        print("-" * 60)

        X_test, y_test, feature_columns = load_test_data(domain)

        models = {}

        for model_name in [
            "random_forest",
            "xgboost"
        ]:

            model = load_model(
                domain,
                model_name
            )

            # Ensure the model receives the correct feature order
            if list(model.feature_names_in_) != feature_columns:
                raise ValueError(
                    f"{domain}_{model_name}: Feature columns do not match."
                )

            models[model_name] = model

            # Generate confusion matrix
            plot_confusion_matrix(
                model,
                X_test,
                y_test,
                domain,
                model_name
            )

        # Generate ROC curve
        plot_roc_curve(
            models,
            X_test,
            y_test,
            domain
        )

        # Generate Precision-Recall curve
        plot_precision_recall_curve(
            models,
            X_test,
            y_test,
            domain
        )

    # Generate comparison charts
    print("\nGenerating model comparison charts...")

    plot_model_comparison()

    print("\n" + "=" * 60)
    print("MODEL EVALUATION COMPLETED SUCCESSFULLY!")
    print("=" * 60)

    print("\nAll evaluation graphs saved in:")
    print(GRAPH_DIR)


if __name__ == "__main__":

    main()
