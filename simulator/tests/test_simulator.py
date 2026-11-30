import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx

from simulator.client import SimulatorClient
from simulator.config import Config, parse_categories, parse_config
from simulator.generators import CategoryStreamGenerator, make_generators
from simulator.inference import (
    CategoryDataset,
    PUADV2TensorRTBackend,
    _verify_engine_bundle,
    discover_all_category_datasets,
    normalize_puad_score,
    render_heatmap_png,
)
from simulator.main import EventBudget, run, simulate_device
from simulator.models import (
    ALL_CATEGORIES,
    CATEGORY_SPECS,
    MVTEC_AD_CATEGORIES,
    MVTEC_LOCO_CATEGORIES,
    InferenceOutput,
    Mode,
)


def _synthetic_datasets(categories=ALL_CATEGORIES) -> dict[str, CategoryDataset]:
    datasets: dict[str, CategoryDataset] = {}
    for cat in categories:
        spec = CATEGORY_SPECS[cat]
        good = tuple(Path(f"/fake/{cat}/test/good/{i:03d}.png") for i in range(5))
        anom = tuple(Path(f"/fake/{cat}/test/defect/{i:03d}.png") for i in range(5))
        datasets[cat] = CategoryDataset(spec=spec, good_images=good, anomaly_images=anom)
    return datasets


class FakeBackend:
    def __init__(self, threshold: float = 5.0):
        self.threshold = threshold
        self.warmed: list[str] = []

    async def warmup(self, categories):
        self.warmed = list(categories)

    async def infer(self, category: str, image_path: Path) -> InferenceOutput:
        is_anom = image_path.parent.name != "good"
        raw = self.threshold + 12.0 if is_anom else self.threshold - 6.0
        norm = normalize_puad_score(raw, self.threshold)
        return InferenceOutput(
            raw_score=raw,
            normalized_score=norm,
            threshold=self.threshold,
            is_anomaly=is_anom,
            latency_ms=2.75,
            image_path=image_path,
        )

    def close(self) -> None:
        pass


