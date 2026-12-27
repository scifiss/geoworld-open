"""Bounded educational numerical references for the local assistant.

All scientific inference here is deterministic; the LLM selects typed parameters.
No production/private methods, field-data processing, or arbitrary code execution.
"""
from pathlib import Path
import numpy as np
from matplotlib.figure import Figure
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from .kirchhoff_depth import Kirchhoff, oneway_time, reflector_depth_errors

class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

class Imaging(Config):
    velocity_m_s: float = Field(default=3000, ge=1000, le=6500, description="Primary migration surface velocity in m/s")
    forward_velocity_m_s: float | None = Field(default=None, ge=1000, le=6500, description="Forward surface velocity; default equals primary migration velocity")
    velocity_gradient_s_inv: float = Field(default=0.,ge=-1,le=1, description="Primary migration vertical velocity gradient (m/s)/m")
    forward_gradient_s_inv: float | None = Field(default=None,ge=-1,le=1, description="Forward gradient; default equals primary gradient")
    comparison_gradient_s_inv: float | None = Field(default=None,ge=-1,le=1, description="Comparison gradient; default equals primary gradient")
    aperture_m: float | None = Field(default=None,gt=0,le=30000, description="Half aperture in metres; default min(3000 m, survey width)")
    evaluation_window_m: float = Field(default=60,gt=0,le=500, description="Truth-only evaluation search halfwidth in metres")
    comparison_velocity_m_s: float = Field(default=3600, ge=1000, le=6500)
    frequency_hz: float = Field(default=25, ge=5, le=60)

class Inversion(Config):
    vs_vp: float = Field(default=.52, ge=.3, le=.7)
    damping: float = Field(default=.02, ge=.0001, le=1)
    noise_fraction: float = Field(default=.02, ge=0, le=.3)

class Interpretation(Config):
    source: Literal["active_model","migrated_image"] = "active_model"
    seed_depths_m: list[float] = Field(default_factory=list, max_length=5)
    search_m: float = Field(default=65, ge=5, le=300)
    jump_m: float = Field(default=20, ge=2, le=200)
    minimum_amplitude_fraction: float = Field(default=.2, ge=.02, le=.9)

def read(path, name):
    return np.load(path/"arrays"/(name+".npy"), allow_pickle=False)

def save(path, **arrays):
    (path/"arrays").mkdir(exist_ok=True, parents=True)
    for name,a in arrays.items():
        np.save(path/"arrays"/(name+".npy"), a, allow_pickle=False)

def plot(ax,a,x,z,title,scale=None,ylabel="Depth (m)"):
    scale=max(float(np.max(np.abs(a))) if scale is None else scale,1e-12)
    im=ax.imshow(a,extent=[x[0],x[-1],z[-1],z[0]],aspect="auto",cmap="RdBu_r",vmin=-scale,vmax=scale)
    ax.set(title=title,xlabel="Distance (m)",ylabel=ylabel)
    return im

def rms(a): return float(np.sqrt(np.mean(a*a)))

def correlation(a,b):
    return float(np.dot(a.ravel(),b.ravel())/max(np.linalg.norm(a)*np.linalg.norm(b),1e-15))

