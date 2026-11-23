import asyncio
import logging
import signal

import httpx

from simulator.client import SimulatorClient
from simulator.config import Config, parse_config
from simulator.generators import CategoryStreamGenerator, make_generators
from simulator.inference import (
    CategoryDataset,
    InferenceBackend,
    PUADV2TensorRTBackend,
    discover_all_category_datasets,
    render_heatmap_png,
)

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


async def pause(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except (asyncio.TimeoutError, TimeoutError):
        pass


async def simulate_device(
    generator: CategoryStreamGenerator,
    config: Config,
    client: SimulatorClient,
    backend: InferenceBackend,
    budget: EventBudget,
    stop: asyncio.Event,
) -> None:
    description = (
        f"PUAD v2 Final TensorRT (Teacher FP16, Student INT8, AutoEncoder INT8) "
        f"inspection stream for category '{generator.category}' ({generator.spec.domain_label})."
    )
    logger.info(
        "[%s] category=%s domain=%s mode=%s (good=%d anomaly=%d)",
        generator.device_id,
        generator.category,
        generator.spec.domain,
        generator.mode,
        len(generator.dataset.good_images),
        len(generator.dataset.anomaly_images),
    )
    failures = 0
    loop = asyncio.get_running_loop()
    while not stop.is_set() and budget.claim():
        started = loop.time()
        step, image_path = generator.next_image()
        success = False
        try:
            output = await backend.infer(generator.category, image_path)
            result = generator.build_result(step, output)
            if await client.ensure_device(
                generator.device_id,
                name=generator.spec.display_name,
                description=description,
            ):
                wants_img = generator.wants_image(result.normalized_score)
                upload_image = image_path if wants_img else None
                heatmap_bytes = None
                if wants_img and output.anomaly_map is not None:
                    try:
                        heatmap_bytes = await asyncio.to_thread(
                            render_heatmap_png, image_path, output.anomaly_map
                        )
                    except OSError as error:
                        logger.warning(
                            "[%s] cannot render heatmap for %s (%s); sending score only",
                            generator.device_id,
                            image_path.name,
                            error,
                        )
                        upload_image = None
                success = await client.send(
                    result, upload_image, image_bytes=heatmap_bytes
                )
        except Exception as error:
            logger.warning(
                "[%s] inference failed on %s: %s",
                generator.device_id,
                image_path,
                error,
            )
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
    backend: InferenceBackend | None = None,
    datasets: dict[str, CategoryDataset] | None = None,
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

    active_categories = config.active_categories
    resolved_datasets = (
        datasets
        if datasets is not None
        else discover_all_category_datasets(config.dataset_dir, active_categories)
    )
    owns_backend = backend is None
    active_backend: InferenceBackend = (
        PUADV2TensorRTBackend(config.engines_dir) if backend is None else backend
    )

    budget = EventBudget(config.max_events)
    try:
        await active_backend.warmup(active_categories)
        generators = make_generators(config, resolved_datasets)
        device_count = len(generators)
        logger.info(
            "Simulating %d category devices with PUAD v2 Final TensorRT; "
            "interval=%.3fs per device; max_events=%s",
            device_count,
            config.interval,
            config.max_events or "unlimited",
        )
        async with httpx.AsyncClient(
            base_url=config.api_url.rstrip("/") + "/",
            timeout=httpx.Timeout(config.timeout),
            limits=httpx.Limits(
                max_connections=max(20, device_count),
                max_keepalive_connections=max(20, device_count),
            ),
            transport=transport,
        ) as http:
            client = SimulatorClient(http)
            await asyncio.gather(
                *(
                    simulate_device(g, config, client, active_backend, budget, stop)
                    for g in generators
                )
            )
    finally:
        for name in signals:
            loop.remove_signal_handler(name)
        if owns_backend:
            active_backend.close()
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
