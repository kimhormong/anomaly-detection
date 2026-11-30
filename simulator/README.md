# PUAD v2 Final Simulator

The simulator runs **PUAD v2 Final** inference across **20 dataset categories** (15 MVTec AD and 5 MVTec LOCO AD) and sends scores and inspection images to FastAPI. It supports TensorRT on NVIDIA hardware and ONNX Runtime on macOS.

## Architecture

- **Model**: PUAD v2 Final (`puad_v2_final`, version `trt_t-fp16_s-int8_ae-int8`)
  - `teacher.engine`: TensorRT **FP16** (preserving original FP32 channel normalization)
  - `student.engine`: TensorRT symmetric **INT8** Q/DQ
  - `autoencoder.engine`: TensorRT symmetric **INT8** Q/DQ
  - `cue_stats.pt`: Precomputed zero-data statistical baseline (4-cue unweighted z-score sum: `z_pixel + z_cs_max + z_spatial_var + z_log_maha` with calibrated per-category F1-max threshold)
- **Devices**: Maps **1 device per category** (`20` devices total by default: `jetson_bottle` .. `jetson_splicing_connectors`).
- **Score Calibration**:
  - `raw_score`: Exact signed 4-cue standardized PUAD v2 score $S(x)$ stored in QuestDB alongside `normalized_score`.
  - `normalized_score`: Shifted sigmoid in `[0, 1]` anchored at each category's F1-Max threshold $\tau^*$ (`0.75` = $\tau^*$ for `NG / Critical`, `0.50–0.74` = `Warning`, `< 0.50` = `OK / Normal`), used by the dashboard and trend engine.
- **Inspection Images with Heatmap**: Overlays the quantile-calibrated `256×256` PUAD v2 spatial anomaly map onto the inspected dataset image as a thermal heatmap PNG. By default every inspection result carries its image; `IMAGE_UPLOAD_PROBABILITY` sets the chance for each result, whatever its score.

## Run on macOS

The ONNX Runtime backend runs the bundled teacher, student, and autoencoder ONNX models on the CPU with the saved PUAD calibration. The bundle already contains the files needed for inference.

From the repository root, start Docker Desktop and run the following commands.

```bash
docker compose up --build -d
python3.12 -m venv simulator/.venv
source simulator/.venv/bin/activate
python -m pip install -r simulator/requirements.txt onnxruntime

python -m simulator.main \
  --backend onnx --device-prefix mac \
  --engines-dir v2_final_tensorrt/engines --dataset-dir dataset \
  --categories bottle --mode replay --seed 42 --max-events 10
```

Set `--dataset-dir` to the folder containing `mvtec_anomaly_detection/` and `mvtec_loco_anomaly_detection/`. In the dashboard at http://localhost:5173, refresh the device list and select `mac_bottle`. ONNX results report `onnx-cpu` as the model version.

## Run with the Monitoring Stack on Jetson

1. Ensure the monitoring stack is running from `anomaly-detection/`:

```bash
docker compose up --build -d
```

2. Run the simulator across all 20 categories using the TensorRT Python environment (`/home/dear/Desktop/ml_env/bin/python`):

```bash
cd /home/dear/Desktop/PUAD/anomaly-detection
/home/dear/Desktop/ml_env/bin/python -m simulator.main \
  --categories all --mode mixed --interval 1 --api-url http://localhost:8000
```

Open http://localhost:5173, click **Refresh**, and choose any of the 20 category devices (e.g. `Bottle (MVTec AD) · jetson_bottle`, `Screw Bag (MVTec LOCO) · jetson_screw_bag`).

## Command-Line Configuration

| CLI flag | Environment variable | Default |
| --- | --- | --- |
| `--api-url` | `API_URL` | `http://localhost:8000` |
| `--backend` | — | `tensorrt` (`onnx` runs on CPU) |
| `--categories` | `CATEGORIES` | `all` (`all`, `mvtec_ad`, `mvtec_loco_ad`, or comma-separated list) |
| `--devices` | `DEVICE_COUNT` | All selected categories (`20` for `all`) |
| `--device-prefix` | `DEVICE_PREFIX` | `jetson` |
| `--interval` | `INTERVAL_SECONDS` | `1` |
| `--mode` | `MODE` | `mixed` |
| `--anomaly-probability` | `ANOMALY_PROBABILITY` | `0.15` |
| `--image-probability` | `IMAGE_UPLOAD_PROBABILITY` | `1.0` (every result gets a heatmap image; lower it to save disk) |
| `--seed` | `RANDOM_SEED` | Unseeded |
| `--max-events` | `MAX_EVENTS` | Unlimited |
| `--degradation-slope` | `DEGRADATION_SLOPE` | `0.02` per sample |
| `--noise-stddev` | `NOISE_STDDEV` | `0.05` |
| `--recovery-start` | `RECOVERY_START` | `0.85` |
| `--timeout` | `REQUEST_TIMEOUT_SECONDS` | `10` seconds |
| `--engines-dir` | `ENGINES_DIR` | `../v2_final_tensorrt/engines` |
| `--dataset-dir` | `DATASET_DIR` | `../dataset` |
| `--device-mode TARGET=MODE` | `DEVICE_MODES` | No overrides (`TARGET` may be `jetson_bottle` or `bottle`) |

## Modes

| Mode | Real Image Sampling Behavior |
| --- | --- |
| `normal` | Samples unseen `test/good` images from the category |
| `spike` | Samples `test/good` images with occasional `test/<defect>` anomalies at `--anomaly-probability` |
| `degradation` | Defect probability ramps from `0` up to `1` by `--degradation-slope` per frame |
| `recovery` | Defect probability starts at `--recovery-start` and decreases toward `0` |
| `noisy` | Correlated fluctuating defect rate around baseline |
| `replay` | Cycles through every unseen `test/` image (`good` + all defect types) in the category |
| `mixed` | Cycles `normal`, `degradation`, `spike`, `recovery`, `noisy`, `replay` across category devices |

## Useful Examples

Replay all test images across all 20 categories (bounded at 100 events):

```bash
/home/dear/Desktop/ml_env/bin/python -m simulator.main \
  --categories all --mode replay --interval 0.5 --max-events 100 --seed 42
```

Run only MVTec LOCO AD categories (5 devices) or specific categories:

```bash
/home/dear/Desktop/ml_env/bin/python -m simulator.main --categories mvtec_loco_ad --mode spike
/home/dear/Desktop/ml_env/bin/python -m simulator.main --categories bottle,cable,screw_bag --device-mode screw_bag=degradation
```

## Verification

```bash
cd /home/dear/Desktop/PUAD/anomaly-detection
/home/dear/Desktop/ml_env/bin/python -m unittest discover -s simulator/tests -v
```
