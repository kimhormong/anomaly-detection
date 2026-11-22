import random
from datetime import UTC, datetime
from uuid import uuid4

from simulator.config import Config
from simulator.models import AnomalyResult, Mode

MIXED_MODES = (Mode.NORMAL, Mode.DEGRADATION, Mode.SPIKE, Mode.RECOVERY, Mode.NOISY)


class ScoreGenerator:
    """Independent state and RNGs ensure scheduling/images never alter score sequences."""

    def __init__(self, device_id: str, mode: Mode, config: Config):
        self.device_id, self.mode, self.config = device_id, mode, config
        seed = config.seed if config.seed is not None else uuid4().hex
        self.random = random.Random(f"{seed}:{device_id}:scores")
        self.latency_random = random.Random(f"{seed}:{device_id}:latency")
        self.image_random = random.Random(f"{seed}:{device_id}:images")
        self.run_id = uuid4().hex
        self.step = 0
        self.noise = 0.0

    def next(self) -> AnomalyResult:
        c = self.config
        self.noise = 0.65 * self.noise + self.random.gauss(0, c.noise_stddev)
        if self.mode == Mode.DEGRADATION:
            score = c.baseline + c.degradation_slope * self.step + self.noise * 0.2
        elif self.mode == Mode.RECOVERY:
            score = (
                max(c.baseline, c.recovery_start - c.degradation_slope * self.step)
                + self.noise * 0.2
            )
        elif self.mode == Mode.NOISY:
            score = c.baseline + self.noise
        else:
            score = c.baseline + self.noise * 0.25
            if self.mode == Mode.SPIKE and self.random.random() < c.anomaly_probability:
                score = self.random.uniform(0.80, 0.98)
        score = round(max(0.0, min(1.0, score)), 6)
        self.step += 1
        return AnomalyResult(
            device_id=self.device_id,
            timestamp=datetime.now(UTC),
            product_id=f"P{self.run_id}_{self.step:09d}",
            raw_score=score,
            normalized_score=score,
            latency_ms=round(self.latency_random.uniform(12, 26), 2),
        )

    def wants_image(self, score: float) -> bool:
        probability = self.config.image_probability * (1.0 if score >= 0.5 else 0.1)
        return self.image_random.random() < probability


def make_generators(config: Config) -> list[ScoreGenerator]:
    return [
        ScoreGenerator(
            device,
            config.device_modes.get(
                device,
                MIXED_MODES[index % len(MIXED_MODES)]
                if config.mode == Mode.MIXED
                else config.mode,
            ),
            config,
        )
        for index, device in enumerate(config.device_ids)
    ]
