import random
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from simulator.config import Config
from simulator.inference import CategoryDataset
from simulator.models import AnomalyResult, CategorySpec, InferenceOutput, Mode

MIXED_MODES = (
    Mode.NORMAL,
    Mode.DEGRADATION,
    Mode.SPIKE,
    Mode.RECOVERY,
    Mode.NOISY,
    Mode.REPLAY,
)


class _ShuffledDeck:
    """Cycles through all Paths before reshuffling so every test image gets coverage."""

    def __init__(self, items: tuple[Path, ...], rng: random.Random, shuffle: bool = True):
        if not items:
            raise ValueError("Image deck requires at least one image")
        self._base = list(items)
        self._rng = rng
        self._shuffle = shuffle
        self._pool: list[Path] = []
        self._index = 0
        self._refill()

    def _refill(self) -> None:
        self._pool = list(self._base)
        if self._shuffle:
            self._rng.shuffle(self._pool)
        self._index = 0

    def next(self) -> Path:
        if self._index >= len(self._pool):
            self._refill()
        chosen = self._pool[self._index]
        self._index += 1
        return chosen


class CategoryStreamGenerator:
    """Mode-aware real image selector + PUAD v2 result builder with isolated RNG streams."""

    def __init__(
        self,
        device_id: str,
        spec: CategorySpec,
        mode: Mode,
        config: Config,
        dataset: CategoryDataset,
    ) -> None:
        self.device_id = device_id
        self.spec = spec
        self.category = spec.category
        self.mode = mode
        self.config = config
        self.dataset = dataset

        seed = config.seed if config.seed is not None else uuid4().hex
        self.selection_random = random.Random(f"{seed}:{device_id}:selection")
        self.deck_random = random.Random(f"{seed}:{device_id}:decks")
        self.image_random = random.Random(f"{seed}:{device_id}:images")

        self._good_deck = _ShuffledDeck(dataset.good_images, self.deck_random, shuffle=True)
        self._anomaly_deck = _ShuffledDeck(dataset.anomaly_images, self.deck_random, shuffle=True)
        self._replay_deck = _ShuffledDeck(
            dataset.all_images, self.deck_random, shuffle=config.seed is not None
        )

        self.run_id = uuid4().hex[:8]
        self.step = 0
        self.noise = 0.0

    def _choose_defect(self) -> bool:
        c = self.config
        if self.mode == Mode.NORMAL:
            return False
        if self.mode == Mode.SPIKE:
            return self.selection_random.random() < c.anomaly_probability
        if self.mode == Mode.DEGRADATION:
            prob = min(1.0, c.degradation_slope * self.step)
            return self.selection_random.random() < prob
        if self.mode == Mode.RECOVERY:
            prob = max(0.0, c.recovery_start - c.degradation_slope * self.step)
            return self.selection_random.random() < prob
        if self.mode == Mode.NOISY:
            self.noise = 0.65 * self.noise + self.selection_random.gauss(
                0.0, c.noise_stddev * 4.0
            )
            base_rate = max(c.anomaly_probability, 0.25)
            prob = min(1.0, max(0.0, base_rate + self.noise))
            return self.selection_random.random() < prob
        return False

    def next_image(self) -> tuple[int, Path]:
        step = self.step + 1
        if self.mode == Mode.REPLAY:
            image_path = self._replay_deck.next()
        else:
            use_defect = self._choose_defect()
            image_path = (
                self._anomaly_deck.next() if use_defect else self._good_deck.next()
            )
        self.step = step
        return step, image_path

    def build_result(self, step: int, output: InferenceOutput) -> AnomalyResult:
        defect_kind = output.image_path.parent.name
        stem = output.image_path.stem
        product_id = f"{self.category}_{defect_kind}_{stem}_{self.run_id}_{step:06d}"[:128]
        return AnomalyResult(
            device_id=self.device_id,
            timestamp=datetime.now(timezone.utc),
            product_id=product_id,
            raw_score=output.raw_score,
            normalized_score=output.normalized_score,
            latency_ms=output.latency_ms,
            model_version=output.model_version,
            image_path=output.image_path,
        )

    def wants_image(self, normalized_score: float) -> bool:
        # Every score gets the same chance, so the default of 1.0 attaches a heatmap
        # to every inspection result. The draw always happens to keep seeded runs stable.
        return self.image_random.random() < self.config.image_probability


def make_generators(
    config: Config, datasets: dict[str, CategoryDataset]
) -> list[CategoryStreamGenerator]:
    generators: list[CategoryStreamGenerator] = []
    for index, (device_id, spec) in enumerate(config.device_specs):
        default_mode = (
            MIXED_MODES[index % len(MIXED_MODES)]
            if config.mode == Mode.MIXED
            else config.mode
        )
        mode = config.mode_for_device(device_id, spec.category, default_mode)
        generators.append(
            CategoryStreamGenerator(
                device_id=device_id,
                spec=spec,
                mode=mode,
                config=config,
                dataset=datasets[spec.category],
            )
        )
    return generators
