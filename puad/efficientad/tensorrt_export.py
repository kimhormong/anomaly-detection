"""Adapt saved QAT weights to symmetric INT8 Q/DQ, export ONNX, build TensorRT engines.

Requires ONNX and TensorRT 10+ on an NVIDIA GPU for engine building. CPU-only
ONNX export is available with --onnx-only. Engines export the three feature
networks; anomaly scoring and PUAD statistics remain outside the engines.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

import torch
from torch import nn
from torch.ao.quantization import (
    FakeQuantize, MovingAverageMinMaxObserver, MovingAveragePerChannelMinMaxObserver,
    QConfig, QuantStub, disable_observer, prepare_qat,
)
from torch.utils.data import DataLoader
from tqdm import trange

from puad.dataset import build_dataset
from puad.efficientad.qat import calibrate, load_qat
from puad.networks import AutoEncoder, PDN_M, PDN_S


class SymmetricQAT(nn.Module):
    def __init__(self, network):
        super().__init__()
        self.input_quant = QuantStub()
        self.network = network

    def forward(self, images):
        return self.network(self.input_quant(images))


def prepare_symmetric(network):
    """Signed symmetric activation/weight quantization for TensorRT Q/DQ."""
    model = SymmetricQAT(network).train()
    model.qconfig = QConfig(
        activation=FakeQuantize.with_args(observer=MovingAverageMinMaxObserver,
            quant_min=-128, quant_max=127, dtype=torch.qint8, qscheme=torch.per_tensor_symmetric),
        weight=FakeQuantize.with_args(observer=MovingAveragePerChannelMinMaxObserver,
            quant_min=-128, quant_max=127, dtype=torch.qint8,
            qscheme=torch.per_channel_symmetric, ch_axis=0),
    )
    return prepare_qat(model, inplace=False)


def restore_trained_weights(bundle, name, size):
    network = (PDN_S(768) if size == 's' else PDN_M(768)) if name == 'student' else AutoEncoder(384, 256)
    state_path = bundle / f'{name}_qat_state.pt'
    if not state_path.is_file():
        raise FileNotFoundError(f'Missing prepared QAT checkpoint: {state_path}; use the training output bundle')
    state = torch.load(state_path, map_location='cpu')
    # FX observer buffers are deliberately omitted: TensorRT needs signed,
    # symmetric ranges, which are learned again during this adaptation run.
    network.load_state_dict({key: state[key] for key in network.state_dict()}, strict=True)
    return network.eval()


def adapt(network, train, steps, lr, seed, device):
    import copy
    torch.manual_seed(seed)
    reference = copy.deepcopy(network).to(device).eval().requires_grad_(False)
    prepared = prepare_symmetric(network).to(device)
    optimizer = torch.optim.Adam(prepared.parameters(), lr=lr)
    loader = DataLoader(train, batch_size=1, shuffle=True)
    batches = iter(loader)
    for step in trange(steps, desc='TensorRT symmetric INT8 QAT adaptation'):
        if step == int(steps * .8):
            prepared.apply(disable_observer)
        try:
            images = next(batches)
        except StopIteration:
            batches = iter(loader)
            images = next(batches)
        images = images.to(device)
        with torch.no_grad():
            target = reference(images)
        loss = (prepared(images) - target).square().mean()
        if not torch.isfinite(loss):
            raise RuntimeError('Non-finite adaptation loss')
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
    prepared.cpu().eval().apply(disable_observer)
    for module in prepared.modules():
        if isinstance(module, FakeQuantize) and torch.any(module.zero_point != 0):
            raise RuntimeError('TensorRT requires symmetric zero points')
    return prepared


class _TensorQDQ(torch.autograd.Function):
    @staticmethod
    def forward(ctx, values, scale, zero):
        return torch.fake_quantize_per_tensor_affine(values, float(scale.item()), 0, -128, 127)

    @staticmethod
    def symbolic(graph, values, scale, zero):
        zero = graph.op("Cast", zero, to_i=3)  # ONNX INT8
        quantized = graph.op("QuantizeLinear", values, scale, zero)
        return graph.op("DequantizeLinear", quantized, scale, zero)


class _ChannelQDQ(torch.autograd.Function):
    @staticmethod
    def forward(ctx, values, scale, zero):
        return torch.fake_quantize_per_channel_affine(values, scale, zero.int(), 0, -128, 127)

    @staticmethod
    def symbolic(graph, values, scale, zero):
        zero = graph.op("Cast", zero, to_i=3)
        quantized = graph.op("QuantizeLinear", values, scale, zero, axis_i=0)
        return graph.op("DequantizeLinear", quantized, scale, zero, axis_i=0)


class FrozenQDQ(nn.Module):
    def __init__(self, fake):
        super().__init__()
        if torch.any(fake.zero_point != 0):
            raise ValueError("Only symmetric QAT can be exported to TensorRT")
        self.register_buffer("scale", fake.scale.detach().clone())
        self.register_buffer("zero", torch.zeros_like(fake.zero_point, dtype=torch.int8))
        self.per_channel = fake.is_per_channel

    def forward(self, values):
        if self.per_channel:
            return _ChannelQDQ.apply(values, self.scale, self.zero)
        return _TensorQDQ.apply(values, self.scale, self.zero)


def freeze_for_export(model):
    import copy
    model = copy.deepcopy(model).cpu().eval()
    def replace(parent):
        for name, child in list(parent.named_children()):
            if isinstance(child, FakeQuantize):
                setattr(parent, name, FrozenQDQ(child))
            else:
                replace(child)
    replace(model)
    return model


def export_onnx(model, example, path, quantized):
    import onnx
    model = freeze_for_export(model) if quantized else model
    torch.onnx.export(model, example, str(path), opset_version=17,
        input_names=['images'], output_names=['features'],
        do_constant_folding=False, dynamo=False)
    graph = onnx.load(str(path))
    onnx.checker.check_model(graph)
    if quantized and not any(node.op_type == 'QuantizeLinear' for node in graph.graph.node):
        raise RuntimeError(f'Export lost INT8 Q/DQ nodes: {path}')


def build_engine(path, workspace_gb):
    import tensorrt as trt
    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    flags = 1 << int(trt.NetworkDefinitionCreationFlag.STRONGLY_TYPED)
    network = builder.create_network(flags)
    parser = trt.OnnxParser(network, logger)
    if not parser.parse(path.read_bytes()):
        raise RuntimeError('\n'.join(str(parser.get_error(i)) for i in range(parser.num_errors)))
    config = builder.create_builder_config()
    config.profiling_verbosity = trt.ProfilingVerbosity.DETAILED
    config.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, int(workspace_gb * (1 << 30)))
    # Precision is defined by FP16 ONNX types and explicit INT8 Q/DQ, not flags.
    serialized = builder.build_serialized_network(network, config)
    if serialized is None:
        raise RuntimeError(f'TensorRT build failed: {path}')
    path.with_suffix('.engine').write_bytes(bytes(serialized))
    runtime = trt.Runtime(logger)
    engine = runtime.deserialize_cuda_engine(serialized)
    if engine is None:
        raise RuntimeError('Engine deserialization failed')
    inspector = engine.create_engine_inspector()
    path.with_suffix('.layers.json').write_text(inspector.get_engine_information(trt.LayerInformationFormat.JSON))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset_path', type=Path)
    parser.add_argument('source_bundle', type=Path)
    parser.add_argument('output_dir', type=Path)
    parser.add_argument('--steps', type=int, default=300, help='Additional symmetric QAT updates per INT8 network')
    parser.add_argument('--lr', type=float, default=1e-5)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--workspace-gb', type=float, default=4)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cuda' if torch.cuda.is_available() else 'cpu')
    parser.add_argument('--onnx-only', action='store_true')
    args = parser.parse_args()
    if args.steps < 2 or not 0 < args.lr < float('inf') or not 0 < args.workspace_gb < float('inf'):
        parser.error('Steps must be >= 2; learning rate and workspace must be finite and positive')
    if args.output_dir.exists():
        parser.error('Output exists; choose a new directory')
    try:
        import onnx  # noqa: F401
    except ImportError:
        parser.error('Install onnx in the export environment')
    if not args.onnx_only:
        try:
            import tensorrt as trt
        except ImportError as error:
            parser.error(
                f'TensorRT import failed in {sys.executable}: {error}. '
                'Install TensorRT in this Python environment and use an NVIDIA CUDA GPU '
                'for engine building, or pass --onnx-only to export ONNX.'
            )
        if int(trt.__version__.split('.')[0]) < 10 or not torch.cuda.is_available():
            parser.error('Engine building requires TensorRT 10+ and an available NVIDIA CUDA GPU')
    config = json.loads((args.source_bundle / 'config.json').read_text())
    if config.get('targets') != 'student+autoencoder' or config.get('teacher_precision') != 'fp16':
        parser.error('Source must be QAT INT8 student+autoencoder with FP16 teacher')
    if Path(config['dataset_path']).resolve() != args.dataset_path.resolve():
        parser.error('Source bundle dataset_path does not match the requested category')
    train, valid, _ = build_dataset(str(args.dataset_path))
    if not len(train) or not len(valid):
        parser.error('Nonempty normal training/validation sets required')
    model = load_qat(args.source_bundle)
    args.output_dir.mkdir(parents=True)
    manifest = dict(size=config['size'], source_bundle=str(args.source_bundle.resolve()),
        dataset_path=str(args.dataset_path.resolve()), steps=args.steps, lr=args.lr, seed=args.seed,
        teacher_precision='fp16', student_precision='symmetric_int8_qdq',
        autoencoder_precision='symmetric_int8_qdq', teacher_normalization='original_fp32',
        input='ImageNet-normalized NCHW, fixed shape [1,3,256,256]',
        scoring='External FP32 anomaly maps and PUAD; refit PUAD for this export',
        engine_validation='Not evaluated on dataset; inspect layers and validate GPU outputs before deployment',
        torch_version=str(torch.__version__))
    for name in ('student', 'autoencoder'):
        network = restore_trained_weights(args.source_bundle, name, config['size'])
        prepared = adapt(network, train, args.steps, args.lr, args.seed, args.device)
        torch.save(prepared.state_dict(), args.output_dir / f'{name}_symmetric_qat.pt')
        export_onnx(prepared, torch.zeros(1,3,256,256), args.output_dir / f'{name}.onnx', True)
        setattr(model, name, prepared)
    # Export raw FP16 teacher with FP16 input/output; scoring casts features to FP32.
    export_onnx(model.teacher.teacher.cpu(), torch.zeros(1,3,256,256,dtype=torch.float16),
                args.output_dir / 'teacher.onnx', False)
    model.teacher.set_execution_device()
    shutil.copy2(args.source_bundle / 'normalization.pt', args.output_dir / 'normalization.pt')
    torch.save(calibrate(model, valid), args.output_dir / 'quantile.pt')
    if not args.onnx_only:
        for name in ('teacher', 'student', 'autoencoder'):
            build_engine(args.output_dir / f'{name}.onnx', args.workspace_gb)
        manifest['tensorrt_version'] = trt.__version__
        manifest['gpu'] = torch.cuda.get_device_name(0)
    (args.output_dir / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    print(f'Saved {"ONNX" if args.onnx_only else "ONNX and TensorRT engines"}: {args.output_dir}')


if __name__ == '__main__':
    main()
