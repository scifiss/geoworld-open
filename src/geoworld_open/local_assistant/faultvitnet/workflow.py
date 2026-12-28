"""Kerry notebook compatibility: raw [inline, CDP, time], network [time, CDP, inline]."""
from __future__ import annotations
import hashlib
import itertools
import json
import math
import pickle
import shutil
import types
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

PATCH = 96
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Survey(Strict):
    n1: int = Field(626, ge=2, le=20000)
    n2: int = Field(601, ge=2, le=20000)
    n3: int = Field(128, ge=2, le=20000)
    byte_order: Literal["little", "big"] = "little"
    @property
    def shape(self): return (self.n3, self.n2, self.n1)
    @property
    def dtype(self): return np.dtype("<f4" if self.byte_order == "little" else ">f4")

class Options(Strict):
    # s1,s2,s3 refer to upstream patch3d's raw axes (inline, CDP, time).
    s1: int = Field(40, ge=1, le=96)
    s2: int = Field(40, ge=1, le=96)
    s3: int = Field(40, ge=1, le=96)
    batch_size: int = Field(1, ge=1, le=4)
    device: Literal["auto", "cpu", "cuda", "mps"] = "auto"
    threshold: float = Field(0.5, ge=0, le=1)
    @property
    def strides(self): return (self.s1, self.s2, self.s3)

class View(Strict):
    ids: tuple[int,int,int] = (300,40,300)
    bounds: tuple[float,float,float,float,float,float] = (100,700,540,668,0,2.5)
    amplitude: tuple[float,float] = (-1,1)
    seismic_cmap: Literal["gray","seismic","RdBu_r","Greys"] = "gray"
    fault_cmap: Literal["Reds","hot","magma","viridis"] = "Reds"
    interpolation: Literal["bicubic","nearest","bilinear"] = "bicubic"
    @model_validator(mode="after")
    def ordered(self):
        if any(i<0 for i in self.ids): raise ValueError("Slice indices must be nonnegative")
        if any(self.bounds[j]>=self.bounds[j+1] for j in (0,2,4)): raise ValueError("Bounds must increase")
        if self.amplitude[0]>=self.amplitude[1]: raise ValueError("Amplitude limits must increase")
        return self
    def check(self, survey):
        if any(i>=n for i,n in zip(self.ids,(survey.n2,survey.n3,survey.n1))):
            raise ValueError("Slice indices must be within (CDP, inline, time) dimensions")
        return self

class FaultPlan(Strict):
    action: Literal["preview","predict","visualize","answer"]
    options: Options
    view: View
    message: str = Field("",max_length=2000)

def parse_request(client, prompt, survey, options, view, has_prediction):
    context = dict(survey=survey.model_dump(),options=options.model_dump(),view=view.model_dump(),
                   has_prediction=has_prediction)
    instruction = """Return one JSON FaultPlan, retaining all unmentioned values from context.
You can preview input, predict with the supplied trained FaultViTNet, visualize an existing prediction (without rerunning), or answer/clarify. Never output code or paths. Patch size fixed 96^3. s1/s2/s3 are strides along raw inline/CDP/time, not n1/n2/n3 dimension order. For a single stride use all three. ids are ZERO-BASED (CDP, inline, time), bounds are (CDP min/max, inline min/max, seconds min/max). Use predict for applying the network; visualize for viewing previously predicted probabilities. Never invent a geological interpretation or claim a result before execution. Data/checkpoint paths are chosen in UI, not by the LLM. Do not alter survey dimensions. Input is raw unnormalized seismic. Probability maps are not calibrated confidence. Only supported options; clarify unsupported operations with answer."""
    messages=[{"role":"system","content":instruction},{"role":"user","content":json.dumps(context)+"\nRequest: "+prompt}]
    plan=FaultPlan.model_validate_json(client.chat(messages,schema=FaultPlan.model_json_schema()))
    plan.view.check(survey)
    return plan

def checked_raw(path, survey):
    p=Path(path).expanduser().resolve(strict=True)
    if not p.is_file(): raise ValueError("Seismic path is not a file")
    expected=math.prod(survey.shape)*4
    if p.stat().st_size!=expected:
        raise ValueError(f"Wrong file size: {p.stat().st_size:,} bytes; expected {expected:,} bytes for {survey.shape} float32 samples")
    return p, np.memmap(p,mode="r",dtype=survey.dtype,shape=survey.shape,order="C")

def file_id(p):
    p=Path(p).expanduser().resolve(strict=True)
    s=p.stat()
    return {"path":str(p),"size":s.st_size,"mtime_ns":s.st_mtime_ns}

