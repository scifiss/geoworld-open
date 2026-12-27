"""Heterogeneous graph-traveltime prestack Kirchhoff reference, not FMM."""
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.ndimage import gaussian_filter
from matplotlib.figure import Figure
from .kirchhoff_depth import wavelet, convolve, indices
from .research_model import reflectivity

def times(v,h,stations):
    nz,nx=v.shape; ids=np.arange(nz*nx).reshape(v.shape); sl=1/v
    row=[]; col=[]; weights=[]
    # Symmetric 16-direction local graph. Edge time integrates endpoint slowness.
    for dz,dx in [(0,1),(1,0),(1,1),(1,-1),(1,2),(1,-2),(2,1),(2,-1)]:
        a=(slice(max(0,-dz),min(nz,nz-dz)),slice(max(0,-dx),min(nx,nx-dx)))
        b=(slice(max(0,dz),min(nz,nz+dz)),slice(max(0,dx),min(nx,nx+dx)))
        i,j=ids[a].ravel(),ids[b].ravel(); w=(sl[a]+sl[b]).ravel()/2*h*np.hypot(dz,dx)
        row.extend([i,j]); col.extend([j,i]); weights.extend([w,w])
    graph=coo_matrix((np.concatenate(weights),(np.concatenate(row),np.concatenate(col))),shape=(v.size,v.size)).tocsr()
    return dijkstra(graph,directed=False,indices=np.asarray(stations)).reshape(len(stations),nz,nx)

def prestack(v,rho,h,freq=15.,migration_v=None):
    nz,nx=v.shape; stations=np.arange(2,nx-2,2); shots=np.unique(np.linspace(0,len(stations)-1,7).astype(int))
    pairs=np.array([(i,j) for i in shots for j in range(len(stations)) if abs(stations[i]-stations[j])<=nx*.55])
    true=times(v,h,stations); smooth=gaussian_filter(v,5) if migration_v is None else migration_v; approx=times(smooth,h,stations)
    dt=.0025; nt=int(np.ceil((2*max(true.max(),approx.max())+.35)/dt))+1
    if nt>2400: raise ValueError("Prestack recording too long.")
    r=reflectivity(v,rho); d=np.zeros((len(pairs),nt)); wav=wavelet(freq,dt)
    # Distinct source and receiver times; same graph in matched migration.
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
    return dict(prestack_data=d,prestack_pairs=stations[pairs],prestack_dt=np.array(dt),prestack_matched=p,prestack_smooth=q,prestack_candidate=q,prestack_reference=r),dict(traces=len(pairs),shots=len(shots),nonzero_offset_traces=int(np.sum(pairs[:,0]!=pairs[:,1])),matched_cosine=cos(p),smooth_cosine=cos(q) if migration_v is None else None,candidate_cosine=cos(q),candidate_model="smooth truth" if migration_v is None else "FWI estimate",dt_s=dt,graph_directions=16)

def plot_prestack(s,path):
    fig=Figure(figsize=(11,7),layout="constrained"); ax=fig.subplots(2,2)
    for a,q,t in zip(ax.ravel(),[s["prestack_reference"],s["prestack_data"].T,s["prestack_matched"],s["prestack_smooth"]],
                      ["Signed reflectivity","Prestack traces (source/receiver pairs)","Matched graph velocity migration","Candidate graph velocity migration"]):
        clip=max(np.percentile(np.abs(q),99),np.max(np.abs(q))*.05,1e-12); a.imshow(q,cmap="RdBu_r",vmin=-clip,vmax=clip,aspect="auto"); a.set_title(t); a.set_xlabel("Trace or x index"); a.set_ylabel("Time sample or z index")
    fig.savefig(path,dpi=130)
