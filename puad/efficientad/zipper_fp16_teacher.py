"""Create/evaluate an FP16 teacher with existing zipper INT8 student/AE exports."""
import argparse
import json
import shutil
from pathlib import Path

import torch

from puad.dataset import build_dataset
from puad.efficientad.qat import FP16Teacher, calibrate, load_qat


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset_path', type=Path)
    parser.add_argument('source_bundle', type=Path, help='Existing student+autoencoder INT8 zipper export')
    parser.add_argument('output_bundle', type=Path, help='New zipper export directory')
    args = parser.parse_args()
    if args.output_bundle.exists():
        parser.error('Output already exists; choose a new directory')
    if args.dataset_path.resolve().name != 'zipper':
        parser.error('This experiment is for zipper only')
    config = json.loads((args.source_bundle / 'config.json').read_text())
    if set(config.get('targets', '').split('+')) != {'student', 'autoencoder'}:
        parser.error('Source must have INT8 student+autoencoder and FP32 teacher')
    if config.get('teacher_precision', 'fp32') != 'fp32':
        parser.error('Source teacher must be FP32')
    model = load_qat(args.source_bundle)
    model.teacher = FP16Teacher(model.teacher)
    _, valid, _ = build_dataset(str(args.dataset_path))
    if not len(valid):
        parser.error('Normal validation data is required')
    # Check that this host can execute CPU FP16 convolutions before exporting.
    with torch.no_grad():
        result = model.teacher(valid[0].unsqueeze(0))
        if not torch.isfinite(result).all():
            raise RuntimeError('FP16 teacher produced non-finite features')
    args.output_bundle.mkdir(parents=True)
    for name in ('student_int8.pt', 'autoencoder_int8.pt', 'normalization.pt'):
        shutil.copy2(args.source_bundle / name, args.output_bundle / name)
    torch.save(model.teacher.teacher.state_dict(), args.output_bundle / 'teacher.pt')
    config.update(teacher_precision='fp16', teacher_normalization='original_fp32',
                  output_dir=str(args.output_bundle), dataset_path=str(args.dataset_path),
                  source_bundle=str(args.source_bundle.resolve()),
                  method='FP16 teacher; unchanged INT8 student and autoencoder')
    (args.output_bundle / 'config.json').write_text(json.dumps(config, indent=2))
    print('Preserving teacher normalization; recalibrating validation score quantiles', flush=True)
    torch.save(calibrate(model, valid), args.output_bundle / 'quantile.pt')
    print(f'Saved mixed FP16/INT8 zipper bundle: {args.output_bundle}', flush=True)


if __name__ == '__main__':
    main()