def imaging(source,path,c):
    x,z=read(source,"x_m"),read(source,"z_m")
    # Preserve native model grid and signed impedance interfaces.
    imp=read(source,"vp_m_s")*read(source,"density_kg_m3")
    ref=np.zeros_like(imp); ref[1:]=(imp[1:]-imp[:-1])/(imp[1:]+imp[:-1])
    if not np.any(np.abs(ref)>1e-10): raise ValueError("The active model contains no nonzero acoustic impedance contrasts.")
    vf=c.forward_velocity_m_s if c.forward_velocity_m_s is not None else c.velocity_m_s
    gf=c.forward_gradient_s_inv if c.forward_gradient_s_inv is not None else c.velocity_gradient_s_inv
    gc=c.comparison_gradient_s_inv if c.comparison_gradient_s_inv is not None else c.velocity_gradient_s_inv
    aperture=c.aperture_m if c.aperture_m is not None else min(3000.,float(np.ptp(x)))
    if aperture<float(np.median(np.diff(x))): raise ValueError("Half aperture must be at least one horizontal grid interval.")
    dt=.002
    # Max over all depths, including possible negative gradients.
    max_offset=min(float(np.ptp(x)),aperture)
    models=((vf,gf),(c.velocity_m_s,c.velocity_gradient_s_inv),(c.comparison_velocity_m_s,gc))
    max_time=max(float(np.max(2*oneway_time(0,max_offset,z,v,g))) for v,g in models)
    t=np.arange(int(np.ceil((max_time+.5)/dt))+1)*dt
    if len(t)>12000: raise ValueError("Imaging recording exceeds bounded time samples; use a smaller model.")
    fwd=Kirchhoff(x,z,t,vf,c.frequency_hz,gf,aperture)
    a=Kirchhoff(x,z,t,c.velocity_m_s,c.frequency_hz,c.velocity_gradient_s_inv,aperture)
    b=Kirchhoff(x,z,t,c.comparison_velocity_m_s,c.frequency_hz,gc,aperture)
    data=fwd.forward(ref)
    # Lab method: directly sample the wavelet-bearing data, no second convolution.
    primary=a.migrate(data); comparison=b.migrate(data)
    p,ep,mp=reflector_depth_errors(primary,ref,z,c.evaluation_window_m)
    q,eq,mq=reflector_depth_errors(comparison,ref,z,c.evaluation_window_m)
    rng=np.random.default_rng(17); m=rng.normal(size=ref.shape); d=rng.normal(size=data.shape)
    lhs=float(np.vdot(fwd.forward(m),d)); rhs=float(np.vdot(m,fwd.adjoint(d)))
    err=abs(lhs-rhs)/max(abs(lhs),abs(rhs),1e-12)
    save(path,x_m=x,z_m=z,time_s=t,reference_reflectivity=ref,zero_offset_data=data,
         migrated_image=primary,comparison_image=comparison,primary_picked_depth_m=p,comparison_picked_depth_m=q,
         primary_depth_error_m=ep,comparison_depth_error_m=eq,forward_wavelet=fwd.wavelet,
         forward_velocity_profile_m_s=vf+gf*z,primary_velocity_profile_m_s=c.velocity_m_s+c.velocity_gradient_s_inv*z,
         comparison_velocity_profile_m_s=c.comparison_velocity_m_s+gc*z)
    fig=Figure(figsize=(12,8),layout="constrained"); ax=fig.subplots(2,2)
    plot(ax[0,0],ref,x,z,"(a) Signed impedance reflectivity")
    plot(ax[0,1],data.T,x,t,"(b) Synthetic zero-offset time section",ylabel="Two-way time (s)")
    scale=max(np.percentile(np.abs(primary),99.5),np.percentile(np.abs(comparison),99.5))
    iy,ix=np.where(np.abs(ref)>1e-10)
    for panel,image,v,g,label,metric in [(ax[1,0],primary,c.velocity_m_s,c.velocity_gradient_s_inv,"c",mp),(ax[1,1],comparison,c.comparison_velocity_m_s,gc,"d",mq)]:
        plot(panel,image,x,z,f"({label}) KDM: v₀={v:g} m/s, g={g:g} s⁻¹",scale)
        panel.scatter(x[ix],z[iy],s=2,c="#dca924",alpha=.8,label="True reflectors")
        panel.legend(loc="lower right",fontsize=8)
        panel.text(.02,.97,f"Depth MAE {metric['mae_m']:.1f} m",transform=panel.transAxes,va="top",color="#182331",bbox=dict(facecolor="white",alpha=.8,edgecolor="none"),fontsize=9)
    fig.savefig(path/"imaging.png",dpi=150)
    fig=Figure(figsize=(11,6),layout="constrained"); axs=fig.subplots(2,1,sharex=True)
    for panel,e,label in [(axs[0],ep,"Primary"),(axs[1],eq,"Comparison")]:
        iy,ix=np.where(np.isfinite(e)); panel.scatter(x[ix],e[iy,ix],s=7,alpha=.7)
        panel.axhline(0,color="k",lw=.8); panel.set(ylabel="Depth error (m)",title=label); panel.grid(alpha=.2)
    axs[1].set_xlabel("Distance (m)"); fig.savefig(path/"imaging_depth_errors.png",dpi=150)
    matched=vf==c.velocity_m_s and gf==c.velocity_gradient_s_inv
    metrics={"primary_image_cosine":correlation(ref,primary),"comparison_image_cosine":correlation(ref,comparison),
             "primary_depth":mp,"comparison_depth":mq,"adjoint_relative_error":err,"recording_samples":len(t),
             "aperture_m":aperture,"forward_matches_primary":matched}
    if matched: metrics["matched_image_cosine"]=metrics["primary_image_cosine"]
    return dict(method="Poststack zero-offset Kirchhoff depth migration (linear-gradient analytical traveltime)",
        reference_method="https://github.com/aaspip/course-FWI-basics/blob/main/lab-migration/Lab-Migration-Poststack_Kirchhoff_Depth_Migration.ipynb",
        effective_parameters={"forward_surface_velocity_m_s":vf,"forward_gradient_s_inv":gf,"primary_surface_velocity_m_s":c.velocity_m_s,
          "primary_gradient_s_inv":c.velocity_gradient_s_inv,"comparison_surface_velocity_m_s":c.comparison_velocity_m_s,
          "comparison_gradient_s_inv":gc,"half_aperture_m":aperture,"frequency_hz":c.frequency_hz,"sample_interval_s":dt,
          "evaluation_halfwindow_m":c.evaluation_window_m,"native_grid":True},metrics=metrics,
        limitations=["The active geological model supplies signed impedance reflectivity; propagation uses explicit linear-gradient depth velocities, not the full heterogeneous Vp field.",
        "Direct depth migration uses unweighted trace interpolation and coherent summation, not a second convolution. Adjoint test pertains to the weighted forward operator separately.",
        "Truth-local peak depth errors may be biased by interference or window clipping; inspect edge fractions and overlays. Not blind horizon detection.",
        "Pedagogical zero-offset modeling; no true-amplitude, anti-aliasing, multipathing, RTM or field-data claims."])

