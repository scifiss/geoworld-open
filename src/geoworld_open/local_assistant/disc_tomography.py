"""Bounded GeoFWI + upstream DISC tomography reference adapter.

No reimplementation of DISC. The numerical operators are imported lazily from
the published disctomo package. All coordinates are x,z in metres; arrays z,x.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
from time import perf_counter
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

GEOFWI_URL = "https://github.com/aaspip/geofwi"
GEOFWI_RECORD = "https://zenodo.org/records/24061019"
DISC_NOTEBOOK = "https://github.com/ChaoDeepGeo/DISCtomo/blob/main/notebook/main_surface_passive.ipynb"
PYSEISTR_TESTED_COMMIT = "a411c11c6ba0d10d9d939763c5941321b0b13fc9"
DISC_COMMIT = "135e673abcea8d31e7d56dd231d44925e70b56ac"
GEOFWI_COMMIT = "30dc7508e8047eec60f645f7580fbc800aa234fe"
SIZES_NAME = "geofwi-size-layer-fault-salt-1-10.npy"
MODEL_EXAMPLE = "Load a 5-layer salt GeoFWI model, sample index 0, grid spacing 10 m."
DATA_EXAMPLE = "Generate DISC passive traveltimes using 5 buried sources and 40 surface receivers, seed 17."
INVERT_EXAMPLE = "Run DISC tomography with 4 outer iterations, 8 inner iterations, smoothing radius 6, initial smoothing sigma 30 cells."
FULL_EXAMPLE = 'Run DISC tomography: {"stage":"full","layer":5,"mode":"salt","indx":0,"spacing_m":10,"source_count":5,"receiver_count":40,"outer_iterations":4,"inner_iterations":8}'


class DiscConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    stage: Literal["model", "data", "invert", "full"] = "full"
    layer: int = Field(5, ge=2, le=11)
    mode: Literal["fold", "fault", "salt"] = "salt"
    indx: int = Field(0, ge=0, le=100000)
    spacing_m: float = Field(10., ge=2., le=50.)
    source_count: int = Field(5, ge=2, le=12)
    receiver_count: int = Field(40, ge=8, le=100)
    seed: int = Field(17, ge=0, le=100000)
    noise_std_s: float = Field(0., ge=0., le=.02)
    sources_xz_m: list[tuple[float,float]] | None = Field(None, min_length=2, max_length=12)
    outer_iterations: int = Field(4, ge=1, le=20)
    inner_iterations: int = Field(8, ge=1, le=20)
    smoothing_radius: int = Field(6, ge=2, le=20)
    initial_model: Literal["smooth_truth", "constant"] = "smooth_truth"
    initial_sigma_cells: float = Field(30., ge=1., le=50.)
    initial_velocity_m_s: float | None = Field(None, ge=1000., le=6500.)
    velocity_min_m_s: float | None = Field(None, ge=500., le=6500.)
    velocity_max_m_s: float | None = Field(None, ge=500., le=9000.)
    source_run: str | None = Field(None, pattern=r"^\d{8}T\d{6}-[0-9a-f]{10}$")

    @model_validator(mode="after")
    def coherent(self):
        if (self.stage=="invert" and not self.source_run) or (self.stage in ("model","full") and self.source_run):
            raise ValueError("Inversion requires a verified DISC source run; model/full stages must not supply one.")
        if self.source_count*self.receiver_count>800:
            raise ValueError("At most 800 source-receiver pairs (upstream DISC uses a dense matrix).")
        if self.sources_xz_m is not None and len(self.sources_xz_m)!=self.source_count:
            raise ValueError("source_count must match explicit sources_xz_m.")
        if (self.initial_model=="constant") != (self.initial_velocity_m_s is not None):
            raise ValueError("Constant initialization requires initial_velocity_m_s; smooth_truth does not.")
        if self.velocity_min_m_s is not None and self.velocity_max_m_s is not None and self.velocity_min_m_s>=self.velocity_max_m_s:
            raise ValueError("Velocity bounds must increase.")
        return self


def dataset_root() -> Path:
    """Source-checkout default; optional explicit administrator/user override."""
    override=os.environ.get("GEOWORLD_GEOFWI_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent/"pyproject.toml").is_file() and (parent/"src/geoworld_open").is_dir():
            return parent/"data/geofwi"
    return Path.cwd().resolve()/"data/geofwi"


def _dataset_pair(root):
    candidates=[p for p in root.rglob("geofwi.npy") if p.is_file() and not p.is_symlink()
                and p.resolve().is_relative_to(root.resolve()) and (p.parent/SIZES_NAME).is_file()
                and not (p.parent/SIZES_NAME).is_symlink()]
    if len(candidates)>1:
        raise ValueError("Multiple GeoFWI datasets found. Set GEOWORLD_GEOFWI_DATA_DIR to one dataset.")
    return candidates[0] if candidates else None


def load_geofwi(c: DiscConfig):
    root=dataset_root()
    model_path=_dataset_pair(root)
    downloaded=False
    if model_path is None:
        try:
            import geofwi
            if not callable(getattr(geofwi,"download",None)):
                raise ImportError("GeoFWI downloader is not available in this installed version.")
            root.mkdir(parents=True,exist_ok=True)
            geofwi.download(path=root,filename="geofwi.zip",extract=True,progress=True)
            downloaded=True
        except Exception as exc:
            raise RuntimeError(f"GeoFWI download failed for {root}: {exc}. See DISC_TOMOGRAPHY.md for installation or manual official archive extraction.") from exc
        model_path=_dataset_pair(root)
    if model_path is None:
        raise FileNotFoundError("Downloaded archive does not contain geofwi.npy and its category-count table.")
    sizes=np.load(model_path.parent/SIZES_NAME,allow_pickle=False)
    models=np.load(model_path,mmap_mode="r",allow_pickle=False)
    if sizes.shape!=(30,) or sizes.dtype.kind not in "iu" or np.any(sizes<=0) or models.ndim!=3 or models.shape[1:]!=(100,100) or int(sizes.sum())>len(models):
        raise ValueError("Invalid GeoFWI collection/category table: expected 30 positive category counts and (N,100,100) models.")
    cat=(c.layer-2)*3+{"fold":0,"fault":1,"salt":2}[c.mode]
    n=int(sizes[cat])
    if c.indx>=n:
        raise ValueError(f"{c.layer}-layer {c.mode} category contains {n} models; index must be in 0..{n-1}.")
    index=int(sizes[:cat].sum())+c.indx
    # Exact get_vel category semantics, with bounds checking and mmap so that
    # the 2.78 GB collection is not read into memory.
    v=np.array(models[index],dtype=np.float64,copy=True)
    if not np.isfinite(v).all() or v.min()<500 or v.max()>9000:
        raise ValueError("GeoFWI selected model is invalid or not in expected m/s units.")
    provenance={"dataset":GEOFWI_URL,"dataset_record":GEOFWI_RECORD,"geofwi_reference_commit":GEOFWI_COMMIT,
                "dataset_shape":list(models.shape),"category_count":n,"global_index":index,
                "category_index":c.indx,"layer":c.layer,"mode":c.mode,
                "dataset_file":str(model_path.relative_to(root)),
                "selected_model_sha256":hashlib.sha256(v.tobytes()).hexdigest(),
                "downloaded_in_this_run":downloaded,"cache_dir":str(root)}
    return v,provenance


def acquisition(c,v):
    nz,nx=v.shape; h=c.spacing_m
    rng=np.random.default_rng(c.seed)
    if c.sources_xz_m is None:
        xi=np.rint(np.linspace(.12*(nx-1),.88*(nx-1),c.source_count)).astype(int)
        zi=np.rint(rng.uniform(.30,.88,c.source_count)*(nz-1)).astype(int)
        sources=np.column_stack((xi,zi))*h
    else:
        sources=np.asarray(c.sources_xz_m,dtype=float)
    if not np.isfinite(sources).all() or not np.allclose(sources/h,np.rint(sources/h),atol=1e-7,rtol=0):
        raise ValueError("Source coordinates must be finite and grid-aligned (x,z metres).")
    if np.any(sources[:,0]<h) or np.any(sources[:,0]>(nx-2)*h) or np.any(sources[:,1]<h) or np.any(sources[:,1]>(nz-2)*h):
        raise ValueError("Passive sources must be buried, within the interior of the grid.")
    if len(np.unique(sources,axis=0))!=len(sources):
        raise ValueError("Duplicate source coordinates.")
    rx=np.rint(np.linspace(0,nx-1,c.receiver_count)).astype(int)*h
    if len(np.unique(rx))!=len(rx): raise ValueError("Receiver count exceeds grid sampling.")
    return sources,np.column_stack((rx,np.zeros_like(rx)))


def _backend():
    try:
        from disc.raytrace import compute_travel_times, build_ray_matrix, tomoloop
    except ImportError as exc:
        raise RuntimeError("DISC backend is unavailable. Install disctomo, pyekfmm, pyseistr, gstools as documented in DISC_TOMOGRAPHY.md; import module is disc.raytrace.") from exc
    return compute_travel_times,build_ray_matrix,tomoloop


def _trace(v,sources,receivers,h,backend):
    nz,nx=v.shape
    t,rays=backend[0](v,sources,receivers,h,h,nx,nz,1)
    times=np.asarray(t,dtype=float).reshape(-1)
    if len(rays)!=len(sources)*len(receivers) or times.shape!=(len(rays),) or not np.isfinite(times).all() or np.any(times<=0):
        raise RuntimeError("DISC FMM returned invalid first arrivals.")
    paths=[]
    for k,(x,z) in enumerate(rays):
        a=np.column_stack((x,z)).astype(float)
        src=sources[k//len(receivers)]; rec=receivers[k%len(receivers)]
        if len(a)<2 or not np.isfinite(a).all():
            raise RuntimeError(f"Invalid DISC ray {k}.")
        if np.any(a[:,0]<-.49*h) or np.any(a[:,0]>(nx-1+.49)*h) or np.any(a[:,1]<-.49*h) or np.any(a[:,1]>(nz-1+.49)*h):
            raise RuntimeError(f"DISC ray {k} exits the model grid.")
        miss=min(max(np.linalg.norm(a[0]-src),np.linalg.norm(a[-1]-rec)),
                 max(np.linalg.norm(a[-1]-src),np.linalg.norm(a[0]-rec)))
        if miss>3*h: raise RuntimeError(f"DISC ray {k} does not connect the source and receiver (endpoint error {miss:g} m).")
        paths.append((a[:,0],a[:,1]))
    return times,paths


def _pack(paths):
    points=[np.column_stack(p) for p in paths]
    return np.vstack(points),np.r_[0,np.cumsum([len(p) for p in points])].astype(np.int64)


def _unpack(state):
    pts,offset=state["ray_points_xz_m"],state["ray_offsets"]
    return [(pts[a:b,0],pts[a:b,1]) for a,b in zip(offset[:-1],offset[1:])]


def _rmse(a,b):
    return float(np.sqrt(np.mean((np.asarray(a)-np.asarray(b))**2)))


def _plot(path, state, c, stage, history=()):
    from matplotlib.figure import Figure
    v=state["velocity_true_m_s"]; nz,nx=v.shape; h=c.spacing_m
    extent=[0,(nx-1)*h,(nz-1)*h,0]
    lo=float(v.min()); hi=float(v.max())
    if "velocity_initial_m_s" in state:
        lo=min(lo,float(state["velocity_initial_m_s"].min()),float(state["velocity_inverted_m_s"].min()))
        hi=max(hi,float(state["velocity_initial_m_s"].max()),float(state["velocity_inverted_m_s"].max()))
    if hi<=lo: hi=lo+1
    def image(fig,ax,field,title,update=False):
        bound=max(float(abs(field).max()),1) if update else None
        im=ax.imshow(field,cmap="RdBu_r" if update else "terrain",extent=extent,aspect="auto",
                     vmin=-bound if update else lo,vmax=bound if update else hi)
        ax.set(title=title,xlabel="Distance (m)",ylabel="Depth (m)")
        fig.colorbar(im,ax=ax,label="ΔVp (m/s)" if update else "Vp (m/s)",shrink=.85)
    def stations(ax):
        src,rec=state["sources_xz_m"],state["receivers_xz_m"]
        ax.plot(src[:,0],src[:,1],"r*",ms=9,label="Sources")
        ax.plot(rec[:,0],rec[:,1],"y^",mec="k",mew=.25,ms=4,label="Receivers")
        ax.legend(loc="lower right",fontsize=8)
    def rays(ax):
        for x,z in _unpack(state): ax.plot(x,z,"k-",alpha=.22,lw=.6)
    def travel(fig,ax):
        t=state["observed_s"].reshape(c.source_count,c.receiver_count)
        im=ax.imshow(t,aspect="auto",cmap="viridis",origin="upper",
                     extent=[0,(nx-1)*h,c.source_count+.5,.5])
        ax.set(title="Observed first arrivals",xlabel="Receiver distance (m)",ylabel="Source index")
        fig.colorbar(im,ax=ax,label="Time (s)",shrink=.85)
    if stage=="model":
        f=Figure(figsize=(6,5),layout="constrained"); a=f.subplots()
        image(f,a,v,f"GeoFWI: {c.layer}-layer {c.mode}, index {c.indx}")
        f.savefig(path/"disc_model.png",dpi=160)
    elif stage=="data":
        f=Figure(figsize=(14,4.5),layout="constrained"); a,b,d=f.subplots(1,3)
        image(f,a,v,"(a) True velocity model"); stations(a)
        image(f,b,v,"(b) FMM ray paths"); rays(b)
        travel(f,d)
        f.savefig(path/"disc_acquisition.png",dpi=160)
    else:
        f=Figure(figsize=(14,9),layout="constrained"); ax=f.subplots(2,3)
        a,b,d,e,g,j=ax.flat
        image(f,a,v,"(a) True velocity model"); stations(a)
        image(f,b,v,"(b) FMM ray paths"); rays(b)
        travel(f,d); d.set_title("(c) Observed first arrivals")
        image(f,e,state["velocity_initial_m_s"],"(d) Initial velocity")
        image(f,g,state["velocity_inverted_m_s"],"(e) DISC result")
        image(f,j,state["velocity_inverted_m_s"]-state["velocity_initial_m_s"],"(f) Vp update",True)
        f.savefig(path/"disc_result.png",dpi=170)
        f=Figure(figsize=(10,4),layout="constrained"); a,b=f.subplots(1,2)
        i=[x["iteration"] for x in history]
        a.plot(i,[1000*x["fmm_rmse_s"] for x in history],"o-",label="FMM residual")
        a.plot(i,[1000*x["linearized_rmse_s"] for x in history],"s--",label="Ray-matrix proxy")
        a.set(xlabel="Outer iteration",ylabel="Traveltime RMSE (ms)",title="Data misfit"); a.legend()
        b.plot(i,[x["velocity_rmse_m_s"] for x in history],"o-")
        b.set(xlabel="Outer iteration",ylabel="Velocity RMSE (m/s)",title="Synthetic truth error")
        f.savefig(path/"disc_convergence.png",dpi=160)


def execute_disc(path,c,root,verify_local):
    started=perf_counter()
    provenance={}
    if c.source_run:
        source=root/c.source_run
        if source.is_symlink() or source.resolve().parent!=root.resolve(): raise ValueError("Invalid DISC source run.")
        receipt=verify_local(source)
        if receipt.get("action")!="disc_tomography" or receipt.get("run_id")!=c.source_run:
            raise ValueError("Expected verified DISC source run.")
        prior=DiscConfig.model_validate(receipt["effective_parameters"])
        if any(getattr(prior,k)!=getattr(c,k) for k in ("layer","mode","indx","spacing_m")):
            raise ValueError("DISC continuation must preserve selected model and grid spacing.")
        if c.stage=="invert" and prior.stage not in ("data","invert","full"):
            raise ValueError("Generate observed traveltimes before inversion.")
        if c.stage=="invert" and any(getattr(prior,k)!=getattr(c,k) for k in ("source_count","receiver_count","seed","noise_std_s","sources_xz_m")):
            raise ValueError("DISC inversion must preserve observed acquisition.")
        with np.load(source/"disc_state.npz",allow_pickle=False) as f:
            state={k:f[k] for k in f.files}
        provenance=dict(receipt["provenance"])
        v=state["velocity_true_m_s"]
    else:
        v,provenance=load_geofwi(c)
        state={"velocity_true_m_s":v}
    path.mkdir(exist_ok=False)
    metrics={"model_shape_z_x":list(v.shape),"velocity_min_m_s":float(v.min()),"velocity_max_m_s":float(v.max())}
    if c.stage!="model":
        backend=_backend()
        if c.stage in ("data","full"):
            # Retain only the truth from a previous experiment before acquiring new data.
            state={"velocity_true_m_s":v}
            sources,receivers=acquisition(c,v)
            clean,rays=_trace(v,sources,receivers,c.spacing_m,backend)
            rng=np.random.default_rng(c.seed+1)
            obs=clean+rng.normal(0,c.noise_std_s,clean.shape)
            if np.any(obs<=0): raise ValueError("Noise produced nonpositive arrivals; reduce noise_std_s.")
            points,offset=_pack(rays)
            state.update(sources_xz_m=sources,receivers_xz_m=receivers,observed_s=obs,observed_clean_s=clean,
                         ray_points_xz_m=points,ray_offsets=offset)
        else:
            sources,receivers,obs=state["sources_xz_m"],state["receivers_xz_m"],state["observed_s"]
        metrics.update(source_count=len(sources),receiver_count=len(receivers),pick_count=len(obs),
                       arrival_min_s=float(obs.min()),arrival_max_s=float(obs.max()),noise_std_s=c.noise_std_s)
        provenance.update(disc_notebook=DISC_NOTEBOOK,disc_reference_commit=DISC_COMMIT,
                          pyseistr_tested_commit=PYSEISTR_TESTED_COMMIT,
                          disc_version=importlib.metadata.version("disctomo"),
                          pyekfmm_version=importlib.metadata.version("pyekfmm"),
                          pyseistr_version=importlib.metadata.version("pyseistr"))
    history=[]
    if c.stage in ("invert","full"):
        from scipy.ndimage import gaussian_filter
        nz,nx=v.shape; h=c.spacing_m
        lower=c.velocity_min_m_s if c.velocity_min_m_s is not None else float(v.min())
        upper=c.velocity_max_m_s if c.velocity_max_m_s is not None else float(v.max())
        if lower>=upper: raise ValueError("Invalid effective velocity bounds.")
        initial=(1/gaussian_filter(1/v,c.initial_sigma_cells) if c.initial_model=="smooth_truth"
                 else np.full_like(v,c.initial_velocity_m_s))
        if np.any(initial<lower) or np.any(initial>upper):
            raise ValueError("Initial velocity outside selected bounds; adjust the explicit bounds.")
        model=initial.copy()
        pred,rays=_trace(model,sources,receivers,h,backend)
        for iteration in range(c.outer_iterations+1):
            matrix=backend[1](rays,h,h,nx,nz) # notebook default ray correction
            proxy=matrix.tocsr() @ (1/model.ravel(order="C"))
            history.append(dict(iteration=iteration,fmm_rmse_s=_rmse(pred,obs),
                                linearized_rmse_s=_rmse(proxy,obs),velocity_rmse_m_s=_rmse(model,v)))
            if iteration==c.outer_iterations: break
            nm=nx*nz
            par_S={"nm":nm,"nd":nm,"nbox":[c.smoothing_radius,c.smoothing_radius,1],
                   "ndat":[nx,nz,1],"ndim":3}
            # This is the published DISC update, not a substitute algorithm.
            candidate=backend[2](model,matrix,c.inner_iterations,nx,nz,len(obs),obs,par_S)
            if candidate.shape!=v.shape or not np.isfinite(candidate).all() or np.any(candidate<=0):
                raise RuntimeError(f"Upstream DISC returned an invalid update at outer iteration {iteration+1}. No result was published.")
            model=np.clip(candidate,lower,upper)
            pred,rays=_trace(model,sources,receivers,h,backend)
        state.update(velocity_initial_m_s=initial,velocity_inverted_m_s=model,predicted_final_s=pred,
                     predicted_initial_s=np.array(_trace(initial,sources,receivers,h,backend)[0]),
                     residual_final_s=pred-obs)
        metrics.update(initial_fmm_rmse_s=history[0]["fmm_rmse_s"],final_fmm_rmse_s=history[-1]["fmm_rmse_s"],
                       initial_velocity_rmse_m_s=history[0]["velocity_rmse_m_s"],final_velocity_rmse_m_s=history[-1]["velocity_rmse_m_s"],
                       velocity_bounds_m_s=[lower,upper],iterations=history)
        import csv
        with (path/"disc_iterations.csv").open("w",newline="") as f:
            out=csv.DictWriter(f,fieldnames=list(history[0]));out.writeheader();out.writerows(history)
    _plot(path,state,c,c.stage,history)
    np.savez_compressed(path/"disc_state.npz",**state)
    metrics["runtime_s"]=perf_counter()-started
    provenance.update(stage=c.stage,coordinate_system="x,z metres; velocity array z,x; source-major arrivals",
                      source_run=c.source_run,grid_spacing_m=c.spacing_m)
    return dict(provenance=provenance,effective_parameters=c.model_dump(mode="json"),metrics=metrics,
        limitations=["Known synthetic source positions and origin times; this is not joint hypocenter relocation.",
                     "Grid spacing is user prescribed, not intrinsic GeoFWI field metadata.",
                     "DISC uses upstream FMM, discretized ray matrices and shaping regularization; the ray-matrix proxy is not the FMM objective.",
                     "Smooth-truth initialization and automatic truth-derived velocity bounds are informative synthetic choices; no field-data calibration or guaranteed improvement.",
                     "No substitute algorithm is used if the upstream dependencies fail."])


def parse_disc_command(prompt, evidence):
    """Strict prompt templates plus JSON for all supported settings.

    An unmatched explicit DISC/GeoFWI request returns a helpful clarification;
    other capabilities are left untouched. Never infer a migration operation.
    """
    # A copied chat example can include the label of its Copy prompt button.
    # Remove only this exact terminal UI label; never truncate scientific clauses.
    text=" ".join(prompt.strip().split())
    text=re.sub(r"\s+Copy prompt\s*$","",text,flags=re.IGNORECASE)
    lower=text.lower()
    if not re.search(r"\b(?:disc(?:tomo)?|geofwi)\b",lower):
        return None
    # Avoid redirecting ordinary scientific questions into executable tasks.
    if not re.match(r"^(?:please )?(?:load|select|download|generate|simulate|run|perform|apply|invert|build|create)\b",lower):
        return None
    params=None
    m=re.fullmatch(r"(?:please )?(?:load|select|download and load|download and select) (?:a |the )?(\d+)[ -]layer (fold|fault|salt) geofwi model(?:,? (?:sample )?index (\d+))?(?:,? (?:grid )?spacing (\d+(?:\.\d+)?)\s*m)?\.?",lower)
    if m:
        params=dict(stage="model",layer=int(m[1]),mode=m[2],indx=int(m[3] or 0),spacing_m=float(m[4] or 10))
    m=re.fullmatch(r"(?:please )?(?:generate|simulate) disc passive travel[ -]?times using (\d+) (?:buried )?sources and (\d+) surface receivers(?:,? seed\s*=?\s*(\d+))?(?:, noise standard deviation (\d+(?:\.\d+)?)\s*s)?\.?",lower)
    if m:
        params=dict(stage="data",source_count=int(m[1]),receiver_count=int(m[2]))
        if m[3]: params["seed"]=int(m[3])
        if m[4]: params["noise_std_s"]=float(m[4])
    m=re.fullmatch(r"(?:please )?(?:run|perform|apply) disc tomography with (\d+) outer iterations?, (\d+) inner iterations?(?:, smoothing radius (\d+))?(?:, initial smoothing sigma (\d+(?:\.\d+)?) cells?)?\.?",lower)
    if m:
        params=dict(stage="invert",outer_iterations=int(m[1]),inner_iterations=int(m[2]))
        if m[3]: params["smoothing_radius"]=int(m[3])
        if m[4]: params["initial_sigma_cells"]=float(m[4])
    if params is None:
        m=re.match(r"^(?:please )?(?:run disc tomography|load geofwi model|generate disc passive traveltimes)\s*:\s*",text,re.I)
        if m:
            params=json.loads(text[m.end():])
            if not isinstance(params,dict): raise ValueError("Expected a JSON configuration object.")
            if "source_run" in params: raise ValueError("The source run is selected from the verified current DISC experiment.")
            if "load geofwi model" in m[0].lower():
                if params.get("stage","model")!="model": raise ValueError("Load command must use model stage.")
                params["stage"]="model"
            elif "generate disc passive traveltimes" in m[0].lower():
                if params.get("stage","data")!="data": raise ValueError("Generate command must use data stage.")
                params["stage"]="data"
    if params is None:
        # Only named DISC/GeoFWI modeling commands are handled here. Questions
        # and unrelated methods (e.g. GeoFWI migration) remain with old routing.
        if re.search(r"\bdisc(?:tomo)?\b",lower) or re.search(r"\b(?:load|select|download)\b",lower):
            raise ValueError("Use a supported model/data/inversion command, e.g. "+MODEL_EXAMPLE+" / "+DATA_EXAMPLE+" / "+INVERT_EXAMPLE+" Or the JSON form: "+FULL_EXAMPLE)
        return None
    stage=params.get("stage","full")
    if stage in ("data","invert"):
        if not evidence or evidence.get("action")!="disc_tomography" or not evidence.get("run_id"):
            if stage=="invert":
                raise ValueError("First generate DISC passive traveltimes before requesting inversion.")
            # A standalone forward request loads a model only as a prerequisite;
            # the validated plan exposes the default (or requested) model.
            allowed={"stage","layer","mode","indx","spacing_m","source_count","receiver_count","seed","noise_std_s","sources_xz_m"}
            if set(params)-allowed:
                raise ValueError("Data-only requests cannot set inversion options.")
            return DiscConfig.model_validate(params)
        prior=DiscConfig.model_validate(evidence["effective_parameters"])
        if stage=="invert" and prior.stage not in ("data","invert","full"):
            raise ValueError("First generate DISC passive traveltimes from the active GeoFWI model.")
        allowed={"data":{"stage","source_count","receiver_count","seed","noise_std_s","sources_xz_m"},
                 "invert":{"stage","outer_iterations","inner_iterations","smoothing_radius","initial_model","initial_sigma_cells","initial_velocity_m_s","velocity_min_m_s","velocity_max_m_s"}}[stage]
        if set(params)-allowed: raise ValueError("Continuation cannot change model/acquisition fields for this stage: "+", ".join(sorted(set(params)-allowed)))
        if stage=="data" and "source_count" in params and "sources_xz_m" not in params:
            params["sources_xz_m"]=None
        params={**prior.model_dump(mode="json"),**params,"source_run":evidence["run_id"]}
    return DiscConfig.model_validate(params)
