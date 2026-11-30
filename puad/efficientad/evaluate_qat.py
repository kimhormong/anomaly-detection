"""Evaluate saved MVTec AD or LOCO QAT bundles without running fine-tuning."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from sklearn.metrics import roc_auc_score
from tqdm import tqdm

from puad.dataset import build_dataset
from puad.efficientad.qat import FP16Teacher, load_qat
from puad.puad import PUAD

CATEGORIES = ("breakfast_box", "juice_bottle", "pushpins", "screw_bag", "splicing_connectors")
AD_CATEGORIES = ("bottle", "cable", "capsule", "carpet", "grid", "hazelnut", "leather",
                 "metal_nut", "pill", "screw", "tile", "toothbrush", "transistor", "wood", "zipper")
BUNDLE_FILES = ("config.json", "normalization.pt", "quantile.pt")


def evaluate(dataset_path, bundle_path, dataset="loco", model=None, statistics_path=None):
    train, valid, test = build_dataset(str(dataset_path))
    if model is None:
        model = load_qat(bundle_path)
    if isinstance(model.teacher, FP16Teacher):
        print(f"FP16 teacher execution device = {next(model.teacher.parameters()).device}", flush=True)
    puad = PUAD(feature_extractor="student")
    puad.load_efficient_ad(model)
    print(f"{dataset_path.name}: fitting PUAD normal feature statistics", flush=True)
    puad.train(train)
    puad.valid(valid)
    if statistics_path is not None:
        np.savez(statistics_path,
            feature_vectors_mean=puad.feature_vectors_mean,
            feature_vectors_covinv=puad.feature_vectors_covinv,
            efficient_ad_mean=puad.efficient_ad_mean, efficient_ad_std=puad.efficient_ad_std,
            mahalanobis_mean=puad.mahalanobis_mean, mahalanobis_std=puad.mahalanobis_std)
    efficient_scores, puad_scores, labels = [], [], []
    pixel_scores, pixel_targets = [], []
    good_label = test.class_to_idx["good"]
    for index, (image, label) in enumerate(tqdm(test, desc=f"{dataset_path.name} joint evaluation")):
        result, teacher_output, student_output = model.run(
            image, is_for_puad=True, return_map=dataset == "ad")
        efficient_score = float(result.max()) if dataset == "ad" else float(result)
        efficient_scores.append(efficient_score)
        puad_scores.append(float(puad.score_from_outputs(efficient_score, teacher_output, student_output)))
        labels.append(label)
        if dataset == "ad":
            if label == good_label:
                mask = np.zeros(result.shape, dtype=bool)
            else:
                image_path = Path(test.samples[index][0])
                mask_path = dataset_path / "ground_truth" / image_path.parent.name / (image_path.stem + "_mask.png")
                with Image.open(mask_path) as mask_image:
                    mask = np.asarray(mask_image.convert("L").resize(
                        (result.shape[1], result.shape[0]), Image.NEAREST)) > 0
            pixel_scores.append(result.ravel())
            pixel_targets.append(mask.ravel())
    labels = np.asarray(labels)
    targets = labels != good_label
    efficient = roc_auc_score(targets, efficient_scores)
    combined = roc_auc_score(targets, puad_scores)
    efficient_types, combined_types = {}, {}
    for name, label in test.class_to_idx.items():
        if label != good_label:
            selected = (labels == label) | (labels == good_label)
            efficient_types[name] = roc_auc_score(targets[selected], np.asarray(efficient_scores)[selected])
            combined_types[name] = roc_auc_score(targets[selected], np.asarray(puad_scores)[selected])
    results = {"category": dataset_path.name,
               "efficient_ad_image_auroc": float(efficient),
               "puad_image_auroc": float(combined)}
    if dataset == "ad":
        results["efficient_ad_pixel_auroc"] = float(roc_auc_score(
            np.concatenate(pixel_targets), np.concatenate(pixel_scores)))
        results["puad_pixel_auroc"] = None
        results["puad_pixel_auroc_reason"] = "PUAD produces image scores only."
        results["puad_by_anomaly"] = {k: float(v) for k, v in combined_types.items()}
        return results
    for name, scores in (("efficient_ad", efficient_types), ("puad", combined_types)):
        results[f"{name}_by_anomaly"] = {k: float(v) for k, v in scores.items()}
        results[f"{name}_sa_auroc"] = float(scores["structural_anomalies"])
        results[f"{name}_la_auroc"] = float(scores["logical_anomalies"])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset_root", type=Path, help="MVTec dataset containing category directories")
    parser.add_argument("qat_root", type=Path, help="Saved QAT root containing category directories")
    parser.add_argument("--dataset", choices=("loco", "ad"), default="loco")
    parser.add_argument("--categories", nargs="+")
    args = parser.parse_args()
    allowed = AD_CATEGORIES if args.dataset == "ad" else CATEGORIES
    args.categories = args.categories or list(allowed)
    if any(category not in allowed for category in args.categories):
        parser.error(f"Categories for {args.dataset} must be chosen from {allowed}")
    # Detect incomplete exports before starting evaluation of any category.
    for category in args.categories:
        for filename in BUNDLE_FILES:
            path = args.qat_root / category / filename
            if not path.is_file():
                parser.error(f"Missing QAT export: {path}")
        config = json.loads((args.qat_root / category / "config.json").read_text())
        selected = config.get("targets", "student").split("+")
        for name in ("student", "teacher", "autoencoder"):
            filename = f"{name}_int8.pt" if name in selected else f"{name}.pt"
            path = args.qat_root / category / filename
            if not path.is_file():
                parser.error(f"Missing QAT export: {path}")
        directories = ("train/good", "test/good", "ground_truth") if args.dataset == "ad" else (
            "train/good", "validation/good", "test/good", "test/structural_anomalies", "test/logical_anomalies")
        for directory in directories:
            path = args.dataset_root / category / directory
            if not path.is_dir():
                parser.error(f"Missing dataset directory: {path}")
    rows = []
    for category in args.categories:
        results = evaluate(args.dataset_root / category, args.qat_root / category, args.dataset)
        (args.qat_root / category / "results.json").write_text(json.dumps(results, indent=2))
        print(json.dumps(results, indent=2), flush=True)
        rows.append(results)
    metrics = ("efficient_ad_image_auroc", "efficient_ad_sa_auroc", "efficient_ad_la_auroc",
               "puad_image_auroc", "puad_sa_auroc", "puad_la_auroc")
    if args.dataset == "ad":
        metrics = ("efficient_ad_image_auroc", "efficient_ad_pixel_auroc", "puad_image_auroc")
    summary = {"categories": list(args.categories),
               "mean": {key: sum(row[key] for row in rows) / len(rows) for key in metrics}}
    (args.qat_root / "evaluation_summary.json").write_text(json.dumps(summary, indent=2))
    print("Equal-category mean AUROC:", flush=True)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
