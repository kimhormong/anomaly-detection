import asyncio
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx

from simulator.client import SimulatorClient
from simulator.config import Config, parse_config
from simulator.generators import ScoreGenerator, make_generators
from simulator.main import EventBudget, discover_images, run, simulate_device
from simulator.models import Mode


class GeneratorTests(unittest.TestCase):
    def test_mixed_and_per_device_modes(self):
        config = Config(device_modes={"jetson_01": Mode.RECOVERY})
        generators = make_generators(config)
        self.assertEqual(
            [g.mode for g in generators], [Mode.RECOVERY, Mode.DEGRADATION, Mode.SPIKE]
        )
        self.assertEqual(
            [g.device_id for g in generators], ["jetson_01", "jetson_02", "jetson_03"]
        )

    def test_degradation_recovery_and_clamping(self):
        config = Config(noise_stddev=0, degradation_slope=0.1)
        for mode, increasing in [(Mode.DEGRADATION, True), (Mode.RECOVERY, False)]:
            generator = ScoreGenerator("jetson_01", mode, config)
            values = [generator.next().raw_score for _ in range(30)]
            self.assertTrue(all(0 <= value <= 1 for value in values))
            self.assertEqual(values, sorted(values, reverse=not increasing))
            self.assertNotEqual(values[0], values[-1])

    def test_seed_reproducible_even_with_images_and_interleaving(self):
        config = Config(seed=42)
        first = ScoreGenerator("jetson_01", Mode.SPIKE, config)
        second = ScoreGenerator("jetson_01", Mode.SPIKE, config)
        other = ScoreGenerator("jetson_02", Mode.SPIKE, config)
        for _ in range(50):
            result = first.next()
            first.wants_image(result.raw_score)
            other.next()
            self.assertEqual(result.raw_score, second.next().raw_score)

    def test_spikes_image_probability_and_unique_frames(self):
        generator = ScoreGenerator(
            "jetson_01",
            Mode.SPIKE,
            Config(seed=7, anomaly_probability=1, image_probability=1),
        )
        results = [generator.next() for _ in range(20)]
        self.assertTrue(
            all(
                r.raw_score >= 0.8 and generator.wants_image(r.raw_score)
                for r in results
            )
        )
        self.assertEqual(len({r.product_id for r in results}), 20)
        self.assertIsNotNone(results[0].timestamp.tzinfo)
        generator = ScoreGenerator(
            "jetson_01", Mode.NORMAL, Config(image_probability=0)
        )
        self.assertFalse(generator.wants_image(0.99))

    def test_low_scores_get_fewer_images(self):
        config = Config(seed=10)
        low = ScoreGenerator("jetson_01", Mode.NORMAL, config)
        high = ScoreGenerator("jetson_01", Mode.NORMAL, config)
        self.assertLess(
            sum(low.wants_image(0.1) for _ in range(1000)),
            sum(high.wants_image(0.9) for _ in range(1000)),
        )

    def test_configuration_cli_environment_and_validation(self):
        with patch.dict(
            "os.environ",
            {
                "DEVICE_COUNT": "2",
                "INTERVAL_SECONDS": ".2",
                "DEVICE_MODES": "jetson_01=recovery",
            },
            clear=True,
        ):
            config = parse_config(
                ["--devices", "3", "--device-mode", "jetson_01=noisy"]
            )
        self.assertEqual(config.devices, 3)
        self.assertEqual(config.interval, 0.2)
        self.assertEqual(config.device_modes["jetson_01"], Mode.NOISY)
        for overrides in [
            {"interval": 0},
            {"interval": float("nan")},
            {"anomaly_probability": 1.1},
            {"devices": 0},
            {"prefix": "../unsafe"},
            {"api_url": "ftp://localhost"},
            {"max_events": 0},
            {"device_modes": {"unknown": Mode.NORMAL}},
        ]:
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                replace(Config(), **overrides).validate()

    def test_no_images_and_budget(self):
        self.assertEqual(discover_images(Path("/nonexistent/anomaly-images")), [])
        budget = EventBudget(2)
        self.assertEqual(
            [budget.claim(), budget.claim(), budget.claim()], [True, True, False]
        )


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_registration_and_form_upload_contract(self):
        requests = []

        def respond(request):
            requests.append(request)
            if request.method == "GET":
                return httpx.Response(404)
            if request.url.path.endswith("/devices"):
                return httpx.Response(201, json={"enabled": True})
            return httpx.Response(201, json={})

        async with httpx.AsyncClient(
            base_url="http://api/", transport=httpx.MockTransport(respond)
        ) as http:
            client = SimulatorClient(http)
            self.assertTrue(await client.ensure_device("jetson_01"))
            self.assertTrue(await client.ensure_device("jetson_01"))
            result = ScoreGenerator("jetson_01", Mode.NORMAL, Config()).next()
            self.assertTrue(await client.send(result))
            self.assertIn(
                "application/x-www-form-urlencoded",
                requests[-1].headers["content-type"],
            )
            self.assertIn(b"model_version=simulation_v1", requests[-1].content)
            with tempfile.TemporaryDirectory() as directory:
                image = Path(directory) / "sample.jpg"
                image.write_bytes(b"image fixture")
                self.assertTrue(await client.send(result, image))
            request = requests[-1]
            self.assertIn("multipart/form-data", request.headers["content-type"])
            self.assertIn(b'name="image"', request.content)
            self.assertIn(b'name="device_id"', request.content)
            self.assertIn(b"image fixture", request.content)
            self.assertEqual(len([r for r in requests if "/devices" in r.url.path]), 2)

    async def test_disabled_device_is_not_overwritten(self):
        methods = []

        def respond(request):
            methods.append(request.method)
            return httpx.Response(200, json={"enabled": False})

        async with httpx.AsyncClient(
            base_url="http://api/", transport=httpx.MockTransport(respond)
        ) as http:
            self.assertFalse(await SimulatorClient(http).ensure_device("jetson_01"))
        self.assertEqual(methods, ["GET"])

    async def test_failed_requests_do_not_stop_next_send_and_missing_image_falls_back(
        self,
    ):
        attempts = 0

        def respond(request):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise httpx.ConnectError("backend offline", request=request)
            return httpx.Response(201)

        async with httpx.AsyncClient(
            base_url="http://api/", transport=httpx.MockTransport(respond)
        ) as http:
            client = SimulatorClient(http)
            result = ScoreGenerator("jetson_01", Mode.NORMAL, Config()).next()
            self.assertFalse(await client.send(result))
            self.assertTrue(await client.send(result, Path("/nonexistent/sample.jpg")))

    async def test_concurrent_devices_and_exact_global_limit(self):
        received = []

        async def respond(request):
            if request.url.path.endswith("/anomalies"):
                received.append(request.content)
            await asyncio.sleep(0.001)
            return httpx.Response(
                200 if request.method == "GET" else 201, json={"enabled": True}
            )

        budget = await run(
            Config(max_events=9, interval=0.001, image_probability=0),
            transport=httpx.MockTransport(respond),
        )
        self.assertEqual((budget.generated, budget.sent), (9, 9))
        self.assertEqual(len(received), 9)
        self.assertTrue(
            all(
                any(device.encode() in body for body in received)
                for device in Config().device_ids
            )
        )

    async def test_shutdown_waits_for_active_request_and_stops_new_events(self):
        stop = asyncio.Event()
        budget = EventBudget(None)

        class SlowClient:
            async def ensure_device(self, device_id):
                return True

            async def send(self, result, image):
                stop.set()
                await asyncio.sleep(0.005)
                return True

        config = Config(interval=0.001)
        await simulate_device(
            ScoreGenerator("jetson_01", Mode.NORMAL, config),
            config,
            SlowClient(),
            [],
            budget,
            stop,
        )
        self.assertEqual((budget.generated, budget.sent), (1, 1))


if __name__ == "__main__":
    unittest.main()
