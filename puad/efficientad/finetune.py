"""FP32 student-only fine-tuning from protected original EfficientAD S weights.

Normal target images + Imagenette output penalty; teacher/AE/conv1/conv2 frozen.
Every output root must be new. Evaluation keeps existing scoring recipes fixed.
"""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import random
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader
from torchvision import datasets, transforms
from threadpoolctl import threadpool_limits

from puad.common import build_imagenet_normalization
from puad.dataset import build_dataset
from puad.efficientad.inference import EfficientADInference
from puad.networks import PDN_S, AutoEncoder

PROJECT = Path(__file__).resolve().parents[2]
LOG = logging.getLogger(__name__)
CATEGORIES = ['breakfast_box','juice_bottle','pushpins','screw_bag','splicing_connectors']
VARIANTS = {'standard': (1e-6,5e-6), 'conservative': (2e-7,1e-6)}


def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data',type=Path,default=PROJECT/'dataset/mvtec_loco_anomaly_detection')
    p.add_argument('--models',type=Path,default=PROJECT/'mvtec_loco_ad_models')
    p.add_argument('--imagenette',type=Path,default=PROJECT/'dataset/imagenette2/train')
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--categories',nargs='+',choices=CATEGORIES,default=CATEGORIES)
    p.add_argument('--variants',nargs='+',choices=list(VARIANTS),default=list(VARIANTS))
    p.add_argument('--steps',type=int,default=1000)
    p.add_argument('--workers',type=int,default=2)
    p.add_argument('--device',choices=['cuda','cpu'],default='cuda')
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--skip-evaluation',action='store_true',help='For training smoke checks only')
    return p


def hashes(paths):
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def save_json(path,value):
    with Path(path).open('x') as f:json.dump(value,f,indent=2);f.write('\n')


def save_torch(path,value):
    with Path(path).open('xb') as f:torch.save(value,f)


def preflight(args):
    args.data=args.data.resolve();args.models=args.models.resolve();args.imagenette=args.imagenette.resolve();args.output=args.output.resolve()
    if os.path.lexists(args.output):raise FileExistsError(f'Refusing existing output root: {args.output}')
    for source in [args.models,args.data,args.imagenette]:
        if source==args.output or source in args.output.parents or args.output in source.parents:
            raise ValueError(f'Output must be separate from source data/models: {source}')
    if args.steps<1 or args.workers<0:raise ValueError('steps must be positive and workers nonnegative')
    if len(set(args.categories))!=len(args.categories) or len(set(args.variants))!=len(args.variants):raise ValueError('Duplicate categories/variants')
    files=[args.models/'s_size/teacher/teacher.pt']
    for c in args.categories:
        root=args.models/'s_size'/args.data.name/c
        files += [root/name for name in ['student.pt','autoencoder.pt','mu.pt','sigma.pt','quantile.pt']]
        for split in ['train/good','validation/good','test']:
            if not (args.data/c/split).is_dir():raise FileNotFoundError(args.data/c/split)
    for path in files:
        if not path.is_file():raise FileNotFoundError(path)
    auxiliary=datasets.ImageFolder(args.imagenette)
    if not len(auxiliary):raise ValueError('Empty Imagenette dataset')
    for path in [PROJECT/'results/accuracy/compact_v2'/f'{c}_selection.json' for c in args.categories]+[PROJECT/'results/accuracy/balanced_loco_v16_screened/selection.json']:
        if not path.is_file():raise FileNotFoundError(f'Fixed scorer configuration missing: {path}')
    return files,len(auxiliary),auxiliary.classes


def load_source(args,category):
    folder=args.models/'s_size'/args.data.name/category
    teacher,student,ae=PDN_S(384),PDN_S(768),AutoEncoder(384,256,padding=False)
    def read(path):return torch.load(path,map_location='cpu',weights_only=True)
    teacher.load_state_dict(read(args.models/'s_size/teacher/teacher.pt'))
    student.load_state_dict(read(folder/'student.pt'));ae.load_state_dict(read(folder/'autoencoder.pt'))
    return EfficientADInference(teacher,student,ae,read(folder/'mu.pt'),read(folder/'sigma.pt'),read(folder/'quantile.pt'),device=args.device)


