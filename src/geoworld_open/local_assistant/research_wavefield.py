"""Bounded 2-D constant-density acoustic Deepwave reference forward model."""
from importlib.metadata import version
import numpy as np
from scipy.ndimage import map_coordinates
from matplotlib.figure import Figure

def wavefield_forward(v,h,source_count=20,receiver_count=60,frequency_hz=12.,duration_s=1.2,x0=0.,z0=0.):
    try:
        import torch
        import deepwave
    except ImportError as exc:
        raise RuntimeError("Deepwave wavefield modeling requires PyTorch and Deepwave: python -m pip install torch deepwave==0.0.22") from exc
    v=np.asarray(v,dtype=float)
    if v.ndim!=2 or min(v.shape)<2 or not np.isfinite(v).all() or np.any(v<=0) or not np.isfinite(h) or h<=0:
        raise ValueError("Expected finite positive 2-D Vp and grid spacing.")
    if not (2<=source_count<=32 and 2<=receiver_count<=96 and 6<=frequency_hz<=22 and .6<=duration_s<=2.):
        raise ValueError("Survey, frequency or recording duration outside bounded reference.")
    nz,nx=v.shape
    # Resolve the shortest design wavelength (2.5 times peak frequency) with
    # at least six intervals, and ensure distinct surface stations.
    factor=max(1,int(np.ceil(15*frequency_hz*h/v.min())),
               int(np.ceil((max(source_count,receiver_count)-1)/(nx-1))))
    if factor>6:raise ValueError("Acoustic refinement exceeds bounded size; reduce frequency or station count.")
    dh=h/factor
    xx=np.arange((nx-1)*factor+1)*dh; zz=np.arange((nz-1)*factor+1)*dh
    nz,nx=len(zz),len(xx)
    if nz*nx>60000:raise ValueError("Refined acoustic grid exceeds 60,000 nodes.")
    zgrid,xgrid=np.meshgrid(zz/h,xx/h,indexing="ij")
    vp=map_coordinates(v,[zgrid,xgrid],order=1,prefilter=False,mode="nearest")
    # Align each station to a unique actual propagation-grid location.
    src=np.rint(np.linspace(0,nx-1,source_count)).astype(int)
    rec=np.rint(np.linspace(0,nx-1,receiver_count)).astype(int)
    if len(np.unique(src))!=source_count or len(np.unique(rec))!=receiver_count:raise ValueError("Stations overlap.")
    dt=min(.001,.4*dh/float(vp.max()))
    nt=int(np.ceil(duration_s/dt))+1
    if nt>5000 or source_count*receiver_count*nt>16_000_000:
        raise ValueError("Recording exceeds bounded acoustic memory budget.")
    time=np.arange(nt)*dt
    # Shot at the first quarter is used for a three-snapshot sequence.
    shot_index=source_count//4
    other_index=min(source_count-1,max(shot_index+1,3*source_count//4))
    interval=max(1,int(round(.1*duration_s/dt)))
    wanted={2*interval,3*interval,4*interval}
    snapshots={}
    def capture(state):
        if state.step in wanted:
            snapshots[state.step]=state.get_wavefield("wavefield_0",view="inner")[shot_index].detach().cpu().numpy().copy()
    velocity=torch.tensor(vp,dtype=torch.float32,device="cpu")
    sources=torch.tensor(np.stack([np.zeros_like(src),src],axis=1)[:,None,:],dtype=torch.long)
    receivers=torch.tensor(np.broadcast_to(np.stack([np.zeros_like(rec),rec],axis=1),(source_count,receiver_count,2)).copy(),dtype=torch.long)
    peak=1.5/frequency_hz
    wavelet=deepwave.wavelets.ricker(frequency_hz,nt,dt,peak)
    amp=wavelet.reshape(1,1,-1).repeat(source_count,1,1).contiguous()
    pml=20; accuracy=8
    # Bound threads and restore the previous setting, even on failure.
    old_threads=torch.get_num_threads()
    try:
        torch.set_num_threads(min(4,old_threads))
        with torch.no_grad():
            out=deepwave.scalar(velocity,dh,dt,source_amplitudes=amp,
                    source_locations=sources,receiver_locations=receivers,
                    accuracy=accuracy,pml_width=pml,pml_freq=frequency_hz,
                    max_vel=float(vp.max()),forward_callback=capture,callback_frequency=interval)
            gather=out[-1].detach().cpu().numpy().copy()
    finally:
        torch.set_num_threads(old_threads)
    if set(snapshots)!=wanted:raise RuntimeError("Deepwave did not return all requested snapshot times.")
    frames=np.stack([snapshots[i] for i in sorted(wanted)])
    if (gather.shape!=(source_count,receiver_count,nt) or frames.shape!=(3,nz,nx)
        or not np.isfinite(gather).all() or not np.isfinite(frames).all() or not np.any(gather)):
        raise RuntimeError("Deepwave returned invalid wavefield or receiver data.")
    result=dict(dw_vp=vp,dw_x_m=xx+x0,dw_z_m=zz+z0,dw_source_x_m=xx[src]+x0,
                dw_receiver_x_m=xx[rec]+x0,dw_time_s=time,dw_source_wavelet=wavelet.detach().cpu().numpy(),
                dw_data=gather,dw_snapshots=frames,dw_snapshot_times_s=np.array(sorted(wanted))*dt,
                dw_snapshot_shot_index=np.array(shot_index),dw_comparison_shot_index=np.array(other_index))
    metrics=dict(solver="deepwave.scalar",deepwave_version=version("deepwave"),torch_version=str(torch.__version__),
        device="cpu",physics="2-D constant-density acoustic scalar pressure; no free surface or elastic modes",
        boundary="20-grid-point absorbing PML on all four boundaries",accuracy_order=accuracy,
        source_count=source_count,receiver_count=receiver_count,traces=int(source_count*receiver_count),time_samples=nt,
        grid_shape_z_x=[nz,nx],grid_spacing_m=dh,original_grid_spacing_m=h,refinement_factor=factor,
        design_points_per_wavelength=float(vp.min()/(2.5*frequency_hz*dh)),
        dt_s=dt,recording_end_s=float(time[-1]),frequency_hz=frequency_hz,source_peak_time_s=peak,
        snapshot_times_s=result["dw_snapshot_times_s"].tolist(),snapshot_shot_index=shot_index,
        source_receiver_depth_m=z0,amplitude_units="arbitrary (unit Ricker source)",
        data_max_abs=float(np.abs(gather).max()),data_rms=float(np.sqrt(np.mean(gather.astype(float)**2))))
    return result,metrics

def wavefield_figure(s,path):
    x,z=s["dw_x_m"],s["dw_z_m"]; src=s["dw_source_x_m"]; rec=s["dw_receiver_x_m"]
    v=s["dw_vp"]; frames=s["dw_snapshots"]; time=s["dw_time_s"]; data=s["dw_data"]
    k=int(s["dw_snapshot_shot_index"]); j=int(s["dw_comparison_shot_index"])
    fig=Figure(figsize=(13.6,8.3),layout="constrained")
    axs=fig.subplots(2,3); ext=[x[0],x[-1],z[-1],z[0]]
    ax=axs[0,0]; im=ax.imshow(v,extent=ext,aspect="auto",cmap="turbo")
    ax.scatter(rec,np.full_like(rec,z[0]),marker="v",c="white",edgecolor="black",linewidth=.35,s=15,label="Receivers",clip_on=False)
    ax.scatter(src,np.full_like(src,z[0]),marker="*",c="#e63b36",edgecolor="black",linewidth=.35,s=26,label="Sources",clip_on=False)
    ax.set(title="(a) P-wave velocity and acquisition",xlabel="Distance (m)",ylabel="Depth (m)")
    ax.legend(loc="lower right",fontsize=8); fig.colorbar(im,ax=ax,label="Vp (m/s)",shrink=.8)
    # Shared symmetric display scale across the three physical snapshots.
    scale=max(float(np.percentile(np.abs(frames),99.)),1e-20)
    for i,ax in enumerate([axs[0,1],axs[0,2],axs[1,0]]):
        im=ax.imshow(frames[i]/scale,extent=ext,aspect="auto",cmap="RdBu_r",vmin=-1,vmax=1)
        ax.scatter(src[k],z[0],marker="*",c="#e63b36",edgecolor="black",s=65,linewidth=.5,clip_on=False)
        ax.set(title=f"({'bcd'[i]}) Shot {k+1}: t = {s['dw_snapshot_times_s'][i]:.3f} s",xlabel="Distance (m)",ylabel="Depth (m)")
        fig.colorbar(im,ax=ax,label="Scaled pressure",shrink=.8)
    # Both shot gathers use the same robust display scale; no per-trace gain.
    clip=max(float(np.percentile(np.abs(data[[k,j]]),98.)),1e-20)
    for i,(ax,si) in enumerate(zip(axs[1,1:],[k,j])):
        # Actual receiver positions are not exactly equidistant after grid snap.
        ax.pcolormesh(rec,time,data[si].T/clip,cmap="gray",vmin=-1,vmax=1,shading="nearest")
        ax.invert_yaxis(); ax.set(title=f"({'ef'[i]}) Shot gather {si+1} (x = {src[si]:.0f} m)",xlabel="Receiver distance (m)",ylabel="Time (s)")
        from matplotlib.cm import ScalarMappable
        from matplotlib.colors import Normalize
        fig.colorbar(ScalarMappable(norm=Normalize(-1,1),cmap="gray"),ax=ax,label="Scaled amplitude",shrink=.8)
    fig.savefig(path,dpi=180)
