# Non-WAL tables make successful SQL inserts immediately visible to subsequent reads.
# Configuration/device rows are append-only snapshots, not relational upserts.
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS anomaly_scores (
        timestamp TIMESTAMP, id STRING, device_id SYMBOL, product_id STRING,
        raw_score DOUBLE, normalized_score DOUBLE, image_url STRING, model_name SYMBOL,
        model_version SYMBOL, latency_ms DOUBLE
    ) TIMESTAMP(timestamp) PARTITION BY DAY BYPASS WAL""",
    """CREATE TABLE IF NOT EXISTS trend_config (
        updated_at TIMESTAMP, device_id SYMBOL, ma_window INT, roc_window INT,
        warning_threshold DOUBLE, critical_threshold DOUBLE, degrading_roc_threshold DOUBLE,
        enabled BOOLEAN, version LONG, created_at TIMESTAMP
    ) TIMESTAMP(updated_at) PARTITION BY MONTH BYPASS WAL""",
    """CREATE TABLE IF NOT EXISTS devices (
        updated_at TIMESTAMP, device_id SYMBOL, name STRING, description STRING,
        enabled BOOLEAN, created_at TIMESTAMP
    ) TIMESTAMP(updated_at) PARTITION BY MONTH BYPASS WAL""",
    """CREATE TABLE IF NOT EXISTS dashboard_config (
        updated_at TIMESTAMP, version LONG, payload STRING
    ) TIMESTAMP(updated_at) PARTITION BY MONTH BYPASS WAL""",
]
