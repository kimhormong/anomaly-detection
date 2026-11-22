import asyncio
import logging
import signal
from collections.abc import Sequence
from pathlib import Path

import httpx

from simulator.client import SimulatorClient
from simulator.config import Config, parse_config
from simulator.generators import ScoreGenerator, make_generators

logger = logging.getLogger("simulator")


class EventBudget:
    """Global generated-event limit. claim() has no awaits and is atomic on this event loop."""

    def __init__(self, maximum: int | None):
        self.maximum = maximum
        self.generated = 0
        self.sent = 0

    def claim(self) -> bool:
        if self.maximum is not None and self.generated >= self.maximum:
            return False
        self.generated += 1
        return True


def discover_images(directory: Path) -> list[Path]:
    try:
        return sorted(
            p
            for p in directory.iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        )
    except OSError:
        return []


async def pause(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


async def simulate_device(
    generator: ScoreGenerator,
    config: Config,
    client: SimulatorClient,
    images: Sequence[Path],
    budget: EventBudget,
    stop: asyncio.Event,
) -> None:
    logger.info("[%s] mode=%s", generator.device_id, generator.mode)
    failures = 0
    loop = asyncio.get_running_loop()
    while not stop.is_set() and budget.claim():
        started = loop.time()
        result = generator.next()
        success = False
        if await client.ensure_device(generator.device_id):
            image = (
                generator.image_random.choice(images)
                if images and generator.wants_image(result.normalized_score)
                else None
            )
            success = await client.send(result, image)
        if success:
            budget.sent += 1
            failures = 0
        else:
            failures += 1
        if budget.maximum is not None and budget.generated >= budget.maximum:
            return
        # No catch-up bursts after slow requests. Failures back off independently per device.
        delay = (
            config.interval
            if success
            else max(config.interval, min(30.0, 2 ** min(failures - 1, 5)))
        )
        await pause(stop, max(0.0, delay - (loop.time() - started)))


async def run(
    config: Config,
    stop: asyncio.Event | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> EventBudget:
    config.validate()
    stop = stop if stop is not None else asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = []
    for name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(name, stop.set)
            signals.append(name)
        except (NotImplementedError, RuntimeError):
            pass
    images = discover_images(config.sample_images)
    if not images:
        logger.info(
            "No sample images in %s; continuing with scores only", config.sample_images
        )
    budget = EventBudget(config.max_events)
    generators = make_generators(config)
    logger.info(
        "Simulating %d devices; interval=%.3fs per device; max_events=%s",
        config.devices,
        config.interval,
        config.max_events or "unlimited",
    )
    try:
        async with httpx.AsyncClient(
            base_url=config.api_url.rstrip("/") + "/",
            timeout=httpx.Timeout(config.timeout),
            limits=httpx.Limits(
                max_connections=config.devices, max_keepalive_connections=config.devices
            ),
            transport=transport,
        ) as http:
            client = SimulatorClient(http)
            await asyncio.gather(
                *(
                    simulate_device(g, config, client, images, budget, stop)
                    for g in generators
                )
            )
    finally:
        for name in signals:
            loop.remove_signal_handler(name)
        logger.info(
            "Stopped: generated=%d sent=%d failed_or_skipped=%d",
            budget.generated,
            budget.sent,
            budget.generated - budget.sent,
        )
    return budget


def main() -> None:
    config = parse_config()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    try:
        asyncio.run(run(config))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