def configure_student(model):
    model.teacher.requires_grad_(False).eval();model.autoencoder.requires_grad_(False).eval()
    model.student.requires_grad_(False)
    model.student.conv3.requires_grad_(True);model.student.conv4.requires_grad_(True);model.student.train()
    assert all(not p.requires_grad for p in model.teacher.parameters())
    assert all(not p.requires_grad for p in model.autoencoder.parameters())
    assert all(p.requires_grad==name.startswith(('conv3.','conv4.')) for name,p in model.student.named_parameters())


def seed_worker(worker_id):
    seed=torch.initial_seed()%2**32;random.seed(seed);np.random.seed(seed)


def loader(dataset,args,shuffle=False,seed=42,batch_size=1):
    return DataLoader(dataset,batch_size=batch_size,shuffle=shuffle,num_workers=args.workers,
                      pin_memory=args.device=='cuda',worker_init_fn=seed_worker,
                      generator=torch.Generator().manual_seed(seed),persistent_workers=args.workers>0)


def snapshot(model,path):
    path.mkdir(parents=True,exist_ok=False)
    save_torch(path/'student.pt',{k:v.detach().cpu().clone() for k,v in model.student.state_dict().items()})


def train_category(args,category,variant):
    torch.manual_seed(42);np.random.seed(42);random.seed(42)
    model=load_source(args,category);configure_student(model)
    frozen={name:value.detach().cpu().clone() for name,value in model.student.state_dict().items() if name.startswith(('conv1.','conv2.'))}
    protected={name:{key:value.detach().cpu().clone() for key,value in network.state_dict().items()} for name,network in [('teacher',model.teacher),('autoencoder',model.autoencoder)]}
    train=build_dataset(str(args.data/category))[0]
    auxiliary=datasets.ImageFolder(args.imagenette,transform=transforms.Compose([
        transforms.Resize((512,512)),transforms.RandomGrayscale(p=.3),transforms.CenterCrop((256,256)),
        transforms.ToTensor(),build_imagenet_normalization()]))
    normal_loader=loader(train,args,True,42);aux_loader=loader(auxiliary,args,True,43)
    normal_iter=iter(normal_loader);aux_iter=iter(aux_loader)
    lr3,lr4=VARIANTS[variant]
    optimizer=torch.optim.Adam([{'params':model.student.conv3.parameters(),'lr':lr3},
                                {'params':model.student.conv4.parameters(),'lr':lr4}],weight_decay=1e-5)
    root=args.output/variant/category;root.mkdir(parents=True,exist_ok=False)
    save_json(root/'config.json',{'variant':variant,'category':category,'lr_conv3':lr3,'lr_conv4':lr4,'steps':args.steps,'batch_size':1,'weight_decay':1e-5,'hard_quantile':.999,'loss_weights':{'hard':1,'imagenette_penalty':1,'frozen_autoencoder':1},'normal_augmentation':'none','auxiliary_augmentation':'resize512, random grayscale0.3, center crop256, ImageNet normalization','seed':42,'trainable_student_layers':['conv3','conv4'],'teacher_autoencoder_and_conv1_conv2_frozen':True,'starting_checkpoint':str(args.models/'s_size'/args.data.name/category/'student.pt'),'precision':'FP32; TF32 disabled','normal_train_images':len(train)})
    checkpoints=sorted({0,*[s for s in [250,500,1000] if s<=args.steps],args.steps})
    snapshot(model,root/'checkpoints/000000');start=time.perf_counter()
    with (root/'training.jsonl').open('x') as log:
        for step in range(1,args.steps+1):
            try:images=next(normal_iter)
            except StopIteration:normal_iter=iter(normal_loader);images=next(normal_iter)
            try:auxiliary_images,_=next(aux_iter)
            except StopIteration:aux_iter=iter(aux_loader);auxiliary_images,_=next(aux_iter)
            images=images.to(args.device,non_blocking=True);auxiliary_images=auxiliary_images.to(args.device,non_blocking=True)
            with torch.no_grad():teacher=model.normalization(model.teacher(images));ae=model.autoencoder(images)
            output=model.student(images);error=(teacher-output[:,:384]).square()
            with torch.no_grad():threshold=torch.quantile(error.detach(),.999)
            hard=error[error>=threshold].mean();penalty=model.student(auxiliary_images)[:,:384].square().mean();ae_loss=(ae-output[:,384:]).square().mean();loss=hard+penalty+ae_loss
            if not torch.isfinite(loss):raise FloatingPointError(f'Nonfinite loss: {variant}/{category}/{step}')
            optimizer.zero_grad(set_to_none=True);loss.backward();optimizer.step()
            if step==1 or step%50==0 or step==args.steps:
                row={'step':step,'loss':float(loss.detach()),'hard':float(hard.detach()),'imagenette_penalty':float(penalty.detach()),'ae_matching':float(ae_loss.detach()),'elapsed_seconds':time.perf_counter()-start};log.write(json.dumps(row)+'\n');log.flush();LOG.info('TRAIN %s/%s %s',variant,category,row)
            if step in checkpoints:snapshot(model,root/'checkpoints'/f'{step:06d}')
    for name,value in frozen.items():assert torch.equal(model.student.state_dict()[name].cpu(),value),f'Frozen layer changed: {name}'
    for name,network in [('teacher',model.teacher),('autoencoder',model.autoencoder)]:
        for key,value in network.state_dict().items():assert torch.equal(value.cpu(),protected[name][key]),f'Frozen network changed: {name}/{key}'
    final=variant+'/'+category+'/checkpoints/'+f'{args.steps:06d}'+'/student.pt'
    changed=any(not torch.equal(model.student.state_dict()[key].cpu(),value) for key,value in torch.load(root/'checkpoints/000000/student.pt',map_location='cpu',weights_only=True).items() if key.startswith(('conv3.','conv4.')))
    assert changed,'Student trainable weights did not change'
    save_json(root/'training_verification.json',{'frozen_tensor_checks':'passed','trainable_weights_changed':changed,'checkpoints':checkpoints,'final_checkpoint':final,'elapsed_seconds':time.perf_counter()-start})
    del normal_iter,aux_iter,normal_loader,aux_loader,optimizer,model
    if args.device=='cuda':torch.cuda.empty_cache()