def design_matrix(angles,ratio):
    a=np.deg2rad(angles); s=np.sin(a)**2
    return np.column_stack([.5*(1+np.tan(a)**2),-4*ratio**2*s,.5-2*ratio**2*s])

def ridge_inverse(g,d,damping):
    return np.linalg.solve(g.T@g+damping**2*np.eye(3),g.T@d)

def inversion(source,path,c):
    x,z=read(source,"x_m"),read(source,"z_m")
    a=read(source,"avo_angles_deg"); clean=read(source,"avo_reflectivity_gather")
    g=design_matrix(a,c.vs_vp)
    if np.linalg.matrix_rank(g)<3: raise ValueError("At least three independent angles are needed for three-term AVO.")
    d=clean+np.random.default_rng(17).normal(0,c.noise_fraction*rms(clean),clean.shape)
    est=ridge_inverse(g,d.reshape(len(a),-1),c.damping).reshape(3,len(z),len(x))
    pred=(g@est.reshape(3,-1)).reshape(clean.shape)
    truth=[]
    for name in ("vp_m_s","vs_m_s","density_kg_m3"):
        f=read(source,name); q=np.zeros_like(f); q[1:]=2*(f[1:]-f[:-1])/(f[1:]+f[:-1]); truth.append(q)
    truth=np.stack(truth)
    save(path,x_m=x,z_m=z,angles_deg=a,observed_reflectivity=d,predicted_reflectivity=pred,true_contrasts=truth,estimated_contrasts=est)
    fig=Figure(figsize=(11,7),layout="constrained"); ax=fig.subplots(2,3)
    metrics={"design_condition_number":float(np.linalg.cond(g)),"observed_rms":rms(d),"residual_rms":rms(d-pred),"clean_prediction_rms_error":rms(clean-pred)}
    for j,name in enumerate(("Vp","Vs","Density")):
        scale=max(np.abs(truth[j]).max(),np.abs(est[j]).max())
        plot(ax[0,j],truth[j],x,z,f"True Δ{name}/{name}",scale)
        plot(ax[1,j],est[j],x,z,f"Inverted Δ{name}/{name}",scale)
        metrics[name+"_contrast_rmse"]=rms(truth[j]-est[j])
    fig.savefig(path/"inversion.png",dpi=150)
    return dict(method="Damped three-term Aki–Richards reflectivity-domain inversion",metrics=metrics,limitations=["Uses synthetic pre-wavelet angle reflectivity, not observed seismic gathers.","Fixed user-selected Vs/Vp in inverse operator; forward model has spatially varying ratios.","Relative contrasts only; no absolute elastic model or FWI. Angle coverage and damping control ill-conditioning."])

def extrema(trace):
    return np.where((np.abs(trace[1:-1])>=np.abs(trace[:-2])) & (np.abs(trace[1:-1])>np.abs(trace[2:])))[0]+1