class GeneratorAndConfigTests(unittest.TestCase):
    def test_all_twenty_categories_mapped_one_device_per_category(self):
        config = Config()
        self.assertEqual(len(config.active_categories), 20)
        self.assertEqual(len(config.device_ids), 20)
        self.assertEqual(config.device_ids[0], "jetson_bottle")
        self.assertEqual(config.device_ids[-1], "jetson_splicing_connectors")
        self.assertEqual(len(parse_categories("mvtec_ad")), len(MVTEC_AD_CATEGORIES))
        self.assertEqual(
            len(parse_categories("mvtec_loco_ad")), len(MVTEC_LOCO_CATEGORIES)
        )

    def test_mixed_and_per_device_or_category_modes(self):
        config = Config(
            categories=("bottle", "cable", "screw_bag"),
            device_modes={"bottle": Mode.RECOVERY, "jetson_screw_bag": Mode.REPLAY},
        )
        datasets = _synthetic_datasets(config.active_categories)
        generators = make_generators(config, datasets)
        self.assertEqual(
            [g.mode for g in generators],
            [Mode.RECOVERY, Mode.DEGRADATION, Mode.REPLAY],
        )
        self.assertEqual(
            [g.device_id for g in generators],
            ["jetson_bottle", "jetson_cable", "jetson_screw_bag"],
        )

    def test_score_normalization_across_positive_and_negative_thresholds(self):
        for th in (-1.4657, -0.4260, 0.0, 12.0975, 87.1098):
            self.assertAlmostEqual(normalize_puad_score(th, th), 0.75, places=6)
            scale = max(0.25 * max(th, 0.0), 0.75)
            low = normalize_puad_score(th - 2.5 * scale, th)
            warn = normalize_puad_score(th - 0.5 * scale, th)
            high = normalize_puad_score(th + 2.0 * scale, th)
            self.assertGreaterEqual(low, 0.0)
            self.assertLess(low, 0.5)
            self.assertGreaterEqual(warn, 0.5)
            self.assertLess(warn, 0.75)
            self.assertGreater(high, 0.75)
            self.assertLessEqual(high, 1.0)

    def test_modes_select_expected_image_pools_and_replay_covers_all(self):
        datasets = _synthetic_datasets(("bottle",))
        spec = CATEGORY_SPECS["bottle"]

        normal_gen = CategoryStreamGenerator(
            "jetson_bottle", spec, Mode.NORMAL, Config(seed=1), datasets["bottle"]
        )
        for _ in range(15):
            _, path = normal_gen.next_image()
            self.assertEqual(path.parent.name, "good")

        spike_gen = CategoryStreamGenerator(
            "jetson_bottle",
            spec,
            Mode.SPIKE,
            Config(seed=1, anomaly_probability=1.0),
            datasets["bottle"],
        )
        for _ in range(15):
            _, path = spike_gen.next_image()
            self.assertEqual(path.parent.name, "defect")

        deg_gen = CategoryStreamGenerator(
            "jetson_bottle",
            spec,
            Mode.DEGRADATION,
            Config(seed=3, degradation_slope=0.25),
            datasets["bottle"],
        )
        first_step, first_path = deg_gen.next_image()
        self.assertEqual(first_step, 1)
        self.assertEqual(first_path.parent.name, "good")
        later = [deg_gen.next_image()[1].parent.name for _ in range(10)]
        self.assertEqual(later[-4:], ["defect"] * 4)

        replay_gen = CategoryStreamGenerator(
            "jetson_bottle", spec, Mode.REPLAY, Config(seed=9), datasets["bottle"]
        )
        seen = {replay_gen.next_image()[1] for _ in range(10)}
        self.assertEqual(seen, set(datasets["bottle"].all_images))

    def test_seed_reproducible_even_with_image_uploads_and_interleaving(self):
        datasets = _synthetic_datasets(("bottle", "cable"))
        config_a = Config(seed=42, image_probability=1.0)
        config_b = Config(seed=42, image_probability=0.0)
        first = CategoryStreamGenerator(
            "jetson_bottle",
            CATEGORY_SPECS["bottle"],
            Mode.SPIKE,
            config_a,
            datasets["bottle"],
        )
        second = CategoryStreamGenerator(
            "jetson_bottle",
            CATEGORY_SPECS["bottle"],
            Mode.SPIKE,
            config_b,
            datasets["bottle"],
        )
        other = CategoryStreamGenerator(
            "jetson_cable",
            CATEGORY_SPECS["cable"],
            Mode.NOISY,
            config_a,
            datasets["cable"],
        )
        for _ in range(40):
            _, p1 = first.next_image()
            first.wants_image(0.8)
            other.next_image()
            _, p2 = second.next_image()
            self.assertEqual(p1, p2)

    def test_every_result_gets_an_image_by_default(self):
        datasets = _synthetic_datasets(("bottle",))
        generator = CategoryStreamGenerator(
            "jetson_bottle",
            CATEGORY_SPECS["bottle"],
            Mode.MIXED,
            Config(seed=3),
            datasets["bottle"],
        )
        self.assertTrue(
            all(generator.wants_image(score) for score in (0.0, 0.2, 0.49, 0.5, 1.0) * 20)
        )
        never = CategoryStreamGenerator(
            "jetson_bottle",
            CATEGORY_SPECS["bottle"],
            Mode.MIXED,
            Config(seed=3, image_probability=0.0),
            datasets["bottle"],
        )
        self.assertFalse(any(never.wants_image(score) for score in (0.1, 0.9) * 20))

    def test_configuration_cli_environment_and_validation(self):
        with patch.dict(
            "os.environ",
            {
                "CATEGORIES": "bottle,cable,screw_bag",
                "INTERVAL_SECONDS": ".2",
                "DEVICE_MODES": "bottle=recovery",
            },
            clear=True,
        ):
            config = parse_config(
                ["--devices", "2", "--device-mode", "jetson_bottle=noisy"]
            )
        self.assertEqual(config.active_categories, ("bottle", "cable"))
        self.assertEqual(config.interval, 0.2)
        self.assertEqual(
            config.mode_for_device("jetson_bottle", "bottle", Mode.NORMAL), Mode.NOISY
        )
        for overrides in [
            {"interval": 0},
            {"interval": float("nan")},
            {"anomaly_probability": 1.1},
            {"devices": 0},
            {"devices": 25},
            {"prefix": "../unsafe"},
            {"api_url": "ftp://localhost"},
            {"max_events": 0},
            {"device_modes": {"unknown": Mode.NORMAL}},
            {"device_modes": {"bottle": Mode.MIXED}},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                replace(Config(), **overrides).validate()


class ClientAndRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_registration_and_form_upload_contract(self):
        requests = []

        def respond(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(404)
            if request.url.path.endswith("/devices"):
                return httpx.Response(201, json={"enabled": True})
            return httpx.Response(201, json={})

        datasets = _synthetic_datasets(("screw_bag",))
        gen = CategoryStreamGenerator(
            "jetson_screw_bag",
            CATEGORY_SPECS["screw_bag"],
            Mode.NORMAL,
            Config(),
            datasets["screw_bag"],
        )
        backend = FakeBackend(threshold=-1.4657)
        step, img_path = gen.next_image()
        inf = await backend.infer("screw_bag", img_path)
        result = gen.build_result(step, inf)
        self.assertLess(result.raw_score, 0.0)
        self.assertLess(result.normalized_score, 0.5)

        async with httpx.AsyncClient(
            base_url="http://api/", transport=httpx.MockTransport(respond)
        ) as http:
            client = SimulatorClient(http)
            self.assertTrue(
                await client.ensure_device(
                    "jetson_screw_bag", name=CATEGORY_SPECS["screw_bag"].display_name
                )
            )
            self.assertTrue(await client.send(result))
            self.assertIn(
                "application/x-www-form-urlencoded",
                requests[-1].headers["content-type"],
            )
            self.assertIn(b"model_name=puad_v2_final", requests[-1].content)
            self.assertIn(
                b"model_version=trt_t-fp16_s-int8_ae-int8", requests[-1].content
            )
            with tempfile.TemporaryDirectory() as directory:
                image = Path(directory) / "sample.png"
                image.write_bytes(b"png fixture")
                self.assertTrue(await client.send(result, image))
            request = requests[-1]
            self.assertIn("multipart/form-data", request.headers["content-type"])
            self.assertIn(b'name="image"', request.content)
            self.assertIn(b"png fixture", request.content)

    async def test_concurrent_twenty_category_devices_and_global_budget(self):
        received = []

        async def respond(request):
            if request.url.path.endswith("/anomalies"):
                received.append(request.content)
            await asyncio.sleep(0.001)
            return httpx.Response(
                200 if request.method == "GET" else 201, json={"enabled": True}
            )

        config = Config(max_events=20, interval=0.001, image_probability=0)
        budget = await run(
            config,
            transport=httpx.MockTransport(respond),
            backend=FakeBackend(),
            datasets=_synthetic_datasets(),
        )
        self.assertEqual((budget.generated, budget.sent), (20, 20))
        self.assertEqual(len(received), 20)

    async def test_shutdown_waits_for_active_request_and_stops_new_events(self):
        stop = asyncio.Event()
        budget = EventBudget(None)

        class SlowClient:
            async def ensure_device(self, device_id, name=None, description=None):
                return True

            async def send(self, result, image, image_bytes=None):
                stop.set()
                await asyncio.sleep(0.005)
                return True

        config = Config(categories=("bottle",), interval=0.001)
        datasets = _synthetic_datasets(("bottle",))
        gen = CategoryStreamGenerator(
            "jetson_bottle",
            CATEGORY_SPECS["bottle"],
            Mode.NORMAL,
            config,
            datasets["bottle"],
        )
        await simulate_device(gen, config, SlowClient(), FakeBackend(), budget, stop)
        self.assertEqual((budget.generated, budget.sent), (1, 1))


class TensorRTIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_twenty_bundles_verified_and_live_trt_inference(self):
        try:
            import tensorrt  # noqa: F401
            import torch

            if not torch.cuda.is_available():
                self.skipTest("CUDA GPU not available")
        except ImportError:
            self.skipTest("TensorRT / PyTorch not installed in current test runner")

        config = Config()
        datasets = discover_all_category_datasets(config.dataset_dir, ALL_CATEGORIES)
        self.assertEqual(len(datasets), 20)
        for cat in ALL_CATEGORIES:
            spec = CATEGORY_SPECS[cat]
            _verify_engine_bundle(config.engines_dir / spec.domain / spec.category)

        backend = PUADV2TensorRTBackend(config.engines_dir)
        try:
            await backend.warmup(("bottle", "screw_bag"))
            good_out = await backend.infer("bottle", datasets["bottle"].good_images[0])
            anom_out = await backend.infer(
                "bottle", datasets["bottle"].anomaly_images[0]
            )
            self.assertFalse(good_out.is_anomaly)
            self.assertLess(good_out.normalized_score, 0.75)
            self.assertTrue(anom_out.is_anomaly)
            self.assertGreaterEqual(anom_out.normalized_score, 0.75)
            self.assertIsNotNone(anom_out.anomaly_map)
            png_bytes = render_heatmap_png(anom_out.image_path, anom_out.anomaly_map)
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))
            self.assertGreater(len(png_bytes), 1024)

            sb_good = await backend.infer(
                "screw_bag", datasets["screw_bag"].good_images[0]
            )
            self.assertLess(sb_good.threshold, 0.0)
            self.assertGreaterEqual(sb_good.normalized_score, 0.0)
            self.assertLessEqual(sb_good.normalized_score, 1.0)
        finally:
            backend.close()


if __name__ == "__main__":
    unittest.main()
