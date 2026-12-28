"""2-D isotropic pyekfmm eikonal modeling and stream2d raypaths."""
import numpy as np
from scipy.ndimage import map_coordinates
from matplotlib.figure import Figure
from .fmm_backend import eikonal_fields, backend_metadata

def fast_marching(v,h,sx):
    """Compatibility wrapper for one surface source."""
    return eikonal_fields(v,h,[[sx,0.]])[0]

def trace_ray(t,h,sx,rx,rz=0.,sz=0.,velocity=None,gradients=None):
    """Trace receiver -> source using PyEKFMM's Fig. 4 stream2d convention.

    t and velocity are (z,x), coordinates in metres. stream2d expects
    gradient arrays (x,z), one-based fractional receiver grid coordinates,
    and returns one-based vertices. Only keep rays that actually approach
    the source; do not blindly append a source to a failed streamline.
    """
    from pyekfmm import stream2d
    t=np.asarray(t,dtype=float); nz,nx=t.shape
    target=np.array([sz,sx],dtype=float); start=np.array([rz,rx],dtype=float)
    extent=(np.array(t.shape)-1)*h
    if not np.isfinite([*target,*start,h]).all() or h<=0 or np.any(target<0) or np.any(start<0) or np.any(target>extent+1e-8) or np.any(start>extent+1e-8):
        raise ValueError("Ray endpoints must lie inside the traveltime grid.")
    # Fig. 4: x,z array ordering and negative gradient. Isotropic spacing
    # means the common gradient scale cancels in the streamline direction.
    tx,tz=np.gradient(t.T) if gradients is None else gradients
    d=h/1000.
    raw,nverts=stream2d(-tx,-tz,d,d,rx/h+1.,rz/h+1.,
                        step=.5*d,maxvert=8*(nx+nz))
    raw=np.asarray(raw)
    if raw.shape!=(2,nverts) or nverts<2 or not np.isfinite(raw).all():return None
    p=(raw.T[:,::-1]-1.)*h  # convert (x,z) grid -> (z,x) metres
    if np.linalg.norm(p[0]-start)>1e-6*h or np.any(p< -1e-6*h) or np.any(p>extent+1e-6*h):return None
    p=np.clip(p,0.,extent)
    near=np.flatnonzero(np.linalg.norm(p-target,axis=1)<=h)
    if not len(near):return None
    # Trim only once the streamline really reached a one-cell neighborhood.
    p=np.vstack((p[:near[0]+1],target))
    p[0]=start
    if velocity is not None:
        # Independent physical consistency check: compare path integral of
        # slowness against the eikonal receiver time; allow grid-scale error.
        integrated=ray_time(p,velocity,h)
        observed=float(map_coordinates(t,(start/h).reshape(2,1),order=1,mode="nearest",prefilter=False)[0])
        tolerance=max(4*h/float(np.min(velocity)),.05*observed)
        if abs(integrated-observed)>tolerance:return None
    return p

def ray_time(p,v,h):
    """Midpoint slowness integral (s) for an approximate ray in metres."""
    delta=np.diff(p,axis=0)
    mid=(p[:-1]+p[1:])/(2*h)
    # Interpolate slowness, not velocity, for the line integral.
    slow=map_coordinates(1./np.asarray(v,dtype=float),mid.T,order=1,mode="nearest",prefilter=False)
    return float(np.sum(np.linalg.norm(delta,axis=1)*slow))

def pack_rays(paths):
    lens=np.array([len(p) for p in paths],dtype=int)
    rays=np.zeros((len(paths),max(lens,default=0),2))
    for k,p in enumerate(paths):rays[k,:len(p)]=p;rays[k,len(p):]=p[-1]
    return rays,lens

