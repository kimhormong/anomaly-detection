import argparse
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from simulator.models import Mode


@dataclass(frozen=True)
class Config:
    api_url: str = "http://localhost:8000"
    devices: int = 3
    prefix: str = "jetson"
    interval: float = 1.0
    mode: Mode = Mode.MIXED
    anomaly_probability: float = 0.10
    image_probability: float = 0.50
    seed: int | None = None
    max_events: int | None = None
    degradation_slope: float = 0.01
    noise_stddev: float = 0.025
    baseline: float = 0.12
    recovery_start: float = 0.85
    timeout: float = 5.0
    sample_images: Path = Path(__file__).resolve().parent / "sample_images"
    device_modes: dict[str, Mode] = field(default_factory=dict)

    @property
    def device_ids(self) -> list[str]:
        width = max(2, len(str(self.devices)))
        return [
            f"{self.prefix}_{index:0{width}d}" for index in range(1, self.devices + 1)
        ]

    def validate(self) -> None:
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
        if not 1 <= self.devices <= 1000:
            raise ValueError("devices must be between 1 and 1000")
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
            ("baseline", self.baseline),
            ("recovery-start", self.recovery_start),
        ):
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        if self.recovery_start < self.baseline:
            raise ValueError("recovery-start must be at least baseline")
        for name, value in (
            ("degradation-slope", self.degradation_slope),
            ("noise-stddev", self.noise_stddev),
        ):
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError(f"{name} must be finite and between 0 and 1")
        if self.max_events is not None and self.max_events < 1:
            raise ValueError("max-events must be a positive integer")
        unknown = set(self.device_modes) - set(self.device_ids)
        if unknown:
            raise ValueError(
                f"device-mode contains unknown device IDs: {', '.join(sorted(unknown))}"
            )
        if Mode.MIXED in self.device_modes.values():
            raise ValueError("per-device mode must be a concrete mode, not mixed")


def parse_config(argv: list[str] | None = None) -> Config:
    parser = argparse.ArgumentParser(
        description="Simulate Jetson anomaly results through FastAPI's public HTTP API."
    )
    parser.add_argument(
        "--api-url", default=os.getenv("API_URL", "http://localhost:8000")
    )
    parser.add_argument("--devices", type=int, default=os.getenv("DEVICE_COUNT", "3"))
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
        default=os.getenv("ANOMALY_PROBABILITY", "0.10"),
    )
    parser.add_argument(
        "--image-probability",
        type=float,
        default=os.getenv("IMAGE_UPLOAD_PROBABILITY", "0.50"),
    )
    parser.add_argument("--seed", type=int, default=os.getenv("RANDOM_SEED"))
    parser.add_argument("--max-events", type=int, default=os.getenv("MAX_EVENTS"))
    parser.add_argument(
        "--degradation-slope",
        type=float,
        default=os.getenv("DEGRADATION_SLOPE", "0.01"),
    )
    parser.add_argument(
        "--noise-stddev", type=float, default=os.getenv("NOISE_STDDEV", "0.025")
    )
    parser.add_argument(
        "--baseline", type=float, default=os.getenv("BASELINE_SCORE", "0.12")
    )
    parser.add_argument(
        "--recovery-start", type=float, default=os.getenv("RECOVERY_START", "0.85")
    )
    parser.add_argument(
        "--timeout", type=float, default=os.getenv("REQUEST_TIMEOUT_SECONDS", "5")
    )
    parser.add_argument(
        "--sample-images",
        type=Path,
        default=os.getenv("SAMPLE_IMAGES_DIR", str(Config.sample_images)),
    )
    parser.add_argument(
        "--device-mode",
        action="append",
        default=[],
        metavar="DEVICE=MODE",
        help="Override one device's mode; repeat for multiple devices",
    )
    args = vars(parser.parse_args(argv))
    overrides = [
        part.strip()
        for part in os.getenv("DEVICE_MODES", "").split(",")
        if part.strip()
    ]
    overrides.extend(args.pop("device_mode"))
    try:
        device_modes = {}
        for item in overrides:
            device, mode = item.split("=", 1)
            device_modes[device.strip()] = Mode(mode.strip())
        config = Config(**args, device_modes=device_modes)
        config.validate()
    except ValueError as error:
        parser.error(str(error))
    return config