def sha256(p):
    h=hashlib.sha256()
    with open(p,"rb") as f:
        for b in iter(lambda:f.read(2**20),b""): h.update(b)
    return h.hexdigest()

def starts(n,p,s):
    # Upstream zero-padding to next full patch boundary; extend small volumes safely.
    return range(0, max(0,math.ceil((n-p)/s))*s+1,s)

def patch_positions(shape,strides,p=PATCH):
    return itertools.product(*(starts(n,p,s) for n,s in zip(shape,strides)))

def patch_count(shape,strides,p=PATCH):
    return math.prod(len(starts(n,p,s)) for n,s in zip(shape,strides))

def extract_patch(raw,pos,p=PATCH):
    slices=tuple(slice(i,min(i+p,n)) for i,n in zip(pos,raw.shape))
    sub=raw[slices]
    patch=np.zeros((p,p,p),np.float32)
    patch[tuple(slice(0,n) for n in sub.shape)]=sub
    if not np.isfinite(patch).all(): raise ValueError("Non-finite seismic amplitude in input")
    # patch3d flattens Fortran-order; notebook reshapes in C-order.
    return np.ascontiguousarray(patch.transpose(2,1,0)),slices,sub.shape

def stream_predict(raw, infer, output, strides, batch_size=1, progress=None, p=PATCH):
    """infer: numpy [B,1,time,CDP,inline] -> same shape, sigmoid probability."""
    output=Path(output)
    accum=np.memmap(output,mode="w+",dtype="<f4",shape=raw.shape)
    count_path=output.with_suffix(".counts.tmp")
    counts=np.memmap(count_path,mode="w+",dtype="<u4",shape=raw.shape)
    accum[:]=0; counts[:]=0
    total=patch_count(raw.shape,strides,p)
    positions=iter(patch_positions(raw.shape,strides,p)); done=0
    try:
        while True:
            group=list(itertools.islice(positions,batch_size))
            if not group: break
            batch=[extract_patch(raw,pos,p) for pos in group]
            x=np.stack([a[0] for a in batch])[:,None]
            y=np.asarray(infer(x),dtype=np.float32)
            if y.shape!=x.shape or not np.isfinite(y).all() or y.min()<0 or y.max()>1:
                raise ValueError("FaultViTNet must return finite sigmoid probabilities of shape [B,1,96,96,96].")
            for k,(_,slices,shape) in enumerate(batch):
                pred=y[k,0].transpose(2,1,0)
                accum[slices]+=pred[tuple(slice(0,n) for n in shape)]
                counts[slices]+=1
            done+=len(group)
            if progress: progress(done,total)
        for i in range(raw.shape[0]):
            if (counts[i]==0).any(): raise RuntimeError("Patch coverage incomplete")
            accum[i]/=counts[i]
        accum.flush()
    finally:
        del counts
        count_path.unlink(missing_ok=True)
    return accum

def new_model():
    from .MyViTUNET import MyViTUnet
    return MyViTUnet(in_channels=1,out_channels=1,img_size=(96,96,96),
        feature_size=16,num_heads=4,hidden_size=512,dropout_rate=.1,
        depths=[3,3,3],dims=[32,64,512])

class CheckpointTrustRequired(ValueError):
    """Full-model deserialization was not authorized for this file."""


def inspect_checkpoint(path):
    """Non-executing inspection of modern torch.save archive metadata."""
    p=Path(path).expanduser().resolve(strict=True)
    if not p.is_file(): raise ValueError("Checkpoint path is not a file")
    import torch
    try:
        globals_=torch.serialization.get_unsafe_globals_in_checkpoint(p)
    except Exception:
        return {"kind":"unknown","globals":[]}
    kind=("full_model" if any(g.rsplit(".",1)[-1].lower()=="myvitunet" for g in globals_)
          else "needs_review" if globals_ else "tensor_candidate")
    return {"kind":kind,"globals":globals_}


