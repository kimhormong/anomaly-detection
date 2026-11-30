import argparse
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from simulator.inference import PUAD_ROOT
from simulator.models import (
    ALL_CATEGORIES,
    CATEGORY_SPECS,
    MVTEC_AD_CATEGORIES,
    MVTEC_LOCO_CATEGORIES,
    CategorySpec,
    Mode,
)

DEFAULT_ENGINES_DIR = PUAD_ROOT / "v2_final_tensorrt" / "engines"
DEFAULT_DATASET_DIR = PUAD_ROOT / "dataset"


def parse_categories(spec: str) -> tuple[str, ...]:
    tokens = [part.strip().lower() for part in spec.split(",") if part.strip()]
    if not tokens:
        raise ValueError("categories must not be empty")
    selected: list[str] = []
    for token in tokens:
        if token == "all":
            expanded = ALL_CATEGORIES
        elif token in {"mvtec_ad", "ad"}:
            expanded = MVTEC_AD_CATEGORIES
        elif token in {"mvtec_loco_ad", "mvtec_loco", "loco"}:
            expanded = MVTEC_LOCO_CATEGORIES
        elif token in CATEGORY_SPECS:
            expanded = (token,)
        else:
            raise ValueError(
                f"unknown category '{token}'; valid categories: {', '.join(ALL_CATEGORIES)}"
            )
        for cat in expanded:
            if cat not in selected:
                selected.append(cat)
    return tuple(selected)


@dataclass(frozen=True)
class Config:
    api_url: str = "http://localhost:8000"
    categories: tuple[str, ...] = ALL_CATEGORIES
    devices: int | None = None
    prefix: str = "jetson"
    interval: float = 1.0
    mode: Mode = Mode.MIXED
    anomaly_probability: float = 0.15
    image_probability: float = 1.0
    seed: int | None = None
    max_events: int | None = None
    degradation_slope: float = 0.02
    noise_stddev: float = 0.05
    recovery_start: float = 0.85
    timeout: float = 10.0
    engines_dir: Path = DEFAULT_ENGINES_DIR
    dataset_dir: Path = DEFAULT_DATASET_DIR
    device_modes: dict[str, Mode] = field(default_factory=dict)
    backend: str = "tensorrt"

    @property
    def backend_label(self) -> str:
        if self.backend == "onnx":
            return "ONNX Runtime (CPU)"
        return "TensorRT (Teacher FP16, Student INT8, AutoEncoder INT8)"

    @property
    def active_categories(self) -> tuple[str, ...]:
        if self.devices is None:
            return self.categories
        return self.categories[: self.devices]

    def device_id_for(self, category: str) -> str:
        return f"{self.prefix}_{category}" if self.prefix else category

    @property
    def device_ids(self) -> list[str]:
        return [self.device_id_for(cat) for cat in self.active_categories]

    @property
    def device_specs(self) -> list[tuple[str, CategorySpec]]:
        return [
            (self.device_id_for(cat), CATEGORY_SPECS[cat])
            for cat in self.active_categories
        ]

    def mode_for_device(self, device_id: str, category: str, default: Mode) -> Mode:
        if device_id in self.device_modes:
            return self.device_modes[device_id]
        if category in self.device_modes:
            return self.device_modes[category]
        return default

    def validate(self) -> None:
        if self.backend not in {"tensorrt", "onnx"}:
            raise ValueError("backend must be 'tensorrt' or 'onnx'")
        url = urlsplit(self.api_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.query
            or url.fragment
            or url.username
            or url.password
        ):
            raise ValueError(
                "api-url must be an HTTP(S) base URL without credentials, query or fragment"
            )
        try:
            _ = url.port
        except ValueError:
            raise ValueError("api-url has an invalid port") from None

        if not self.categories:
            raise ValueError("at least one category must be selected")
        unknown_cats = [c for c in self.categories if c not in CATEGORY_SPECS]
        if unknown_cats:
            raise ValueError(
                f"unknown categories: {', '.join(sorted(set(unknown_cats)))}"
            )

        if self.devices is not None and not 1 <= self.devices <= len(self.categories):
            raise ValueError(
                f"devices must be between 1 and {len(self.categories)} (selected category count)"
            )

        if any(
            not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", d)
            for d in self.device_ids
        ):
            raise ValueError(
                "device-prefix must produce valid device IDs (letters, digits, _ or -, max 64 characters)"
            )

        for name, value in (("interval", self.interval), ("timeout", self.timeout)):
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be finite and greater than zero")

        for name, value in (
            ("anomaly-probability", self.anomaly_probability),
            ("image-probability", self.image_probability),
            ("recovery-start", self.recovery_start),
            ("degradation-slope", self.degradation_slope),
            ("noise-stddev", self.noise_stddev),
        ):
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be finite and between 0 and 1")

        if self.max_events is not None and self.max_events < 1:
            raise ValueError("max-events must be a positive integer")

        valid_targets = set(self.device_ids) | set(self.active_categories)
        unknown_modes = set(self.device_modes) - valid_targets
        if unknown_modes:
            raise ValueError(
                f"device-mode contains unknown device/category IDs: {', '.join(sorted(unknown_modes))}"
            )
        if Mode.MIXED in self.device_modes.values():
            raise ValueError("per-device mode must be a concrete mode, not mixed")