@torch.inference_mode()
def recalibrate(model,validation,args):
    maps={'student':[],'autoencoder':[]}
    for images in loader(validation,args,batch_size=8):
        images=images.to(args.device);teacher=model.normalization(model.teacher(images));student=model.student(images);ae=model.autoencoder(images)
        for name,error in [('student',(teacher-student[:,:384]).square()),('autoencoder',(ae-student[:,384:]).square())]:maps[name].append(F.interpolate(error.mean(1,keepdim=True),(256,256),mode='bilinear').flatten().cpu())
    quantiles={}
    for name,parts in maps.items():
        low,high=torch.quantile(torch.cat(parts),torch.tensor([.9,.995]))
        if not torch.isfinite(low+high) or high<=low:raise ValueError('Invalid validation quantiles: '+name)
        for prefix,value in [('q_a_',low),('q_b_',high)]:quantiles[prefix+name]=value;setattr(model,prefix+name,value.to(args.device))
    return quantiles


def experiment_imports():
    path=str(PROJECT/'experiments/accuracy')
    if path not in sys.path:sys.path.insert(0,path)
    from extract import features
    from export_compact import build
    from search import score_config,metric,split_indices,descriptor
    from balanced_loco import raw_scores,calibrated
    return features,build,score_config,metric,split_indices,descriptor,raw_scores,calibrated


@torch.inference_mode()
def extract_cache(model,datasets,args):
    features=experiment_imports()[0];cache={};model.student.eval()
    for split,dataset in zip(['train','validation','test'],datasets):
        rows={}
        for batch in loader(dataset,args,batch_size=8):
            images=batch[0] if split=='test' else batch
            for key,value in features(model,images.to(args.device)).items():rows.setdefault(key,[]).append(value)
        cache.update({split+'/'+k:np.concatenate(v) for k,v in rows.items()})
    test=datasets[-1];cache['paths']=np.array([p for p,_ in test.samples]);cache['labels']=np.array([test.classes[label] for _,label in test.samples]);return cache