def interpretation(source,path,c):
    x,z=read(source,"x_m"),read(source,"z_m")
    section=read(source,"migrated_image" if c.source=="migrated_image" else "synthetic_seismic")
    j=len(x)//4; trace=section[:,j]; peaks=extrema(trace)
    global_amp=float(np.max(np.abs(section)))
    if global_amp<1e-12: raise ValueError("Section has no measurable reflection amplitude.")
    if c.seed_depths_m:
        if any(not np.isfinite(v) or v<z[0] or v>z[-1] for v in c.seed_depths_m): raise ValueError("Seed depths must be finite and inside the section.")
        seeds=[]
        for depth in c.seed_depths_m:
            choices=peaks[np.abs(z[peaks]-depth)<=c.search_m]
            if not len(choices): raise ValueError(f"No reference-trace extremum near {depth:g} m.")
            seeds.append(int(choices[np.argmin(np.abs(z[choices]-depth))]))
    else:
        seeds=[]
        for i in peaks[np.argsort(-np.abs(trace[peaks]))]:
            if abs(trace[i])<.15*global_amp: break
            if all(abs(z[i]-z[k])>=2*c.search_m for k in seeds): seeds.append(int(i))
            if len(seeds)==3: break
    if not seeds: raise ValueError("No usable reference-trace seed; try a different section or explicit depths.")
    seeds=sorted(set(seeds))
    picks=np.full((len(seeds),len(x)),np.nan)
    jumps=[]
    for h,i in enumerate(seeds):
        sign=np.sign(trace[i]); threshold=c.minimum_amplitude_fraction*abs(trace[i])
        for k in range(len(x)):
            v=section[:,k]; p=extrema(v)
            p=p[(np.abs(z[p]-z[i])<=c.search_m)&(sign*v[p]>=threshold)]
            if len(p): picks[h,k]=z[p[np.argmax(sign*v[p])]]
        for k in np.flatnonzero(np.abs(np.diff(picks[h]))>=c.jump_m):
            jumps.append(dict(horizon=h+1,x_m=float((x[k]+x[k+1])/2),vertical_change_m=float(picks[h,k+1]-picks[h,k])))
    save(path,x_m=x,z_m=z,section=section,horizon_depths_m=picks)
    fig=Figure(figsize=(11,5),layout="constrained"); ax=fig.subplots()
    plot(ax,section,x,z,"Candidate horizons and adjacent-trace offsets")
    for h,p in enumerate(picks): ax.plot(x,p,lw=1.5,label=f"H{h+1}")
    for q in jumps: ax.axvline(q["x_m"],color="k",alpha=.35,ls="--")
    ax.legend(loc="lower right"); fig.savefig(path/"interpretation.png",dpi=150)
    metrics={"horizons":len(seeds),"reference_trace_x_m":float(x[j]),"seed_depths_m":[float(z[i]) for i in seeds],"coverage_per_horizon":[float(np.isfinite(p).mean()) for p in picks],"adjacent_offset_candidates":len(jumps)}
    limitations=["Picks are same-polarity local extrema within seed-centered depth windows; no truth or fault geometry used.","Offset candidates may reflect noise, interference, steep dip, acquisition or migration error; they do not prove faults.","Depth-sampled convolution or synthetic migration only; no field-data geological validation."]
    detail=[]
    for h,p in enumerate(picks):
        valid=p[np.isfinite(p)]
        if len(valid):
            detail.append(f"H{h+1}: seed {z[seeds[h]]:g} m; coverage {len(valid)/len(x):.1%}; picked depths {valid.min():g}–{valid.max():g} m.")
    locations=", ".join(f"{q['x_m']:g} m (H{q['horizon']}, Δz={q['vertical_change_m']:+g} m)" for q in jumps[:20])
    story=f"Detected {len(seeds)} candidate reflector horizons and {len(jumps)} adjacent-trace offset cues. "+" ".join(detail)
    if locations: story+=" Offset cues: "+locations+(" (first 20)." if len(jumps)>20 else ".")
    else: story+=" No adjacent-trace offset met the specified threshold; this does not establish absence of faults."
    story+=" Reflector continuity and offsets are preliminary structural evidence, not lithology or confirmed faults."
    (path/"interpretation_report.md").write_text("# Synthetic interpretation\n\n"+story+"\n\n## Limitations\n"+"\n".join("- "+s for s in limitations)+"\n")
    return dict(method="Seeded amplitude-extremum tracking and offset screening",metrics=metrics,offset_candidates=jumps,interpretation=story,limitations=limitations)