def parse_config(argv: list[str] | None = None) -> Config:
    parser = argparse.ArgumentParser(
        description="Run PUAD v2 Final inference across dataset categories and stream to FastAPI."
    )
    parser.add_argument(
        "--api-url", default=os.getenv("API_URL", "http://localhost:8000")
    )
    parser.add_argument(
        "--backend",
        choices=("tensorrt", "onnx"),
        default="tensorrt",
        help="TensorRT on NVIDIA CUDA (default) or ONNX Runtime on CPU",
    )
    parser.add_argument(
        "--categories",
        default=os.getenv("CATEGORIES", "all"),
        help="Comma-separated categories, or 'all' (20), 'mvtec_ad' (15), 'mvtec_loco_ad' (5)",
    )
    parser.add_argument(
        "--devices",
        type=int,
        default=os.getenv("DEVICE_COUNT"),
        help="Optional cap on active category devices (defaults to all selected categories)",
    )
    parser.add_argument(
        "--device-prefix", dest="prefix", default=os.getenv("DEVICE_PREFIX", "jetson")
    )
    parser.add_argument(
        "--interval", type=float, default=os.getenv("INTERVAL_SECONDS", "1")
    )
    parser.add_argument(
        "--mode", type=Mode, choices=list(Mode), default=os.getenv("MODE", "mixed")
    )
    parser.add_argument(
        "--anomaly-probability",
        type=float,
        default=os.getenv("ANOMALY_PROBABILITY", "0.15"),
    )
    parser.add_argument(
        "--image-probability",
        type=float,
        default=os.getenv("IMAGE_UPLOAD_PROBABILITY", "1.0"),
    )
    parser.add_argument("--seed", type=int, default=os.getenv("RANDOM_SEED"))
    parser.add_argument("--max-events", type=int, default=os.getenv("MAX_EVENTS"))
    parser.add_argument(
        "--degradation-slope",
        type=float,
        default=os.getenv("DEGRADATION_SLOPE", "0.02"),
    )
    parser.add_argument(
        "--noise-stddev",
        type=float,
        default=os.getenv("NOISE_STDDEV", "0.05"),
    )
    parser.add_argument(
        "--recovery-start",
        type=float,
        default=os.getenv("RECOVERY_START", "0.85"),
    )
    parser.add_argument(
        "--timeout", type=float, default=os.getenv("REQUEST_TIMEOUT_SECONDS", "10")
    )
    parser.add_argument(
        "--engines-dir",
        type=Path,
        default=os.getenv("ENGINES_DIR", str(DEFAULT_ENGINES_DIR)),
        help="Root of the category model bundles",
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=os.getenv("DATASET_DIR", str(DEFAULT_DATASET_DIR)),
    )
    parser.add_argument(
        "--device-mode",
        action="append",
        default=[],
        metavar="DEVICE_OR_CATEGORY=MODE",
        help="Override one device or category's mode; repeat for multiple overrides",
    )

    raw_args = vars(parser.parse_args(argv))
    categories_raw = raw_args.pop("categories")
    overrides = [
        part.strip()
        for part in os.getenv("DEVICE_MODES", "").split(",")
        if part.strip()
    ]
    overrides.extend(raw_args.pop("device_mode"))

    try:
        categories = parse_categories(categories_raw)
        device_modes: dict[str, Mode] = {}
        for item in overrides:
            if "=" not in item:
                raise ValueError(f"invalid device-mode '{item}'; expected DEVICE=MODE")
            target, mode_str = item.split("=", 1)
            device_modes[target.strip()] = Mode(mode_str.strip())

        config = Config(
            categories=categories,
            device_modes=device_modes,
            **raw_args,
        )
        config.validate()
    except ValueError as error:
        parser.error(str(error))
    return config
