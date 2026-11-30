"""Evaluate official baseline PUAD on all categories of MVTec LOCO AD and MVTec AD."""

import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np
from sklearn.metrics import confusion_matrix, precision_recall_curve, roc_auc_score
import torch
from tqdm import tqdm

from puad.dataset import build_dataset
from puad.efficientad.inference import load_efficient_ad
from puad.puad import PUAD

torch.backends.cuda.matmul.allow_tf32 = False
torch.backends.cudnn.allow_tf32 = False

LOCO_CATEGORIES = [
    "breakfast_box",
    "juice_bottle",
    "pushpins",
    "screw_bag",
    "splicing_connectors",
]

AD_CATEGORIES = [
    "bottle",
    "cable",
    "capsule",
    "carpet",
    "grid",
    "hazelnut",
    "leather",
    "metal_nut",
    "pill",
    "screw",
    "tile",
    "toothbrush",
    "transistor",
    "wood",
    "zipper",
]


def _compute_auroc_and_f1(scores: np.ndarray, classes: list):
    binary_targets = np.array([0 if c == "good" else 1 for c in classes], dtype=np.int32)
    overall_auc = float(roc_auc_score(binary_targets, scores))

    by_anomaly = {}
    for anom in sorted(set(classes) - {"good"}):
        sub_mask = np.array([c in ("good", anom) for c in classes])
        sub_targets = binary_targets[sub_mask]
        by_anomaly[anom] = float(roc_auc_score(sub_targets, scores[sub_mask]))

    prec, rec, ths = precision_recall_curve(binary_targets, scores)
    f1s = (2 * prec * rec) / (prec + rec + 1e-10)
    best_idx = int(np.argmax(f1s))
    th = float(ths[best_idx]) if best_idx < len(ths) else float(ths[-1])
    preds = (scores >= th).astype(np.int32)
    tn, fp, fn, tp = confusion_matrix(binary_targets, preds).ravel()

    n_normal = int(tn + fp)
    n_defects = int(tp + fn)
    f1_info = {
        "f1_max": float(f1s[best_idx]),
        "threshold": th,
        "fp": int(fp),
        "fn": int(fn),
        "tp": int(tp),
        "tn": int(tn),
        "normal": n_normal,
        "defects": n_defects,
        "fpr": float(fp / n_normal * 100.0) if n_normal > 0 else 0.0,
        "fnr": float(fn / n_defects * 100.0) if n_defects > 0 else 0.0,
        "total_error": int(fp + fn),
        "total_images": int(len(binary_targets)),
    }
    return overall_auc, by_anomaly, f1_info


def evaluate_category(
    dataset_path: str,
    model_dir_path: str,
    size: str = "s",
    feature_extractor: str = "student",
) -> dict:
    dataset_dir, category = os.path.split(os.path.abspath(dataset_path))
    dataset_name = os.path.split(dataset_dir)[1]

    efficient_ad_inference = load_efficient_ad(model_dir_path, size, dataset_name, category)
    train_dataset, valid_dataset, test_dataset = build_dataset(dataset_path)

    puad = PUAD(feature_extractor=feature_extractor)
    puad.load_efficient_ad(efficient_ad_inference)

    t0 = time.time()
    puad.train(train_dataset)
    puad.valid(valid_dataset)

    idx_to_class = {i: c for c, i in test_dataset.class_to_idx.items()}
    classes = []
    ead_scores = []
    puad_scores = []

    for img, label in tqdm(test_dataset, desc=f"PUAD evaluation [{category}]"):
        ead_score, maha_dist = puad._score_and_distance(img)
        puad_score = puad._combine_scores(ead_score, maha_dist)
        classes.append(idx_to_class[label])
        ead_scores.append(float(ead_score))
        puad_scores.append(float(puad_score))

    elapsed = time.time() - t0

    puad_scores_arr = np.asarray(puad_scores, dtype=np.float64)
    ead_scores_arr = np.asarray(ead_scores, dtype=np.float64)

    puad_auroc, puad_by_anomaly, f1_info = _compute_auroc_and_f1(puad_scores_arr, classes)
    ead_auroc, ead_by_anomaly, _ = _compute_auroc_and_f1(ead_scores_arr, classes)

    return {
        "category": category,
        "auroc": puad_auroc,
        "by_anomaly": puad_by_anomaly,
        "efficient_ad_image_auroc": ead_auroc,
        "efficient_ad_by_anomaly": ead_by_anomaly,
        **f1_info,
        "elapsed_sec": float(elapsed),
    }


