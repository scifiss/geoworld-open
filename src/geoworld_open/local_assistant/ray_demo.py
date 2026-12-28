"""Bounded Fig. 4-style 2-D PyEKFMM ray reference; run with --output PATH."""
import argparse
from pathlib import Path
import numpy as np
from matplotlib.figure import Figure
from .fmm_backend import eikonal_fields
from .research_traveltime import trace_ray, ray_time

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("geoworld_ray_benchmark.png"))
    args=parser.parse_args()
    # Same 5 km extent, 10 m spacing and 1 to 3 km/s linear velocity
    # gradient as the first panel of upstream test_pyekfmm_fig4.py.
    h=10.; x=z=np.arange(501)*h
    v=np.broadcast_to(1000.+.4*z[:,None],(len(z),len(x))).copy()
    t=eikonal_fields(v,h,[[0.,0.]])[0]
    gradients=np.gradient(t.T)
    depths=np.arange(0.,5000.1,500.)
    p=[trace_ray(t,h,0.,5000.,rz=rz,velocity=v,gradients=gradients) for rz in depths]
    if any(q is None for q in p):raise RuntimeError("One or more gradient benchmark rays failed validation.")
    R=np.hypot(2500.,2500.)
    expected=R-2500.
    actual=float(p[0][:,0].max())
    errors=[ray_time(q,v,h)-t[int(rz/h),-1] for q,rz in zip(p,depths)]
    print(f"Surface turning depth: {actual:.2f} m; analytic: {expected:.2f} m")
    print(f"Accepted {len(p)}/{len(depths)} rays; RMS slowness integral error: {np.sqrt(np.mean(np.square(errors))):.6f} s.")
    fig=Figure(figsize=(12,5.7),layout="constrained")
    axs=fig.subplots(1,2)
    for i,(ax,a,label,cm) in enumerate(zip(axs,[v/1000.,t],["Vp (km/s)","First-arrival time (s)"],["turbo","viridis"])):
        im=ax.imshow(a,extent=[0,5,5,0],aspect="equal",cmap=cm)
        if i==1:ax.contour(x/1000,z/1000,t,levels=16,colors="white",linewidths=.45,alpha=.65)
        for q in p:ax.plot(q[:,1]/1000,q[:,0]/1000,color="white",lw=1.35)
        ax.scatter(0,0,marker="*",c="#ef4039",edgecolors="black",s=130,zorder=5,clip_on=False)
        ax.scatter(np.full_like(depths,5.),depths/1000,marker="v",c="#8dd8ff",edgecolors="black",s=40,zorder=5,clip_on=False)
        # Analytic equal-depth circular ray for the surface endpoint only.
        xx=np.linspace(0,5000,301)
        zz=np.sqrt(R**2-(xx-2500.)**2)-2500.
        ax.plot(xx/1000,zz/1000,"--",color="#1b2027",lw=1.35,label="Analytic surface ray")
        ax.set(xlabel="Distance (km)",ylabel="Depth (km)",title=["(a) Linear velocity gradient","(b) Eikonal field + stream2d rays"][i])
        fig.colorbar(im,ax=ax,shrink=.78,label=label)
        ax.legend(loc="lower left",fontsize=9)
    fig.suptitle(f"PyEKFMM 2D reference | surface ray turns at {actual/1000:.3f} km (analytic {expected/1000:.3f} km)")
    args.output.parent.mkdir(parents=True,exist_ok=True)
    fig.savefig(args.output,dpi=180)
if __name__=="__main__":
    main()