def fit_scores(cache,category):
    _,build,score_config,_,_,descriptor,raw_scores,calibrated=experiment_imports()
    # Preserve separate query shapes: tiny nearest-neighbor roundoff can alter
    # empirical-tail ranks when validation samples are queried against themselves.
    validation=dict(cache)
    for key in cache:
        if key.startswith('validation/'):validation['test/'+key[11:]]=cache[key]
    config=json.loads((PROJECT/'results/accuracy/compact_v2'/f'{category}_selection.json').read_text());state={}
    ct=sum(weight*build(cache,head,str(i)+'/',state) for i,(head,weight) in enumerate(zip(config['heads'],config['weights'])))
    cv=sum(weight*build(validation,head,str(i)+'/',{}) for i,(head,weight) in enumerate(zip(config['heads'],config['weights'])))
    current=ct.copy();refinement_state={}
    recipe=json.loads((PROJECT/'results/accuracy/balanced_loco_v16_screened/selection.json').read_text())['categories'][category]
    if recipe['weight']:
        from sklearn.decomposition import PCA
        from sklearn.neighbors import LocalOutlierFactor
        cfg=recipe['head'];values=[np.concatenate([descriptor(cache,split,source,cfg['pooling']) for source in cfg['sources']],1) for split in ['train','validation','test']]
        center=values[0].mean(0);scale=np.maximum(values[0].std(0),max(np.median(values[0].std(0))*.01,1e-8));z=[(x-center)/scale for x in values]
        pca=PCA(n_components=64,svd_solver='randomized',random_state=42).fit(z[0]);basis=pca.components_[:cfg['dimension']].T;projection=basis/np.sqrt(np.maximum(pca.explained_variance_[:cfg['dimension']],.1));coords=[(x-pca.mean_)@projection for x in z]
        refinement_state={'center':center,'scale':scale,'pca_mean':pca.mean_,'projection':projection}
        if cfg['kind']=='residual':refinement_state['basis']=basis
        elif cfg['kind'].startswith('lof'):
            fitted=LocalOutlierFactor(n_neighbors=int(cfg['kind'][3:]),novelty=True).fit(coords[0]);refinement_state.update(reference=coords[0],radius=fitted._distances_fit_X_[:,-1],lrd=fitted._lrd)
        else:assert cfg['kind']=='gaussian'
        rv,rt=[raw_scores(refinement_state,x,cfg['kind']) for x in values[1:]]
        current=(1-recipe['weight'])*calibrated(cv,ct,recipe['calibration'])+recipe['weight']*calibrated(rv,rt,recipe['calibration'])
        refinement_state.update(reference_validation=cv,head_validation=rv)
    baseline=score_config(cache,dict(source='student',pooling='mean',estimator='lw',map='score',weight=1.))
    predictions={'efficientad':cache['test/score'],'original_puad':baseline,'compact_v2':ct,'fixed_current':current}
    return predictions,state,refinement_state


