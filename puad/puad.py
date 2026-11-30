from typing import Dict, Union

import numpy as np
from puad.dataset import NormalDataset
from puad.efficientad.inference import EfficientADInference
from sklearn.covariance import LedoitWolf
from sklearn.metrics import roc_auc_score
import torch
from torch import Tensor
import torchvision
from tqdm import tqdm


class PUAD:
    def __init__(self, feature_extractor: str = "student") -> None:
        self.feature_extractor: str = feature_extractor  # "student" or "teacher"

    def load_efficient_ad(self, efficient_ad_inference: EfficientADInference) -> None:
        self.efficient_ad_inference = efficient_ad_inference

    def train(self, dataset: Union[NormalDataset, torch.utils.data.Subset]) -> None:
        feature_vectors = []
        model = self.efficient_ad_inference
        for img in tqdm(dataset, desc="PUAD feature extraction"):
            # Statistics need only the selected feature network, not anomaly maps.
            with torch.no_grad():
                batch = img.to(model.device).unsqueeze(0)
                if self.feature_extractor == "student":
                    output = model.student(batch)
                    output = output[:, : output.shape[1] // 2]
                else:
                    output = model.normalization(model.teacher(batch))
                feature_vectors.append(self._feature_vector(output))
        feature_vectors = np.array(feature_vectors)
        self.feature_vectors_mean = np.mean(feature_vectors, axis=0)
        cov = LedoitWolf().fit(feature_vectors).covariance_
        self.feature_vectors_covinv = np.linalg.pinv(cov)

    @staticmethod
    def _feature_vector(output):
        return torch.mean(output, dim=(0, 2, 3)).detach().cpu().numpy()

    def _distance(self, feature_vector):
        centered_feature_vector = feature_vector - self.feature_vectors_mean
        return np.sqrt(max(0, np.dot(
            np.dot(centered_feature_vector, self.feature_vectors_covinv), centered_feature_vector
        )))

    def _score_and_distance(self, img):
        score, teacher_output, student_output = self.efficient_ad_inference.run(img, is_for_puad=True)
        output = student_output if self.feature_extractor == "student" else teacher_output
        return score, self._distance(self._feature_vector(output))

    def mahalanobis(self, img: Tensor) -> np.float32:
        return self._score_and_distance(img)[1]

    def valid(self, dataset: Union[NormalDataset, torch.utils.data.Subset]) -> None:
        efficient_ad_scores = []
        mahalanobis_distances = []
        for img in tqdm(dataset, desc="PUAD score normalization"):
            score, distance = self._score_and_distance(img)
            efficient_ad_scores.append(score)
            mahalanobis_distances.append(distance)
        self.efficient_ad_mean = np.mean(efficient_ad_scores)
        self.efficient_ad_std = np.std(efficient_ad_scores)
        self.mahalanobis_mean = np.mean(mahalanobis_distances)
        self.mahalanobis_std = np.std(mahalanobis_distances)

    def score_from_outputs(self, efficient_ad_score, teacher_output, student_output):
        output = student_output if self.feature_extractor == "student" else teacher_output
        mahalanobis_distance = self._distance(self._feature_vector(output))
        return self._combine_scores(efficient_ad_score, mahalanobis_distance)

    def test(self, img: Tensor) -> np.float32:
        efficient_ad_score, mahalanobis_distance = self._score_and_distance(img)
        return self._combine_scores(efficient_ad_score, mahalanobis_distance)

    def _combine_scores(self, efficient_ad_score, mahalanobis_distance):
        normalized_picturable_anomaly_score = (efficient_ad_score - self.efficient_ad_mean) / self.efficient_ad_std
        normalized_unpicturable_anomaly_score = (mahalanobis_distance - self.mahalanobis_mean) / self.mahalanobis_std
        return normalized_picturable_anomaly_score + normalized_unpicturable_anomaly_score

    def auroc(self, dataset: torchvision.datasets.ImageFolder) -> np.float64:
        anomaly_scores = []
        targets = []
        for img, label in tqdm(dataset, desc="PUAD evaluation"):
            anomaly_scores.append(self.test(img))
            targets.append(0 if label == dataset.class_to_idx["good"] else 1)
        return roc_auc_score(targets, anomaly_scores)

    def auroc_for_anomalies(self, dataset: torchvision.datasets.ImageFolder) -> Dict[str, np.float64]:
        idx_to_class = {i: c for c, i in dataset.class_to_idx.items()}

        good_scores = []
        good_targets = []
        anomaly_scores = {}
        anomaly_targets = {}
        for img, label in tqdm(dataset, desc="PUAD evaluation"):
            class_name = idx_to_class[label]
            pred = self.test(img)
            if class_name == "good":
                good_scores.append(pred)
                good_targets.append(0)
            else:
                if class_name not in anomaly_scores:
                    anomaly_scores[class_name] = []
                    anomaly_targets[class_name] = []
                anomaly_scores[class_name].append(pred)
                anomaly_targets[class_name].append(1)

        scores = good_scores + sum(anomaly_scores.values(), [])
        targets = good_targets + sum(anomaly_targets.values(), [])
        auroc_score = roc_auc_score(targets, scores)

        auroc_scores = {}
        for anomaly_class in anomaly_scores.keys():
            scores = good_scores + anomaly_scores[anomaly_class]
            targets = good_targets + anomaly_targets[anomaly_class]
            auroc_scores[anomaly_class] = roc_auc_score(targets, scores)

        return auroc_score, auroc_scores
