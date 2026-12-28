"""Optional CPU experiment: LTR CNN–CTC on frozen human HITL line references.
Architecture adapted from Serto hybrid at af85f84b09ff20d2e4d43ed21f08b510d47f9a80.
No upstream weights, source pixels or alphabet copied. No corpus writes.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import random
import re
import unicodedata as U

import numpy as np
from PIL import Image
import torch
from torch import nn

SPLIT = {'III/195':'train', 'III/196':'train', 'III/197':'train',
         'IV/149':'dev', 'V/150':'test'}
RESERVED = {'II/134', 'III/134'}


def normalize(s):
    return ' '.join(U.normalize('NFC', s).split())


def base(s):
    return normalize(''.join(c for c in normalize(s) if not U.category(c).startswith('M')))


def letters(s):
    return ''.join(c for c in normalize(s) if U.category(c).startswith('L'))


def minimum_frames(s):
    return len(s) + sum(a == b for a,b in zip(s,s[1:]))


def prep(im, height=48):
    im = im.convert('L')
    if im.width < 2 or im.height < 2: raise ValueError('invalid crop size')
    gray = np.asarray(im, dtype=np.float32)
    bg = float(np.percentile(gray, 90))
    if bg - float(gray.min()) < 4: raise ValueError('no visible ink')
    scale = max(32., bg - float(np.percentile(gray, 2)))
    ink = np.clip((bg-gray)/scale, 0, 1)
    width = max(2, round(im.width * height / im.height))
    resized = Image.fromarray(ink).resize((width,height), Image.Resampling.BILINEAR)
    return torch.from_numpy(np.array(resized, dtype=np.float32))[None,None]


def augment(x, rng):
    """Preserve all source ink: horizontal compression + zero padding, no wrap."""
    w=x.shape[-1]
    nw=max(2,round(w*rng.uniform(.94,1.0)))
    left=rng.randint(0,w-nw)
    z=nn.functional.interpolate(x,size=(x.shape[-2],nw),mode='bilinear',align_corners=False)
    z=nn.functional.pad(z,(left,w-nw-left))
    return (z*rng.uniform(.85,1.15)+rng.uniform(0,.06)).clamp(0,1)


def align(z, text, vocab):
    """CTC Viterbi path and exact sequence likelihood; frame spans, not glyph boxes."""
    if z.ndim!=2 or len(z)==0 or z.shape[1]!=len(vocab)+1:
        raise ValueError('invalid CTC emission shape')
    if not torch.isfinite(z).all(): raise ValueError('nonfinite emissions')
    if any(c not in vocab for c in text) or len(z)<minimum_frames(text):
        raise ValueError('unsupported or infeasible alignment')
    labels=[0]
    for c in text: labels.extend((vocab.index(c)+1,0))
    labels=np.array(labels,dtype=np.int64)
    emissions=z.detach().cpu().double().numpy()
    T,S=len(z),len(labels)
    scores=np.full(S,-np.inf)
    scores[0]=emissions[0,0]
    if S>1: scores[1]=emissions[0,labels[1]]
    back=np.zeros((T,S),dtype=np.int8)
    skip=np.zeros(S,dtype=bool)
    skip[2:]=(labels[2:]!=0)&(labels[2:]!=labels[:-2])
    for t in range(1,T):
        step=np.full(S,-np.inf); step[1:]=scores[:-1]
        jump=np.full(S,-np.inf); jump[2:]=scores[:-2]; jump[~skip]=-np.inf
        opts=np.stack((scores,step,jump))
        best=opts.argmax(axis=0)
        back[t]=best
        scores=opts[best,np.arange(S)]+emissions[t,labels]
    state=S-1
    if S>1 and scores[S-2]>scores[state]: state=S-2
    score=float(scores[state])
    if not math.isfinite(score): raise ValueError('no alignment path')
    path=[state]
    for t in range(T-1,0,-1):
        state-=int(back[t,state]); path.append(state)
    path.reverse()
    spans=[]
    for i,c in enumerate(text):
        hits=[t for t,v in enumerate(path) if v==2*i+1]
        if not hits: raise ValueError('missing symbol in Viterbi path')
        spans.append({'symbol':c,'start':hits[0],'end':hits[-1]+1})
    exact=float(-loss_for(z[:,None,:].detach().cpu().double(),text,vocab))
    return {'spans':spans,'viterbi_log_score':score,'log_likelihood':exact}


def native_anchor(start,end,frames,bbox):
    """Approximate proportional frame interval within the original line rectangle."""
    x,y,w,h=bbox
    if not 0<=start<end<=frames or min(w,h,frames)<=0 or min(x,y)<0:
        raise ValueError('invalid frame interval or rectangle')
    left=start*w//frames; right=(end*w+frames-1)//frames
    return [x+left,y,right-left,h]


class Model(nn.Module):
    def __init__(self, n, nb):
        super().__init__()
        layers=[]; prev=1
        for i,c in enumerate((16,24,40,48)):
            layers.extend([nn.Conv2d(prev,c,3,padding=1),nn.BatchNorm2d(c),nn.ReLU(),
                           nn.MaxPool2d(2 if i==0 else (2,1))]); prev=c
        self.cnn=nn.Sequential(*layers)
        self.seq=nn.Sequential(nn.Conv1d(96,96,7,padding=3),nn.ReLU(),
                               nn.Conv1d(96,96,7,padding=3),nn.ReLU())
        self.full=nn.Conv1d(96,n+1,1); self.base=nn.Conv1d(96,nb+1,1)

    def forward(self,x):
        # Pool height only to two bins, retain true time dimension. No pad/flip.
        z=self.cnn(x)
        z=nn.functional.adaptive_avg_pool2d(z,(2,z.shape[-1]))
        h=self.seq(z.flatten(1,2))
        return tuple(f(h).log_softmax(1).permute(2,0,1) for f in (self.full,self.base))


def loss_for(z,s,vocab):
    if any(c not in vocab for c in s): raise ValueError('unsupported target symbol')
    if len(z)<minimum_frames(s): raise ValueError('insufficient CTC frames including repeats')
    y=torch.tensor([vocab.index(c)+1 for c in s],dtype=torch.long)
    return nn.functional.ctc_loss(z,y,torch.tensor([len(z)]),torch.tensor([len(y)]),
                                  reduction='sum',zero_infinity=False)


def greedy(z,vocab):
    a=z.argmax(-1).tolist()
    return normalize(''.join(vocab[c-1] for i,c in enumerate(a) if c and (i==0 or c!=a[i-1])))


def beam(z,vocab,width=8,k=5):
    neg=float('-inf'); states={(): (0.,neg)}
    for frame in z.detach().cpu().numpy():
        nxt=defaultdict(lambda:[neg,neg])
        for p,(b,n) in states.items():
            total=np.logaddexp(b,n)
            nxt[p][0]=np.logaddexp(nxt[p][0],total+frame[0])
            for c in np.argsort(frame)[-min(len(frame),8):]:
                c=int(c)
                if c==0: continue
                q=p+(c,)
                if p and p[-1]==c:
                    nxt[p][1]=np.logaddexp(nxt[p][1],n+frame[c])
                    nxt[q][1]=np.logaddexp(nxt[q][1],b+frame[c])
                else: nxt[q][1]=np.logaddexp(nxt[q][1],total+frame[c])
        states=dict(sorted((x for x in nxt.items() if np.isfinite(np.logaddexp(*x[1]))),
                           key=lambda x:np.logaddexp(*x[1]),reverse=True)[:width])
    out=[]; seen=set()
    for p,s in states.items():
        t=normalize(''.join(vocab[c-1] for c in p))
        if t not in seen:
            seen.add(t); out.append({'text':t,'log_score':float(np.logaddexp(*s))})
        if len(out)==k: break
    return out


def split_rows(rows, assignments):
    groups=defaultdict(list); ids=set()
    if set(assignments)&RESERVED: raise ValueError('reserved benchmark page')
    if set(assignments)!=set(r['source'] for r in rows): raise ValueError('page split mismatch')
    for r in rows:
        if (r['id'] in ids or r['scope']!='human_reviewed_full_line' or
            r['approval']!='user_review_submitted' or not normalize(r['reading'])):
            raise ValueError('duplicate or ineligible reference')
        ids.add(r['id']); group=assignments[r['source']]
        if group not in ('train','dev','test'): raise ValueError('invalid split')
        groups[group].append(r)
    return dict(groups)


def distance(a,b):
    p=list(range(len(b)+1))
    for i,x in enumerate(a,1):
        q=[i]
        for j,y in enumerate(b,1): q.append(min(p[j]+1,q[-1]+1,p[j-1]+(x!=y)))
        p=q
    return p[-1]


def metrics(ref, hyp):
    if len(ref)!=len(hyp): raise ValueError('line correspondence mismatch')
    out={}
    for name,fn in [('full',normalize),('base',base),('letters',letters)]:
        a=list(map(fn,ref)); b=list(map(fn,hyp))
        n=sum(map(len,a)); e=sum(distance(x,y) for x,y in zip(a,b))
        nw=sum(len(x.split()) for x in a); ew=sum(distance(x.split(),y.split()) for x,y in zip(a,b))
        out[name]={'errors':e,'chars':n,'CER':e/n if n else None,
                   'word_errors':ew if name!='letters' else None,'words':nw if name!='letters' else None,
                   'WER':ew/nw if nw and name!='letters' else None}
    return out


def digest(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load_samples(repo, assets, target=None):
    from .hitl_atlas import merge_extensions
    doc=merge_extensions((repo/'docs/monomakh-icl-approved-atlas.json').read_bytes(),repo/'docs/hitl',target=target)
    rows=[r for r in doc['examples'] if r['scope']=='human_reviewed_full_line' and r['source'] in SPLIT]
    groups=split_rows(rows,SPLIT); out={}; images={}
    for split,rs in groups.items():
        out[split]=[]
        for r in sorted(rs,key=lambda r:(r['source'],r['bbox_xywh'][1],r['id'])):
            src=doc['sources'][r['source']]; p=assets/src['path']
            if r['source'] not in images:
                if digest(p)!=src['sha256']: raise ValueError('image digest mismatch: '+str(p))
                with Image.open(p) as im: images[r['source']]=im.copy()
                if images[r['source']].size!=(src['width'],src['height']): raise ValueError('image dimension mismatch')
            x,y,w,h=r['bbox_xywh']; im=images[r['source']].crop((x,y,x+w,y+h))
            out[split].append((r,prep(im),normalize(r['reading'])))
    return out,doc['hitl']


def train(groups, epochs=20, seed=47, augmentation=False):
    torch.set_num_threads(2); torch.manual_seed(seed); random.seed(seed)
    tr=list(groups['train']); dev=groups['dev']; rng=random.Random(seed+1)
    v=''.join(sorted(set(''.join(s for _,_,s in tr))))
    bv=''.join(sorted(set(''.join(base(s) for _,_,s in tr))))
    model=Model(len(v),len(bv)); opt=torch.optim.AdamW(model.parameters(),lr=.001)
    def predict(items, beams=False):
        model.eval(); rows=[]
        with torch.inference_mode():
            for r,x,s in items:
                z,b=model(x); full=greedy(z[:,0],v); basal=greedy(b[:,0],bv)
                row={'id':r['id'],'source':r['source'],'bbox_xywh':r.get('bbox_xywh'),
                     'reference':s,'full':full,'base':basal,
                     'oov':sorted(set(s)-set(v))}
                if beams:
                    row['full_candidates']=beam(z[:,0],v)
                    row['base_candidates']=beam(b[:,0],bv)
                    for key,em,alphabet in [('full_candidates',z[:,0],v),('base_candidates',b[:,0],bv)]:
                        for c in row[key]:
                            # Candidate-only alignment, never force-align test reference.
                            if any(ch not in alphabet for ch in c['text']) or minimum_frames(c['text'])>len(em):
                                c['alignment_status']='normalized_candidate_not_alignable'
                                continue
                            a=align(em,c['text'],alphabet)
                            for span in a['spans']:
                                if r.get('bbox_xywh'):
                                    span['approximate_bbox_xywh']=native_anchor(span['start'],span['end'],len(em),r['bbox_xywh'])
                            c['alignment']=a
                rows.append(row)
        return rows
    def scores(rs):
        return metrics([r['reference'] for r in rs],[r['full'] for r in rs])
    hist=[]; best=None; best_state=None; best_ep=None
    for ep in range(1,epochs+1):
        model.train(); random.shuffle(tr); ls=[]
        for _,x,s in tr:
            z,b=model(augment(x,rng) if augmentation else x)
            l=loss_for(z,s,v)/max(1,len(s))+.35*loss_for(b,base(s),bv)/max(1,len(base(s)))
            if not torch.isfinite(l): raise ValueError('nonfinite loss')
            opt.zero_grad(); l.backward(); nn.utils.clip_grad_norm_(model.parameters(),5); opt.step(); ls.append(float(l.detach()))
        ds=scores(predict(dev)); rec={'epoch':ep,'loss':sum(ls)/len(ls),'dev':ds}
        hist.append(rec); print(json.dumps(rec,ensure_ascii=False),flush=True)
        key=(ds['full']['CER'],ds['full']['WER'])
        if best is None or key<best:
            best=key; best_ep=ep; best_state={k:t.detach().clone() for k,t in model.state_dict().items()}
    model.load_state_dict(best_state)
    output={}
    for name,items in groups.items():
        rs=predict(items,beams=name=='test')
        output[name]={'lines':rs,'full_head':scores(rs),
                      'base_head':metrics([base(r['reference']) for r in rs],[r['base'] for r in rs])}
    return model,{'vocab':v,'base_vocab':bv,'best_epoch':best_ep,'history':hist,'splits':output,
                  'parameters':sum(p.numel() for p in model.parameters()),'seed':seed,'augmentation':augmentation}


def validate_target(target):
    """Only explicit image geometry: reject references, labels and known splits."""
    keys={'schema','source','asset_commit','image_path','image_sha256','width','height','lines'}
    if not isinstance(target,dict) or set(target)!=keys or target['schema']!='franko-ctc-image-only-target-v1':
        raise ValueError('invalid image-only target schema')
    match=re.fullmatch(r'(I|II|III|IV|V)/([1-9][0-9]*)',target['source'])
    if not match or target['source'] in SPLIT or target['source'] in RESERVED:
        raise ValueError('invalid or previously reserved target')
    vol=('I','II','III','IV','V').index(match[1])+1
    if target['image_path']!=f'vol{vol}/page-{int(match[2]):05d}.jpg':
        raise ValueError('target path mismatch')
    if not re.fullmatch(r'[0-9a-f]{40}',target['asset_commit']) or not re.fullmatch(r'[0-9a-f]{64}',target['image_sha256']):
        raise ValueError('invalid source digest')
    w,h=target['width'],target['height']
    if any(type(n) is not int or n<=0 for n in (w,h)): raise ValueError('invalid dimensions')
    if not isinstance(target['lines'],list) or not target['lines']: raise ValueError('no target lines')
    seen=set()
    for row in target['lines']:
        if not isinstance(row,dict) or set(row)!={'id','bbox_xywh'} or not re.fullmatch(r'[a-zA-Z0-9_-]+',row['id']) or row['id'] in seen:
            raise ValueError('invalid or duplicate line ID or unexpected label')
        seen.add(row['id'])
        box=row['bbox_xywh']
        if not isinstance(box,list) or len(box)!=4 or any(type(n) is not int for n in box):
            raise ValueError('invalid rectangle')
        x,y,bw,bh=box
        if min(x,y)<0 or min(bw,bh)<=0 or x+bw>w or y+bh>h:
            raise ValueError('rectangle outside target image')
    return target


def image_only_prediction(model,x,v,bv,r):
    model.eval()
    with torch.inference_mode():
        z,b=model(x)
        row={'id':r['id'],'bbox_xywh':r['bbox_xywh'],'status':'ocr_unchecked',
             'full':greedy(z[:,0],v),'base':greedy(b[:,0],bv)}
        for key,em,alphabet in [('full_candidates',z[:,0],v),('base_candidates',b[:,0],bv)]:
            row[key]=beam(em,alphabet)
            for c in row[key]:
                if any(ch not in alphabet for ch in c['text']) or minimum_frames(c['text'])>len(em):
                    c['alignment_status']='normalized_candidate_not_alignable'
                    continue
                a=align(em,c['text'],alphabet)
                for span in a['spans']:
                    span['approximate_bbox_xywh']=native_anchor(span['start'],span['end'],len(em),r['bbox_xywh'])
                c['alignment']=a
    return row


def predict_target(model,report,target,assets):
    validate_target(target)
    p=assets/target['image_path']
    if digest(p)!=target['image_sha256']: raise ValueError('target image digest mismatch')
    with Image.open(p) as im:
        if im.size!=(target['width'],target['height']): raise ValueError('target dimension mismatch')
        rows=[]
        for r in target['lines']:
            x,y,w,h=r['bbox_xywh']
            rows.append(image_only_prediction(model,prep(im.crop((x,y,x+w,y+h))),
                                              report['vocab'],report['base_vocab'],r))
    return {'schema':'franko-ctc-image-only-evidence-v1','target':target,
            'checkpoint_sha256':report['checkpoint_sha256'],'atlas_chain':report['atlas_chain'],
            'best_epoch':report['best_epoch'],'augmentation':report['augmentation'],
            'scope':'advisory image-only proposals, no reference or prior OCR read; approximate geometry',
            'lines':rows}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path,default=Path('.'))
    p.add_argument('--assets',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--epochs',type=int,default=20)
    p.add_argument('--augment',action='store_true')
    p.add_argument('--target',type=Path,help='optional image-only target manifest');a=p.parse_args()
    if a.epochs<1: p.error('epochs must be positive')
    target=validate_target(json.loads(a.target.read_text())) if a.target else None
    groups,chain=load_samples(a.repo,a.assets,target=target['source'] if target else None)
    if a.output.exists(): p.error('output already exists')
    a.output.mkdir(parents=True)
    print('HITL split', {k:len(v) for k,v in groups.items()},flush=True)
    model,report=train(groups,a.epochs,augmentation=a.augment)
    ck=a.output/'model.pt';torch.save({'model':model.state_dict(),'vocab':report['vocab'],'base_vocab':report['base_vocab']},ck)
    report.update(atlas_chain=chain,assignment=SPLIT,checkpoint_sha256=digest(ck),
                  scope='retrospective user-reviewed partial pages; estimated boxes; no corpus promotion',
                  preprocessing='NFC whitespace collapse; grayscale aspect-preserving 48px; exact estimated bbox')
    (a.output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    if target is not None:
        evidence=predict_target(model,report,target,a.assets)
        (a.output/'target-evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
        print(json.dumps({'target_evidence':[{k:r[k] for k in ('id','full','base')} for r in evidence['lines']]},ensure_ascii=False),flush=True)
    print(json.dumps({k:v['full_head'] for k,v in report['splits'].items()}),flush=True)
    print(json.dumps({'best_epoch':report['best_epoch'],'parameters':report['parameters'],'augmentation':report['augmentation'],'base_heads':{k:v['base_head'] for k,v in report['splits'].items()}},ensure_ascii=False),flush=True)


if __name__=='__main__': main()