def evaluate_one(args,category,group,checkpoint=None,recalibrate_maps=True):
    _,_,_,metric,split_indices,_,_,_=experiment_imports();output=args.output/'evaluations'/group/category;output.mkdir(parents=True,exist_ok=False)
    model=load_source(args,category)
    if checkpoint is not None:model.student.load_state_dict(torch.load(checkpoint,map_location=args.device,weights_only=True))
    model.student.eval();datasets=build_dataset(str(args.data/category))
    quantiles=recalibrate(model,datasets[1],args) if recalibrate_maps else {name:getattr(model,name).cpu() for name in ['q_a_student','q_b_student','q_a_autoencoder','q_b_autoencoder']}
    save_torch(output/'quantile.pt',quantiles);cache=extract_cache(model,datasets,args);np.savez_compressed(output/'features.npz',**cache)
    predictions,compact_state,refinement_state=fit_scores(cache,category)
    np.savez_compressed(output/'compact_statistics.npz',**compact_state);np.savez_compressed(output/'refinement_statistics.npz',**refinement_state)
    labels=cache['labels'];dev,hold=split_indices(labels);scores={split:{name:metric(labels,values,idx) for name,values in predictions.items()} for split,idx in [('development',dev),('confirmation_exploratory',hold),('full',np.arange(len(labels)))]}
    result={'group':group,'category':category,'checkpoint':str(checkpoint) if checkpoint else 'original','quantiles_recalibrated':recalibrate_maps,'scores':scores,'normal_fit_only':True,'fixed_recipes_and_fusion_weights':True,'teacher_normalization':'original frozen mu/sigma','test_selection_warning':'Existing LOCO test data were exposed by earlier experiments; results remain exploratory.'}
    save_json(output/'results.json',result);np.savez_compressed(output/'predictions.npz',paths=cache['paths'],labels=labels,development=dev,confirmation=hold,**predictions)
    LOG.info('EVAL %s/%s full=%s',group,category,scores['full'])
    del model,cache
    if args.device=='cuda':torch.cuda.empty_cache()


def write_summary(args):
    groups={}
    for group in sorted((args.output/'evaluations').iterdir()):
        rows={c:json.loads((group/c/'results.json').read_text()) for c in args.categories if (group/c/'results.json').exists()}
        if len(rows)!=len(args.categories):continue
        means={split:{method:{metric:float(np.mean([r['scores'][split][method][metric] for r in rows.values()])) for metric in ['image','structural','logical']} for method in ['efficientad','original_puad','compact_v2','fixed_current']} for split in ['development','confirmation_exploratory','full']}
        groups[group.name]={'categories':rows,'means':means}
    baseline=groups['baseline_recalibrated'];base=baseline['means']['development']['fixed_current']
    selection={'group':'baseline_recalibrated','development_balanced_gain':0.,'rule':'Choose one setting/checkpoint globally across all five categories using development mean(image,structural,logical) gain, with no category image/subtype decline >0.5pp vs recalibrated step0. Identity fallback. Full/reserved scores are not used.'}
    for group,row in groups.items():
        if group.startswith('baseline'):continue
        valid=all(row['categories'][c]['scores']['development']['fixed_current'][k]>=baseline['categories'][c]['scores']['development']['fixed_current'][k]-.005-1e-12 for c in args.categories for k in ['image','structural','logical'])
        gain=float(np.mean([row['means']['development']['fixed_current'][k]-base[k] for k in base]))
        if valid and gain>selection['development_balanced_gain']:selection.update(group=group,development_balanced_gain=gain)
    save_json(args.output/'checkpoint_selection.json',selection)
    summary={'groups':groups,'selection':selection,'complete':True,'original_models_verified_unchanged':True};save_json(args.output/'evaluation_summary.json',summary)
    lines=['# Student-only FP32 fine-tuning with Imagenette','', 'Original teacher, autoencoder and student conv1/conv2 remain frozen. Conv3/conv4 start from original checkpoints independently for both settings. No original checkpoint was overwritten.','', 'Normal LOCO images supply hard teacher-matching (q=.999) and frozen-AE matching; Imagenette supplies the first-branch output penalty. All three loss weights are one. Batch 1, Adam, weight decay1e-5, no target-image augmentation, FP32/TF32 off.','', 'All checkpoints use fixed compact_v2 and screened-v16 scoring recipes, refitted on normal training data. Fine-tuned and step0-calibrated controls recompute quantiles on normal validation data. The original-quantile control separates recalibration effects from weight updates.','', '| Setting/checkpoint | Mean image % | Mean structural % | Mean logical % |','|---|---:|---:|---:|']
    for group,row in groups.items():
        m=row['means']['full']['fixed_current'];lines.append(f"| {group} | {100*m['image']:.4f} | {100*m['structural']:.4f} | {100*m['logical']:.4f} |")
    chosen=groups[selection['group']];lines+=['',f"Development-selected global checkpoint: **{selection['group']}**. Selection rule: {selection['rule']}",'', '| Category | Original-quantile image % | Step0 recalibrated image % | Selected image % | Selected structural % | Selected logical % |','|---|---:|---:|---:|---:|---:|']
    for c in args.categories:
        original=groups['baseline_original']['categories'][c]['scores']['full']['fixed_current'];control=baseline['categories'][c]['scores']['full']['fixed_current'];m=chosen['categories'][c]['scores']['full']['fixed_current'];lines.append(f"| {c} | {100*original['image']:.4f} | {100*control['image']:.4f} | {100*m['image']:.4f} | {100*m['structural']:.4f} | {100*m['logical']:.4f} |")
    lines+=['','These are exploratory results on repeatedly exposed data, including a previously evaluation-screened scoring recipe. Development selects the global checkpoint; this run does not select from reserved/full metrics. No independent generalization claim is justified. No architecture or inference-parameter overhead is introduced by student fine-tuning.','', 'Each checkpoint stores student.pt only and depends on the original frozen teacher/AE/normalization files. Each evaluation stores recalibrated quantiles, refreshed features, fitted scoring statistics and per-image predictions. See config.json and source_hashes_before/after.json for provenance.']
    with (args.output/'REPORT.md').open('x') as f:f.write('\n'.join(lines)+'\n')
    LOG.info('FINAL selection=%s means=%s',selection,{k:v['means']['full']['fixed_current'] for k,v in groups.items()})