def load_model(path, device, trusted=False):
    import torch
    p=Path(path).expanduser().resolve(strict=True)
    if not p.is_file(): raise ValueError("Checkpoint path is not a file")
    if device=="auto": device="cuda" if torch.cuda.is_available() else "cpu"
    if device=="cuda" and not torch.cuda.is_available(): raise ValueError("CUDA unavailable; choose CPU")
    if device=="mps" and not torch.backends.mps.is_available(): raise ValueError("MPS unavailable; choose CPU")
    # Import architecture only after validating that MONAI can run in this environment.
    try:
        from . import MyViTUNET as original
    except AttributeError as exc:
        if "torch.jit" in str(exc) and "interface" in str(exc):
            raise RuntimeError("PyTorch/MONAI incompatibility: install torch==2.8.0 and monai==1.6.2, then restart GeoWorld.") from exc
        raise
    try:
        loaded=torch.load(p,map_location="cpu",weights_only=True)
        checkpoint_format="weights_only"
    except Exception as safe_exc:
        if not trusted:
            raise CheckpointTrustRequired(
                "The checkpoint could not be loaded as tensors only. The original Kerry MyViTUNET.pth is a "
                "full-model pickle. If this is your verified original checkpoint, enable the full-model trust "
                "checkbox in Section 1 and prepare the prediction again. Otherwise obtain a trusted state_dict. "
                f"PyTorch details: {safe_exc}") from safe_exc
        # Full pickle is inherently executable. Only explicit user trust permits this.
        class CompatUnpickler(pickle.Unpickler):
            def find_class(self,module,name):
                if (module=="__main__" or module.rsplit(".",1)[-1].lower()=="myvitunet") and hasattr(original,name):
                    return getattr(original,name)
                return super().find_class(module,name)
        compat=types.ModuleType("faultvitnet_compat_pickle")
        for name in ("load","loads","dump","dumps","Pickler"): setattr(compat,name,getattr(pickle,name))
        compat.Unpickler=CompatUnpickler
        try:
            loaded=torch.load(p,map_location="cpu",weights_only=False,pickle_module=compat)
        except Exception as exc:
            raise ValueError(f"Trusted full-model loading failed ({type(exc).__name__}): {exc}. "
                             "Confirm this is the original FaultViTNet checkpoint and use the tested PyTorch/MONAI versions.") from exc
        checkpoint_format="trusted_pickle"
    # Normalize every supported container to an exact state_dict, then use the
    # bundled architecture. This avoids relying on stale serialized module attributes.
    if isinstance(loaded,dict):
        for key in ("state_dict","model_state_dict","model","net","network"):
            if isinstance(loaded.get(key),(dict,torch.nn.Module)):
                loaded=loaded[key]; break
    if isinstance(loaded,torch.nn.DataParallel): loaded=loaded.module
    if isinstance(loaded,original.MyViTUnet):
        loaded=loaded.state_dict()
        checkpoint_format="trusted_full_model"
    if not isinstance(loaded,dict) or not loaded or not all(isinstance(k,str) and isinstance(v,torch.Tensor) for k,v in loaded.items()):
        raise ValueError("Checkpoint is not a FaultViTNet model or tensor state_dict")
    if all(k.startswith("module.") for k in loaded): loaded={k[7:]:v for k,v in loaded.items()}
    model=new_model()
    try:
        model.load_state_dict(loaded,strict=True)
    except RuntimeError as exc:
        raise ValueError(f"Checkpoint weights do not match the original 96³ FaultViTNet architecture. {exc}") from exc
    del loaded
    model=model.to(device=device,dtype=torch.float32).eval()
    def infer(x):
        with torch.inference_mode():
            return model(torch.from_numpy(x).to(device=device,dtype=torch.float32)).detach().float().cpu().numpy()
    infer.checkpoint_format=checkpoint_format
    return infer,device

def render_volume(raw, view, output, probability=None):
    from matplotlib.figure import Figure
    from .plot3d import plot3d
    if probability is not None and probability.shape!=raw.shape:
        raise ValueError("Seismic and probability volumes must have the same shape for comparison")
    fig=Figure(figsize=(20,7) if probability is not None else (10,7))
    def draw(a, ax, title, cmap, limits, barloc, label):
        old_axes=set(fig.axes)
        plot3d(a.transpose(2,0,1),ids=list(view.ids),bounds=list(view.bounds),
               size=10,width=4,aspect="auto",interpolation=view.interpolation,
               cmap=cmap,vmin=limits[0],vmax=limits[1],show=False,fig=fig,ax=ax,
               barloc=barloc,fontlabel=13,title=None,titlepad=45,cbar_label=label)
        panels=[a for a in fig.axes if a not in old_axes]
        # Preserve the upstream three-slice geometry; add room between panels
        # for the time/inline tick labels in the publication layout.
        main,right,bottom=panels[:3]
        from matplotlib.ticker import MaxNLocator
        for axis in (main,right,bottom):
            axis.xaxis.set_major_locator(MaxNLocator(nbins=4))
            axis.yaxis.set_major_locator(MaxNLocator(nbins=4))
        # Use a common title baseline for each complete orthogonal-slice panel.
        fig.text((main.get_position().x0+right.get_position().x1)/2,.94,title,
                 ha="center",va="center",fontsize=18,fontweight="semibold")
        p=right.get_position(); dx=.012 if probability is not None else .024
        right.set_position([p.x0+dx,p.y0,p.width-dx,p.height])
        p=bottom.get_position(); gap=.055
        bottom.set_position([p.x0,p.y0,p.width,p.height-gap])
    if probability is not None:
        left,right=fig.subplots(1,2)
        fig.subplots_adjust(left=.055,right=.865,bottom=.12,top=.81,wspace=.67)
        draw(raw,left,"Input seismic amplitude",view.seismic_cmap,view.amplitude,[.445,.15,.014,.62],"Amplitude")
        draw(probability,right,"Predicted fault probability",view.fault_cmap,(0,1),[.94,.15,.014,.62],"Probability")
    else:
        ax=fig.subplots()
        fig.subplots_adjust(left=.12,right=.80,bottom=.13,top=.81)
        draw(raw,ax,"Input seismic amplitude",view.seismic_cmap,view.amplitude,[.90,.15,.025,.62],"Amplitude")
    fig.savefig(output,dpi=180,bbox_inches="tight",facecolor="white")
    fig.clear()

