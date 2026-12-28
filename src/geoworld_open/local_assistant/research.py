"""Local research workflow contracts and deterministic orchestration.

All steps are small synthetic reference experiments. An LLM may propose bounded
steps; it never issues code or paths. Human approval precedes each multi-step plan.
"""
from pathlib import Path
import json
from typing import Literal
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

Kind=Literal["build3d","prestack","wave_imaging","elastic","tomography","traveltime_forward","wavefield_forward","fwi","interpret_ml","auto_image","report"]
class Step(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    kind: Kind
    seed: int|None=Field(default=None,ge=0,le=100000)
    nx: int|None=Field(default=None,ge=32,le=64)
    ny: int|None=Field(default=None,ge=8,le=24)
    nz: int|None=Field(default=None,ge=32,le=56)
    spacing_m: float|None=Field(default=None,ge=10,le=35)
    fault_count: int|None=Field(default=None,ge=0,le=3)
    source_count: int|None=Field(default=None,ge=2,le=32)
    receiver_count: int|None=Field(default=None,ge=2,le=96)
    duration_s: float|None=Field(default=None,ge=.6,le=2.)
    frequency_hz: float|None=Field(default=None,ge=6,le=22)
    iterations: int|None=Field(default=None,ge=1,le=6)
    initial_velocity_m_s: float|None=Field(default=None,ge=1500,le=4300)
    noise: float|None=Field(default=None,ge=0,le=.1)
    migration_model: Literal["smooth","fwi"]|None=None
    initial_model: Literal["tomography"]|None=None
    goal: Literal["kinematic","wave_equation"]|None=None
    @model_validator(mode="after")
    def scope(self):
        allowed={"build3d":{"seed","nx","ny","nz","spacing_m","fault_count"},"prestack":{"frequency_hz","migration_model"},
          "wave_imaging":{"frequency_hz","iterations","initial_velocity_m_s"},"fwi":{"frequency_hz","iterations","initial_velocity_m_s","initial_model"},
          "elastic":{"noise","seed"},"tomography":{"noise","seed"},"traveltime_forward":{"source_count","receiver_count"},"wavefield_forward":{"source_count","receiver_count","frequency_hz","duration_s"},"interpret_ml":{"seed"},
          "auto_image":{"goal","frequency_hz","iterations"},"report":set()}[self.kind]
        extra=set(self.model_dump(exclude_none=True))-allowed-{"kind"}
        if self.initial_model is not None and self.initial_velocity_m_s is not None: raise ValueError("Choose only one initial model.")
        if extra: raise ValueError("Unsupported parameters for "+self.kind+": "+", ".join(sorted(extra)))
        return self
class ResearchPlan(BaseModel):
    model_config=ConfigDict(extra="forbid")
    steps: list[Step]=Field(min_length=1,max_length=9)
    @model_validator(mode="after")
    def ordered(self):
        kinds=[s.kind for s in self.steps]
        if "build3d" in kinds and (kinds[0]!="build3d" or kinds.count("build3d")>1): raise ValueError("build3d may occur only once, first.")
        if "report" in kinds and (kinds[-1]!="report" or kinds.count("report")>1): raise ValueError("report must occur once at the end.")
        if len([k for k in kinds if k in ("wave_imaging","fwi","auto_image","wavefield_forward")])>3: raise ValueError("At most three wave-capable steps.")
        return self

def resolved_options(step):
    kind=step.kind
    defaults={"build3d":dict(seed=17,nx=48,ny=12,nz=40,spacing_m=20.,fault_count=2),
        "prestack":dict(frequency_hz=15.,migration_model="smooth"),"wave_imaging":dict(frequency_hz=12.,iterations=3),
        "fwi":dict(frequency_hz=12.,iterations=3),"elastic":dict(noise=.02,seed=19),
        "tomography":dict(noise=.02,seed=19),"traveltime_forward":dict(source_count=20,receiver_count=60),"wavefield_forward":dict(source_count=20,receiver_count=60,frequency_hz=12.,duration_s=1.2),"interpret_ml":dict(seed=17),"auto_image":dict(goal="kinematic"),"report":{}}[kind]
    return {**defaults,**{k:v for k,v in step.model_dump(exclude_none=True).items() if k!="kind"}}

def full_plan():
    return ResearchPlan(steps=[Step(kind=k) for k in ("build3d","prestack","wave_imaging","elastic","tomography","fwi","interpret_ml","report")])

def read_state(path):
    with np.load(path/"research_state.npz",allow_pickle=False) as f: return {k:f[k] for k in f.files}

def report_pdf(path,history,figures):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_pdf import PdfPages
    import matplotlib.image as mpimg
    import textwrap
    with PdfPages(path) as pdf:
        page=0
        def header():
            f=Figure(figsize=(8.3,11.7)); f.text(.08,.95,"GEOWORLD  /  LOCAL RESEARCH",fontsize=10,weight="bold",color="#24445b")
            f.text(.08,.91,"Synthetic experiment evidence",fontsize=19,weight="bold")
            f.text(.08,.88,"Numerical reference results - not field validation",fontsize=10)
            return f
        def finish(f):
            nonlocal page
            page+=1; f.text(.08,.035,"GeoWorld Local | Uncalibrated synthetic reference",fontsize=9,color="#506272")
            f.text(.92,.035,str(page),ha="right",fontsize=9,color="#506272"); pdf.savefig(f)
        fig=header(); pos=.835
        for e in history:
            title=e["kind"].replace("_"," ").title()
            metrics=e.get("metrics",{})
            lines=textwrap.wrap("; ".join(f"{k}: {v:.5g}" if isinstance(v,float) else f"{k}: {v}" for k,v in metrics.items()),90)
            if pos-.05-.022*len(lines)<.085: finish(fig); fig=header(); pos=.835
            fig.text(.08,pos,title,fontsize=12,weight="bold",color="#24445b"); pos-=.028
            for l in lines: fig.text(.08,pos,l,fontsize=9); pos-=.022
            if e.get("evaluation"): fig.text(.08,pos,"Evaluation: "+e["evaluation"].replace("_"," "),fontsize=9,color="#4a5f6b"); pos-=.022
            pos-=.035
        finish(fig)
        fig=header(); pos=.83
        notes=[]
        latest={e["kind"]:e.get("metrics",{}) for e in history}
        if "build3d" in latest:
            m=latest["build3d"]; notes.append(f"Model evidence: the prescribed synthetic volume contains {m['fault_count']} fault planes, variable thickness, a fold and a lens. These are construction assumptions, not independently discovered geology.")
        if "interpret_ml" in latest:
            m=latest["interpret_ml"]; score=m.get("heldout_fault_f1")
            notes.append(f"Interpretation evidence: {m['horizon_count']} candidate horizons and {m['candidate_fault_pixels']} thresholded fault-interface pixels were returned. "+(f"On the synthetic target, fault F1 is {score:.3f}; the score limits confidence in the proposed discontinuities. " if score is not None else "No reference fault labels are available. ")+"Cross-check horizon offsets before assigning fault geometry.")
        if "fwi" in latest:
            m=latest["fwi"]; notes.append(f"Refinement evidence: waveform residual changed from {m['initial_residual']:.3g} to {m['final_residual']:.3g}; velocity RMSE changed from {m['initial_vp_rmse_m_s']:.1f} to {m['final_vp_rmse_m_s']:.1f} m/s. Data fit and model recovery are separate tests.")
        notes+=["Interpretation: reflector paths and fault-interface scores are candidates, not confirmed geological structures.",
               "The facies classifier uses synthetic elastic properties; it does not infer lithology independently from field seismic.",
               "Waveform residual reduction does not necessarily imply velocity-model recovery. Compare model RMSE and holdout metrics separately.",
               "pyekfmm eikonal traveltimes are discretized approximations; all propagation and inversions are 2-D, even when geology is a 3-D volume.",
               "FWI and LSRTM tests use informative synthetic background models. Elastic uncertainty is conditional, not calibrated field uncertainty."]
        for note in notes:
            for l in textwrap.wrap(note,90):
                if pos<.085: finish(fig); fig=header(); pos=.835
                fig.text(.08,pos,l,fontsize=11); pos-=.028
            pos-=.03
        finish(fig)
        for p in figures:
            fig=Figure(figsize=(11.7,8.3),layout="constrained"); a=fig.subplots(); a.imshow(mpimg.imread(p)); a.axis("off"); pdf.savefig(fig)

def execute_research(plan,path,previous=None,legacy=None,previous_evidence=None):
    from .research_model import build_volume, section, import_legacy, model_figure
    from .research_imaging import prestack,plot_prestack
    from .research_wave import wave_experiment,wave_figure
    from .research_inversion import elastic_prestack,tomography,inversion_figure
    from .research_traveltime import surface_first_arrival,traveltime_figure
    from .research_wavefield import wavefield_forward,wavefield_figure
    from .research_interpretation import interpret,interpretation_figure
    path.mkdir(exist_ok=False)
    if plan.steps[0].kind=="build3d": state={}; history=[]
    elif previous:
        state=read_state(previous); history=list(previous_evidence.get("research_history",[]))
        # Bounded evidence across sessions; previous run's complete receipt retained separately.
        history=history[-12:]
    elif legacy: state=import_legacy(legacy); history=[{"kind":"import_legacy","metrics":{"source":legacy.name}}]
    else: raise ValueError("Build a research model or an editable legacy model first.")
    done=[]; figures=[]
    for i,step in enumerate(plan.steps):
        opts=resolved_options(step); kind=step.kind; declared=kind
        selection=None
        if kind=="auto_image":
            goal=opts.pop("goal","kinematic"); selection={"goal":goal,"reason":"pyekfmm eikonal traveltimes for kinematic imaging; finite difference for wave-equation imaging"}; kind="prestack" if goal=="kinematic" else "wave_imaging"
            if kind=="prestack": opts.pop("iterations",None)
        fig=path/f"research_{i+1:02d}_{kind}.png"
        if kind=="build3d":
            state=build_volume(**opts); model_figure(state,fig)
            metrics={"shape_z_y_x":list(state["volume_vp"].shape),"vp_min":float(state["volume_vp"].min()),"vp_max":float(state["volume_vp"].max()),"fault_count":opts.get("fault_count",2),"seed":opts.get("seed",17)}
        elif kind=="report":
            # All current figures plus verified prior figures when available.
            report_pdf(path/"research_report.pdf",history+done,list(previous.glob("research_*.png"))+figures if previous else figures)
            done.append(dict(kind=kind,metrics={"pages_include_figures":len(figures)})); continue
        else:
            v=section(state,"vp"); vs=section(state,"vs"); rho=section(state,"rho"); h=float(state["spacing_m"])
            if kind=="prestack":
                migration_v=None
                if opts.get("migration_model")=="fwi":
                    if "fwi_vp" not in state: raise ValueError("Run FWI before selecting its estimate for migration.")
                    migration_v=state["fwi_vp"]
                result,metrics=prestack(v,rho,h,opts.get("frequency_hz",15.),migration_v); state.update(result); plot_prestack(state,fig)
            elif kind in ("wave_imaging","fwi"):
                # Successive FWI requests refine the last accepted Vp start, not geological truth.
                start=np.full_like(v,opts["initial_velocity_m_s"]) if "initial_velocity_m_s" in opts else state.get("fwi_vp")
                if opts.get("initial_model")=="tomography":
                    if "tomo_vp" not in state: raise ValueError("Run tomography before choosing its velocity as FWI start.")
                    from scipy.ndimage import zoom
                    coarse=state["tomo_vp"]; start=zoom(coarse,(v.shape[0]/coarse.shape[0],v.shape[1]/coarse.shape[1]),order=1)
                result,metrics=wave_experiment(v,h,opts.get("frequency_hz",12.),opts.get("iterations",3),kind,start)
                if kind=="wave_imaging": metrics["residual_history"]=result["wave_history"].tolist()
                metrics["starting_model"]="tomography estimate" if opts.get("initial_model")=="tomography" else "explicit constant" if "initial_velocity_m_s" in opts else "previous accepted FWI" if start is not None else "smoothed synthetic truth"
                if metrics["adjoint_error"]>1e-8: raise ValueError("Discrete wave adjoint failed integrity threshold.")
                if metrics["final_residual"]>metrics["initial_residual"]*(1+1e-9): raise ValueError("Residual increased; update rejected.")
                state.update(result); wave_figure(state,v,fig,kind)
            elif kind=="elastic":
                result,metrics=elastic_prestack(v,vs,rho,**opts); state.update(result); inversion_figure(state,fig,kind)
            elif kind=="traveltime_forward":
                result,metrics=surface_first_arrival(v,h,**opts,x0=float(state["x_m"][0]),z0=float(state["z_m"][0])); state.update(result); traveltime_figure(state,fig)
            elif kind=="wavefield_forward":
                result,metrics=wavefield_forward(v,h,**opts,x0=float(state["x_m"][0]),z0=float(state["z_m"][0])); state.update(result); wavefield_figure(state,fig)
            elif kind=="tomography":
                result,metrics=tomography(v,h,**opts); state.update(result); inversion_figure(state,fig,kind)
            elif kind=="interpret_ml":
                result,metrics=interpret(state,**opts); state.update(result); interpretation_figure(state,fig)
            else: raise ValueError("Unsupported research step")
        if fig.is_file(): figures.append(fig)
        status="computed"
        if kind in ("wave_imaging","fwi"):
            status="residual_decreased" if metrics["final_residual"]<metrics["initial_residual"] else "no_improvement"
        elif kind=="tomography": status="holdout_improved" if metrics["final_holdout_rmse_s"]<metrics["initial_holdout_rmse_s"] else "holdout_not_improved"
        elif kind=="interpret_ml": status="synthetic_scores_only"
        if selection: metrics["method_selection"]=selection
        done.append(dict(kind=kind,requested_kind=declared,parameters=opts,metrics=metrics,evaluation=status))
    np.savez_compressed(path/"research_state.npz",**state)
    completed={e["kind"]:e for e in done}
    comparison={}
    if "prestack" in completed and "wave_imaging" in completed:
        k=completed["prestack"]; w=completed["wave_imaging"]; km=k["metrics"]; wm=w["metrics"]
        comparison={"kirchhoff":{"frequency_hz":k["parameters"].get("frequency_hz",15.),
                    "matched_velocity_reflectivity_cosine":km["matched_cosine"],
                    "candidate_velocity_reflectivity_cosine":km["candidate_cosine"],
                    "candidate_velocity_model":km["candidate_model"],
                    "traces":km["traces"]},
                "rtm":{"frequency_hz":w["parameters"].get("frequency_hz",12.),
                    "parameter_perturbation_cosine":wm["rtm_cosine"]},
                "lsrtm":{"parameter_perturbation_cosine":wm["lsrtm_cosine"],
                    "iterations":wm["iterations"],"residual_history":wm["residual_history"],
                    "relative_residual_reduction":1.0-wm["final_residual"]/max(wm["initial_residual"],1e-20),
                    "adjoint_relative_error":wm["adjoint_error"]},
                "comparison_scope":"Kirchhoff uses pyekfmm eikonal-traveltime reflectivity data; RTM and LSRTM share matched Born data and parameter-perturbation truth. Scores across these two data/target types are not directly comparable. All three use the central 2-D inline, not 3-D propagation.",
                "limitations":["Kirchhoff approximates first-arrival kinematics without full wave propagation or true amplitude.","RTM is a single discrete adjoint, not an iterative fit.","LSRTM fits linearized scattering with CGLS; residual reduction does not establish field-data recovery."]}
    return dict(**({"comparison":comparison} if comparison else {}),method="Bounded local multi-step research workflow",research_history=(history+done)[-20:],metrics={"steps":done},
      effective_parameters={"model_shape":list(state["volume_vp"].shape),"spacing_m":float(state["spacing_m"]),"inline_y_index":int(state["slice_y"])},
      limitations=["3-D geology; all wave, inversion and interpretation algorithms are 2-D central inline references.",
          "Prestack Kirchhoff uses pyekfmm eikonal fast marching for source and receiver fields; no anti-aliasing or true amplitude.",
          "Traveltime forward modeling is second-order isotropic 2-D pyekfmm eikonal fast marching, with pyekfmm.stream2d rays with endpoint and slowness-integral checks and no amplitudes, finite-frequency physics, or tomography inversion; legacy sections are resampled.",
          "Deepwave forward modeling uses 2-D constant-density acoustic scalar propagation, absorbing PML on all sides, unit source amplitudes and grid-aligned surface stations; no elastic modes, physical free surface, or inversion.",
          "RTM is the Born discrete adjoint; LSRTM uses CGLS on matched linearized synthetic scattering; FWI is constant-density acoustic crosswell, not elastic. Smooth truth-derived starting velocity is deliberately informative.",
          "Elastic inversion uses fixed-ratio linearized depth-convolved angle data; Gaussian UQ is conditional on this linear model.",
          "Tomography is straight-ray crosswell with random held-out ray pairs; not field or bent-ray tomography.",
          "Fault ML is trained on independent synthetic depth-convolved sections; facies uses elastic attributes, not seismic-only classification. Horizon picks are candidates.",
          "Synthetic targets and data are generated locally. No pretrained model or field calibration, no unsandboxed LLM code execution."])