def main():
    args=parser().parse_args();files,n_aux,classes=preflight(args)
    if args.dry_run:
        print(json.dumps({'output':str(args.output),'imagenette':str(args.imagenette),'auxiliary_images':n_aux,'classes':len(classes),'categories':args.categories,'variants':{k:VARIANTS[k] for k in args.variants},'steps':args.steps,'original_files_protected':len(files),'training_started':False},indent=2));return
    if args.device=='cuda' and not torch.cuda.is_available():raise RuntimeError('CUDA requested but not accessible')
    args.output.mkdir(parents=True,exist_ok=False)
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[logging.StreamHandler(),logging.FileHandler(args.output/'run.log',mode='x')])
    torch.set_num_threads(4);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    before=hashes(files);save_json(args.output/'source_hashes_before.json',before)
    config={k:str(v) if isinstance(v,Path) else v for k,v in vars(args).items()};config.update(auxiliary_images=n_aux,auxiliary_classes=classes,torch_version=torch.__version__,script_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),gpu=torch.cuda.get_device_name() if args.device=='cuda' else None,loss='hard(q=.999)+Imagenette(first branch squared output)+frozen AE matching',no_additional_inference_parameters=True)
    save_json(args.output/'config.json',config);status='failed'
    try:
        with threadpool_limits(limits=4):
            for variant in args.variants:
                for category in args.categories:train_category(args,category,variant)
            if not args.skip_evaluation:
                # All training finishes before the first test metric is inspected.
                for category in args.categories:
                    evaluate_one(args,category,'baseline_original',recalibrate_maps=False)
                    evaluate_one(args,category,'baseline_recalibrated')
                for variant in args.variants:
                    for step in sorted({s for s in [250,500,1000,args.steps] if 0<s<=args.steps}):
                        for category in args.categories:evaluate_one(args,category,f'{variant}_{step:06d}',args.output/variant/category/'checkpoints'/f'{step:06d}'/'student.pt')
            after=hashes(files);assert after==before,'ORIGINAL SOURCE HASH MISMATCH';save_json(args.output/'source_hashes_after.json',after)
            if not args.skip_evaluation:write_summary(args)
        status='complete';LOG.info('COMPLETE: original model hashes unchanged; outputs %s',args.output)
    finally:
        after=hashes(files)
        if not (args.output/'source_hashes_after.json').exists():save_json(args.output/'source_hashes_after.json',after)
        save_json(args.output/'status.json',{'status':status,'original_hashes_unchanged':after==before})
        if after!=before:raise RuntimeError('Original source checkpoints changed')

if __name__=='__main__':main()