def _summarize_dataset(results: dict, is_loco: bool) -> dict:
    rows = list(results.values())
    summary = {
        "num_categories": len(rows),
        "mean_auroc": float(np.mean([r["auroc"] for r in rows])),
        "mean_efficient_ad_image_auroc": float(np.mean([r["efficient_ad_image_auroc"] for r in rows])),
        "mean_f1_max": float(np.mean([r["f1_max"] for r in rows])),
        "total_images": int(sum(r["total_images"] for r in rows)),
        "total_normal": int(sum(r["normal"] for r in rows)),
        "total_defects": int(sum(r["defects"] for r in rows)),
        "total_fp": int(sum(r["fp"] for r in rows)),
        "total_fn": int(sum(r["fn"] for r in rows)),
        "total_error": int(sum(r["total_error"] for r in rows)),
    }
    if is_loco:
        summary["mean_la_auroc"] = float(
            np.mean([r["by_anomaly"]["logical_anomalies"] for r in rows])
        )
        summary["mean_sa_auroc"] = float(
            np.mean([r["by_anomaly"]["structural_anomalies"] for r in rows])
        )
        summary["mean_efficient_ad_la_auroc"] = float(
            np.mean([r["efficient_ad_by_anomaly"]["logical_anomalies"] for r in rows])
        )
        summary["mean_efficient_ad_sa_auroc"] = float(
            np.mean([r["efficient_ad_by_anomaly"]["structural_anomalies"] for r in rows])
        )
    return summary


def run_single_dataset(
    dataset_key: str,
    size: str,
    feature_extractor: str,
) -> dict:
    if dataset_key == "loco":
        categories = LOCO_CATEGORIES
        base_dir = ROOT / "dataset" / "mvtec_loco_anomaly_detection"
        model_dir = ROOT / "mvtec_loco_ad_models"
        out_file = ROOT / "puad" / "results_mvtec_loco.json"
        label = "MVTec LOCO AD"
    else:
        categories = AD_CATEGORIES
        base_dir = ROOT / "dataset" / "mvtec_anomaly_detection"
        model_dir = ROOT / "mvtec_ad_models"
        out_file = ROOT / "puad" / "results_mvtec_ad.json"
        label = "MVTec AD"

    print("=" * 80)
    print(f"Running PUAD on {label} (Size: {size}, Feature Extractor: {feature_extractor})")
    print("=" * 80)

    results = {}
    for cat in categories:
        cat_path = str(base_dir / cat)
        print(f"\n---> Evaluating: {cat}")
        res = evaluate_category(
            cat_path,
            str(model_dir),
            size=size,
            feature_extractor=feature_extractor,
        )
        results[cat] = res
        print(
            f"[{cat}] PUAD AUROC: {res['auroc'] * 100:.2f}% "
            f"(EfficientAD: {res['efficient_ad_image_auroc'] * 100:.2f}%) | "
            f"FP={res['fp']}, FN={res['fn']}, Err={res['total_error']} (took {res['elapsed_sec']:.1f}s)"
        )
        for a_type, score in res["by_anomaly"].items():
            print(f"       - {a_type}: {score * 100:.2f}%")

    with open(out_file, "w") as f:
        json.dump(results, f, indent=2)

    summary = _summarize_dataset(results, is_loco=(dataset_key == "loco"))
    print("\n" + "=" * 80)
    print(f"Summary for {label} (PUAD):")
    print(f"Mean PUAD AUROC       : {summary['mean_auroc'] * 100:.2f}%")
    print(f"Mean EfficientAD AUROC: {summary['mean_efficient_ad_image_auroc'] * 100:.2f}%")
    if dataset_key == "loco":
        print(f"Mean PUAD LA AUROC    : {summary['mean_la_auroc'] * 100:.2f}%")
        print(f"Mean PUAD SA AUROC    : {summary['mean_sa_auroc'] * 100:.2f}%")
    print(f"Total FP              : {summary['total_fp']}")
    print(f"Total FN              : {summary['total_fn']}")
    print(f"Total Error           : {summary['total_error']}")
    print(f"Saved dataset results to {out_file}")
    print("=" * 80)
    return results