def run_prediction(root, data_path, checkpoint, survey, options, view, trusted=False, progress=None):
    view.check(survey)
    path,raw=checked_raw(data_path,survey)
    ckpt=Path(checkpoint).expanduser().resolve(strict=True)
    source=file_id(path); model_source=file_id(ckpt)
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    run=root/("fault-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:8])
    run.mkdir()
    try:
        need=math.prod(survey.shape)*9
        if shutil.disk_usage(run).free<need+100*1024**2: raise ValueError(f"Insufficient disk space; require at least {need/1e9:.2f} GB plus margin.")
        infer,device=load_model(ckpt,options.device,trusted)
        prob=stream_predict(raw,infer,run/"fault_probability.dat",options.strides,options.batch_size,progress)
        mask=np.memmap(run/"fault_mask.dat",mode="w+",dtype="u1",shape=survey.shape)
        positive=0; low=1.; high=0.; total_sum=0.
        for i in range(survey.n3):
            slab=prob[i]; mask[i]=slab>=options.threshold
            positive+=int(mask[i].sum()); low=min(low,float(slab.min())); high=max(high,float(slab.max())); total_sum+=float(slab.sum(dtype=np.float64))
        mask.flush(); del mask
        render_volume(raw,view,run/"faultvitnet-interpretation.png",prob)
        del prob
        if file_id(path)!=source or file_id(ckpt)!=model_source: raise ValueError("Input file changed during inference")
        import torch, monai
        record=dict(data=source,checkpoint=model_source,checkpoint_sha256=sha256(ckpt),
                    survey=survey.model_dump(),options=options.model_dump(),view=view.model_dump(),device=device,
                    torch_version=str(torch.__version__),monai_version=monai.__version__,
                    patch_size=PATCH,patch_count=patch_count(survey.shape,options.strides),
                    raw_order="inline,CDP,time; C-order",network_order="time,CDP,inline",
                    input_normalization="none",overlap="uniform mean",checkpoint_trusted_pickle=trusted,
                    checkpoint_format=infer.checkpoint_format,
                    probability={"min":low,"max":high,"mean":total_sum/math.prod(survey.shape),"fraction_above_threshold":positive/math.prod(survey.shape)},
                    outputs={"probability":"fault_probability.dat (little-endian float32)","mask":"fault_mask.dat (uint8)","figure":"faultvitnet-interpretation.png"})
        (run/"manifest.json").write_text(json.dumps(record,indent=2),encoding="utf8")
        return run,record
    except Exception:
        shutil.rmtree(run,ignore_errors=True)
        raise

def redraw(run, data_path, survey, view):
    view.check(survey); path,raw=checked_raw(data_path,survey)
    record=json.loads((run/"manifest.json").read_text())
    if record["data"]!=file_id(path) or record["survey"]!=survey.model_dump():
        raise ValueError("Current data does not match the saved prediction; rerun inference")
    prob_path=run/"fault_probability.dat"
    if prob_path.stat().st_size!=math.prod(survey.shape)*4: raise ValueError("Probability file size mismatch")
    prob=np.memmap(prob_path,mode="r",dtype="<f4",shape=survey.shape)
    output=run/f"view-{uuid.uuid4().hex[:8]}.png"
    render_volume(raw,view,output,prob)
    output.with_suffix(".json").write_text(view.model_dump_json(indent=2),encoding="utf8")
    return output
