"""Heterogeneous pyekfmm-traveltime prestack Kirchhoff reference."""
import numpy as np
from scipy.ndimage import gaussian_filter
from matplotlib.figure import Figure
from .kirchhoff_depth import wavelet, convolve, indices
from .research_model import reflectivity
from .fmm_backend import eikonal_fields, backend_metadata

def times(v,h,stations):
    stations=np.asarray(stations,dtype=float)
    return eikonal_fields(v,h,np.column_stack((stations*h,np.zeros_like(stations))))

def prestack(v,rho,h,freq=15.,migration_v=None):
    nz,nx=v.shape; stations=np.arange(2,nx-2,2); shots=np.unique(np.linspace(0,len(stations)-1,7).astype(int))
    pairs=np.array([(i,j) for i in shots for j in range(len(stations)) if abs(stations[i]-stations[j])<=nx*.55])
    true=times(v,h,stations); smooth=gaussian_filter(v,5) if migration_v is None else migration_v; approx=times(smooth,h,stations)
    dt=.0025; nt=int(np.ceil((2*max(true.max(),approx.max())+.35)/dt))+1
    if nt>2400: raise ValueError("Prestack recording too long.")
    r=reflectivity(v,rho); d=np.zeros((len(pairs),nt)); wav=wavelet(freq,dt)
    # Distinct source and receiver times; same eikonal operator in matched migration.
    for k,(i,j) in enumerate(pairs):
        t=true[i]+true[j]; ii,f,ok=indices(t,dt,nt)
        d[k]=np.bincount(ii[ok],weights=(r*(1-f))[ok],minlength=nt)+np.bincount(ii[ok]+1,weights=(r*f)[ok],minlength=nt)
    d=convolve(d,wav)
    def migrate(tt):
        out=np.zeros_like(r)
        for tr,(i,j) in zip(d,pairs):
            ii,f,ok=indices(tt[i]+tt[j],dt,nt); out+=((1-f)*tr[ii]+f*tr[ii+1])*ok
        return out
    p=migrate(true); q=migrate(approx)
    cos=lambda a:float(np.vdot(a,r)/max(np.linalg.norm(a)*np.linalg.norm(r),1e-20))
    return dict(prestack_data=d,prestack_pairs=stations[pairs],prestack_dt=np.array(dt),prestack_matched=p,prestack_smooth=q,prestack_candidate=q,prestack_reference=r),dict(traces=len(pairs),shots=len(shots),nonzero_offset_traces=int(np.sum(pairs[:,0]!=pairs[:,1])),matched_cosine=cos(p),smooth_cosine=cos(q) if migration_v is None else None,candidate_cosine=cos(q),candidate_model="smooth truth" if migration_v is None else "FWI estimate",dt_s=dt,**backend_metadata())

def plot_prestack(s,path):
    fig=Figure(figsize=(11,7),layout="constrained"); ax=fig.subplots(2,2)
    for a,q,t in zip(ax.ravel(),[s["prestack_reference"],s["prestack_data"].T,s["prestack_matched"],s["prestack_smooth"]],
                      ["Signed reflectivity","Prestack traces (source/receiver pairs)","Matched FMM velocity migration","Candidate FMM velocity migration"]):
        clip=max(np.percentile(np.abs(q),99),np.max(np.abs(q))*.05,1e-12); a.imshow(q,cmap="RdBu_r",vmin=-clip,vmax=clip,aspect="auto"); a.set_title(t); a.set_xlabel("Trace or x index"); a.set_ylabel("Time sample or z index")
    fig.savefig(path,dpi=130)