def main():
    parser = argparse.ArgumentParser(description="Evaluate PUAD across MVTec LOCO AD and MVTec AD.")
    parser.add_argument("dataset", choices=["all", "loco", "ad"], default="all", nargs="?")
    parser.add_argument("--size", choices=["s", "m"], default="s")
    parser.add_argument("--feature_extractor", choices=["student", "teacher"], default="student")
    args = parser.parse_args()

    loco_results = None
    ad_results = None

    if args.dataset in ("loco", "all"):
        loco_results = run_single_dataset("loco", size=args.size, feature_extractor=args.feature_extractor)
    if args.dataset in ("ad", "all"):
        ad_results = run_single_dataset("ad", size=args.size, feature_extractor=args.feature_extractor)

    # Load existing split files if only one dataset was run so combined results.json stays complete when possible
    loco_path = ROOT / "puad" / "results_mvtec_loco.json"
    ad_path = ROOT / "puad" / "results_mvtec_ad.json"
    if loco_results is None and loco_path.is_file():
        with open(loco_path) as f:
            loco_results = json.load(f)
    if ad_results is None and ad_path.is_file():
        with open(ad_path) as f:
            ad_results = json.load(f)

    if loco_results is not None and ad_results is not None:
        loco_summary = _summarize_dataset(loco_results, is_loco=True)
        ad_summary = _summarize_dataset(ad_results, is_loco=False)
        all_rows = list(loco_results.values()) + list(ad_results.values())

        combined = {
            "model": "PUAD",
            "size": args.size,
            "feature_extractor": args.feature_extractor,
            "threshold_method": "F1-Max (per-category full test set)",
            "summary": {
                "mvtec_loco_anomaly_detection": loco_summary,
                "mvtec_anomaly_detection": ad_summary,
                "overall_all_20_categories": {
                    "num_categories": len(all_rows),
                    "mean_auroc": float(np.mean([r["auroc"] for r in all_rows])),
                    "mean_efficient_ad_image_auroc": float(
                        np.mean([r["efficient_ad_image_auroc"] for r in all_rows])
                    ),
                    "mean_f1_max": float(np.mean([r["f1_max"] for r in all_rows])),
                    "total_images": int(sum(r["total_images"] for r in all_rows)),
                    "total_normal": int(sum(r["normal"] for r in all_rows)),
                    "total_defects": int(sum(r["defects"] for r in all_rows)),
                    "total_fp": int(sum(r["fp"] for r in all_rows)),
                    "total_fn": int(sum(r["fn"] for r in all_rows)),
                    "total_error": int(sum(r["total_error"] for r in all_rows)),
                },
            },
            "mvtec_loco_anomaly_detection": loco_results,
            "mvtec_anomaly_detection": ad_results,
        }

        combined_file = ROOT / "puad" / "results.json"
        with open(combined_file, "w") as f:
            json.dump(combined, f, indent=2)
        print(f"\nSaved combined results for both datasets to {combined_file}")


if __name__ == "__main__":
    main()