def surface_first_arrival(v,h,source_count=20,receiver_count=60,x0=0.,z0=0.):
    v=np.asarray(v,dtype=float)
    if v.ndim!=2 or min(v.shape)<2 or not np.isfinite(v).all() or np.any(v<=0) or h<=0:
        raise ValueError("Expected finite positive two-dimensional Vp and grid spacing.")
    if not 2<=source_count<=32 or not 2<=receiver_count<=96:raise ValueError("Counts outside bounded survey.")
    # Uniform physical stations need not lie on the original grid. Refine
    # isotropically with linear interpolation, preserving model extent.
    nz,nx=v.shape; factor=max(2,int(np.ceil((max(source_count,receiver_count)-1)/(nx-1))))
    if factor>6:raise ValueError("Model too narrow for requested bounded survey.")
    x=np.linspace(0,(nx-1)*h,(nx-1)*factor+1);z=np.linspace(0,(nz-1)*h,(nz-1)*factor+1)
    if len(x)*len(z)>90000:raise ValueError("Refined eikonal grid exceeds bounded reference size.")
    zz,xx=np.meshgrid(z/h,x/h,indexing="ij")
    vp=map_coordinates(v,[zz,xx],order=1,mode="nearest",prefilter=False)
    dh=h/factor; src=np.linspace(0,x[-1],source_count); rec=np.linspace(0,x[-1],receiver_count)
    fields=eikonal_fields(vp,dh,np.column_stack((src,np.zeros_like(src))))
    times=np.stack([np.interp(rec,x,t[0]) for t in fields])
    offsets=np.abs(src[:,None]-rec[None,:]);times[offsets<1e-8]=0.
    select=np.unique(np.linspace(0,source_count-1,5,dtype=int)); ray_index=[];paths=[]; defects=[];attempted=0
    for i in select:
        gradients=np.gradient(fields[i].T)
        for j in np.unique(np.linspace(0,receiver_count-1,7,dtype=int)):
            if offsets[i,j]<dh:continue
            attempted+=1
            p=trace_ray(fields[i],dh,src[i],rec[j],velocity=vp,gradients=gradients)
            if p is not None:
                defects.append(ray_time(p,vp,dh)-times[i,j])
                paths.append(p+np.array([z0,x0]));ray_index.append([i,j])
    rays,lens=pack_rays(paths)
    # Separately labeled, virtual in-model endpoints, like Fig. 4. These are
    # diagnostic streamline probes of the computed fields, NOT survey pairs.
    diagnostic_paths=[];diagnostic_sources=[];diagnostic_endpoints=[];diagnostic_attempted=0
    for i in (0,source_count//2):
        gradients=np.gradient(fields[i].T)
        for rz in z[-1]*np.array([.2,.4,.6,.8,1.]):
            rx=x[-1]
            diagnostic_attempted+=1
            p=trace_ray(fields[i],dh,src[i],rx,rz=rz,velocity=vp,gradients=gradients)
            if p is not None:
                diagnostic_paths.append(p+np.array([z0,x0]))
                diagnostic_sources.append(i);diagnostic_endpoints.append([rz+z0,rx+x0])
    diagnostic_rays,diagnostic_lengths=pack_rays(diagnostic_paths)
    base=offsets/float(np.mean(v[0]))
    result=dict(tt_vp=vp,tt_x_m=x+x0,tt_z_m=z+z0,tt_sources_x_m=src+x0,tt_receivers_x_m=rec+x0,
                tt_fields_s=fields,tt_arrivals_s=times,tt_reference_s=base,tt_rays_zx_m=rays,
                tt_ray_lengths=lens,tt_ray_pairs=np.asarray(ray_index,dtype=int).reshape(-1,2),
                tt_ray_time_error_s=np.asarray(defects,dtype=float),
                tt_diagnostic_rays_zx_m=diagnostic_rays,tt_diagnostic_ray_lengths=diagnostic_lengths,
                tt_diagnostic_source_indices=np.asarray(diagnostic_sources,dtype=int),
                tt_diagnostic_endpoints_zx_m=np.asarray(diagnostic_endpoints,dtype=float).reshape(-1,2))
    metrics=dict(**backend_metadata(),ray_method="pyekfmm.stream2d (Fig. 4 convention; checked source termination and slowness integral)",ray_step_m=.5*dh,geometry="Uniform surface stations, flat top boundary",
        sources=source_count,receivers=receiver_count,traveltime_pairs=int(times.size),grid_spacing_m=dh,
        grid_shape_z_x=list(vp.shape),min_traveltime_s=float(times.min()),max_traveltime_s=float(times.max()),
        rms_difference_from_surface_mean_velocity_s=float(np.sqrt(np.mean((times-base)**2))),
        surface_reference_velocity_m_s=float(np.mean(v[0])),representative_ray_count=len(paths),representative_ray_attempts=attempted,
        representative_ray_rejected=attempted-len(paths),
        representative_ray_rms_time_error_s=float(np.sqrt(np.mean(np.square(defects)))) if defects else None,
        diagnostic_ray_count=len(diagnostic_paths),diagnostic_ray_attempts=diagnostic_attempted,
        diagnostic_rays_are_survey_pairs=False,
        max_ray_depth_below_surface_m=float(max((p[:,0].max()-z0 for p in paths),default=0.)),
        interpretation="First arrivals minimize accumulated slowness; faster zones can attract refracted paths, slower zones can delay arrivals. Surface-only geometry may provide limited deep illumination. Virtual subsurface diagnostic rays are not acquired source-receiver pairs. The homogeneous reference uses mean surface Vp, not an inverted model.")
    return result,metrics

def traveltime_figure(s,path):
    x,z=s["tt_x_m"],s["tt_z_m"]; src,rec=s["tt_sources_x_m"],s["tt_receivers_x_m"]
    v=s["tt_vp"];t=s["tt_fields_s"];a=s["tt_arrivals_s"];base=s["tt_reference_s"]
    fig=Figure(figsize=(13.2,8.2),layout="constrained");axs=fig.subplots(2,3)
    ext=[x[0],x[-1],z[-1],z[0]]
    def model(ax,title):
        im=ax.imshow(v,extent=ext,aspect="auto",cmap="turbo")
        ax.set(title=title,xlabel="Distance (m)",ylabel="Depth (m)")
        return im
    im=model(axs[0,0],"P-wave velocity and acquisition")
    axs[0,0].scatter(rec,np.full_like(rec,z[0]),marker="v",s=12,c="white",edgecolors="black",linewidths=.35,label="Receivers",clip_on=False)
    axs[0,0].scatter(src,np.full_like(src,z[0]),marker="*",s=28,c="red",edgecolors="black",linewidths=.35,label="Sources",clip_on=False)
    axs[0,0].legend(loc="lower right",fontsize=7);fig.colorbar(im,ax=axs[0,0],label="Vp (m/s)",shrink=.8)
    for ax,i in zip(axs[0,1:],(0,len(src)//2)):
        im=ax.imshow(t[i],extent=ext,aspect="auto",cmap="viridis")
        ax.contour(x,z,t[i],levels=12,colors="white",linewidths=.45,alpha=.75)
        ax.scatter(src[i],z[0],marker="*",c="red",s=55,clip_on=False)
        # Dashed paths are virtual endpoint diagnostics, not actual surface
        # receivers. Keep the actual survey ray panel strictly separate.
        for p,n,si,endpoint in zip(s.get("tt_diagnostic_rays_zx_m",[]),s.get("tt_diagnostic_ray_lengths",[]),
                                    s.get("tt_diagnostic_source_indices",[]),s.get("tt_diagnostic_endpoints_zx_m",[])):
            if si!=i:continue
            ax.plot(p[:n,1],p[:n,0],"--",color="#ffde74",lw=1.15)
            ax.scatter(endpoint[1],endpoint[0],marker="v",s=17,color="#ffde74",edgecolors="#333333",linewidths=.35,clip_on=False)
        ax.set(title=f"Source {i+1}: field + virtual diagnostic rays",xlabel="Distance (m)",ylabel="Depth (m)")
        fig.colorbar(im,ax=ax,label="Time (s)",shrink=.8)
    max_depth=float(max((p[:n,0].max()-z[0] for p,n in zip(s["tt_rays_zx_m"],s["tt_ray_lengths"])),default=0.))
    model(axs[1,0],f"Surface survey rays ({len(s['tt_ray_lengths'])}; depth {max_depth:.0f} m)")
    from matplotlib import patheffects
    for p,n in zip(s["tt_rays_zx_m"],s["tt_ray_lengths"]):
        axs[1,0].plot(p[:n,1],p[:n,0],color="#fff2ba",lw=1.0,alpha=.85,clip_on=False,
                      path_effects=[patheffects.withStroke(linewidth=1.6,foreground="#222222")])
    axs[1,0].set_ylim(z[-1],z[0]-.027*(z[-1]-z[0]))
    axs[1,0].scatter(src,np.full_like(src,z[0]),marker="*",c="red",s=18,clip_on=False)
    for ax,arr,title,cm in [(axs[1,1],a,"First-arrival matrix","viridis"),(axs[1,2],a-base,"Difference from homogeneous reference","RdBu_r")]:
        kw={}
        if cm=="RdBu_r":
            lim=max(float(np.abs(arr).max()),1e-8);kw=dict(vmin=-lim,vmax=lim)
        im=ax.imshow(arr,aspect="auto",origin="lower",extent=[.5,len(rec)+.5,.5,len(src)+.5],cmap=cm,**kw)
        ax.set(title=title,xlabel="Receiver index",ylabel="Source index");fig.colorbar(im,ax=ax,label="Time (s)",shrink=.8)
    fig.savefig(path,dpi=155)
