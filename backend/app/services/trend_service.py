from collections import deque
from collections.abc import Sequence
from typing import Protocol

from app.models.anomaly import AnomalyRecord, AnomalyResult, Status
from app.models.config import TrendConfig


class RateCalculator(Protocol):
    def calculate(self, averages: Sequence[float], window: int) -> float: ...


class SampleSlope:
    def calculate(self, averages: Sequence[float], window: int) -> float:
        steps = min(window, len(averages) - 1)
        return (averages[-1] - averages[-steps - 1]) / steps if steps else 0.0


class TrendService:
    def __init__(self, calculator: RateCalculator | None = None):
        self.calculator = calculator or SampleSlope()

    def calculate(self, records: list[AnomalyRecord], config: TrendConfig) -> list[AnomalyResult]:
        scores: deque[float] = deque(maxlen=config.ma_window)
        averages: deque[float] = deque(maxlen=config.roc_window + 1)
        results = []
        for record in records:
            score = (
                record.normalized_score if record.normalized_score is not None else record.raw_score
            )
            scores.append(score)
            average = sum(value / len(scores) for value in scores)
            averages.append(average)
            roc = self.calculator.calculate(list(averages), config.roc_window)
            status = Status.NORMAL
            if config.enabled:
                if average >= config.critical_threshold:
                    status = Status.CRITICAL
                elif average >= config.warning_threshold:
                    status = Status.WARNING
                elif roc > config.degrading_roc_threshold:
                    status = Status.DEGRADING
            results.append(
                AnomalyResult(
                    **record.model_dump(),
                    score=score,
                    moving_average=average,
                    rate_of_change=roc,
                    status=status,
                    config_version=config.version,
                    config_device_id=config.device_id,
                )
            )
        return results
