"""Evaluate exported TensorRT networks with shared EfficientAD/PUAD scoring."""
import argparse
import json
from pathlib import Path

import torch
from torch import nn

from puad.efficientad.evaluate_qat import AD_CATEGORIES, CATEGORIES, evaluate
from puad.efficientad.inference import EfficientADInference


class TensorRTNetwork(nn.Module):
    """Single-input/output fixed-shape engine on the current PyTorch CUDA stream.

    One instance owns one execution context and is used sequentially.
    """
    def __init__(self, path):
        super().__init__()
        import tensorrt as trt
        self.logger = trt.Logger(trt.Logger.WARNING)
        trt.init_libnvinfer_plugins(self.logger, '')
        self.runtime = trt.Runtime(self.logger)
        self.engine = self.runtime.deserialize_cuda_engine(Path(path).read_bytes())
        if self.engine is None:
            raise RuntimeError(f'Cannot deserialize {path}. Check TensorRT version and target GPU compatibility.')
        names = [self.engine.get_tensor_name(index) for index in range(self.engine.num_io_tensors)]
        inputs = [name for name in names if self.engine.get_tensor_mode(name) == trt.TensorIOMode.INPUT]
        outputs = [name for name in names if self.engine.get_tensor_mode(name) == trt.TensorIOMode.OUTPUT]
        if len(inputs) != 1 or len(outputs) != 1:
            raise ValueError(f'Expected one input and one output in {path}')
        self.input_name, self.output_name = inputs[0], outputs[0]
        for name in names:
            if self.engine.get_tensor_location(name) != trt.TensorLocation.DEVICE:
                raise ValueError(f'Expected CUDA tensor binding {name} in {path}')
            if self.engine.get_tensor_format(name) != trt.TensorFormat.LINEAR:
                raise ValueError(f'Expected linear tensor binding {name} in {path}')
        types = {trt.float32: torch.float32, trt.float16: torch.float16}
        self.input_dtype = types[self.engine.get_tensor_dtype(self.input_name)]
        self.output_dtype = types[self.engine.get_tensor_dtype(self.output_name)]
        self.input_shape = tuple(self.engine.get_tensor_shape(self.input_name))
        self.output_shape = tuple(self.engine.get_tensor_shape(self.output_name))
        if self.input_shape != (1, 3, 256, 256) or any(size <= 0 for size in self.output_shape):
            raise ValueError(f'Expected fixed batch-one 256x256 engine in {path}')
        self.context = self.engine.create_execution_context()
        if self.context is None:
            raise RuntimeError(f'Cannot create execution context for {path}')
        self.register_buffer('_device_marker', torch.empty(0, device='cuda'))

    def forward(self, images):
        if tuple(images.shape) != self.input_shape:
            raise ValueError(f'Expected input shape {self.input_shape}, got {tuple(images.shape)}')
        if self._device_marker.device.type != 'cuda':
            raise ValueError('TensorRT engine requires CUDA tensors')
        images = images.to(device=self._device_marker.device, dtype=self.input_dtype).contiguous()
        output = torch.empty(self.output_shape, dtype=self.output_dtype, device=images.device)
        if not self.context.set_tensor_address(self.input_name, images.data_ptr()):
            raise RuntimeError('Cannot bind TensorRT input')
        if not self.context.set_tensor_address(self.output_name, output.data_ptr()):
            raise RuntimeError('Cannot bind TensorRT output')
        stream = torch.cuda.current_stream(images.device)
        if not self.context.execute_async_v3(stream_handle=stream.cuda_stream):
            raise RuntimeError('TensorRT inference failed')
        # Scoring and pooled student features use FP32 for every network.
        return output.float()


def load_tensorrt(bundle):
    stats = torch.load(bundle / 'normalization.pt', map_location='cpu')
    quantiles = torch.load(bundle / 'quantile.pt', map_location='cpu')
    return EfficientADInference(
        teacher=TensorRTNetwork(bundle / 'teacher.engine'),
        student=TensorRTNetwork(bundle / 'student.engine'),
        autoencoder=TensorRTNetwork(bundle / 'autoencoder.engine'),
        mu=stats['mu'], sigma=stats['sigma'], quantile=quantiles, device='cuda',
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset_root', type=Path)
    parser.add_argument('engine_root', type=Path)
    parser.add_argument('--dataset', choices=('ad', 'loco'), required=True)
    parser.add_argument('--categories', nargs='+')
    args = parser.parse_args()
    allowed = AD_CATEGORIES if args.dataset == 'ad' else CATEGORIES
    categories = args.categories or list(allowed)
    if any(category not in allowed for category in categories):
        parser.error(f'Categories for {args.dataset} must be chosen from {allowed}')
    if not torch.cuda.is_available():
        parser.error('TensorRT evaluation requires an available NVIDIA CUDA GPU')
    try:
        import tensorrt as trt
    except ImportError as error:
        parser.error(f'Cannot import TensorRT: {error}')
    if int(trt.__version__.split('.')[0]) < 10:
        parser.error('TensorRT 10+ is required')
    files = ('teacher.engine', 'student.engine', 'autoencoder.engine',
             'normalization.pt', 'quantile.pt', 'manifest.json')
    for category in categories:
        for filename in files:
            path = args.engine_root / category / filename
            if not path.is_file():
                parser.error(f'Missing engine bundle file: {path}')
        directories = ('train/good', 'test/good', 'ground_truth') if args.dataset == 'ad' else (
            'train/good', 'validation/good', 'test/good', 'test/structural_anomalies', 'test/logical_anomalies')
        for directory in directories:
            path = args.dataset_root / category / directory
            if not path.is_dir():
                parser.error(f'Missing dataset directory: {path}')
    rows = []
    for category in categories:
        bundle = args.engine_root / category
        model = load_tensorrt(bundle)
        print(f'Evaluating {category} TensorRT engines on {torch.cuda.get_device_name()}', flush=True)
        result = evaluate(args.dataset_root / category, bundle, args.dataset, model=model,
                          statistics_path=bundle / 'puad_statistics.npz')
        result.update(runtime='tensorrt', tensorrt_version=trt.__version__,
                      gpu=torch.cuda.get_device_name(), quantiles_source='exported validation quantiles')
        if args.dataset == 'ad':
            result['puad_pixel_auroc'] = result['efficient_ad_pixel_auroc']
            result.pop('puad_pixel_auroc_reason', None)
            result['puad_pixel_auroc_source'] = 'EfficientAD anomaly map'
        (bundle / 'results.json').write_text(json.dumps(result, indent=2))
        rows.append(result)
        print(json.dumps(result, indent=2), flush=True)
        del model
        torch.cuda.empty_cache()
    metrics = ('efficient_ad_image_auroc', 'puad_image_auroc')
    if args.dataset == 'ad':
        metrics += ('efficient_ad_pixel_auroc', 'puad_pixel_auroc')
    else:
        metrics += ('efficient_ad_sa_auroc', 'efficient_ad_la_auroc', 'puad_sa_auroc', 'puad_la_auroc')
    summary = {'categories': categories, 'runtime': 'tensorrt',
               'mean': {key: sum(row[key] for row in rows) / len(rows) for key in metrics}}
    (args.engine_root / 'evaluation_summary.json').write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
