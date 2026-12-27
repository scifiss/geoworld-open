"""Uncalibrated 3-D synthetic stratigraphy for LOCAL research only."""
import numpy as np
from scipy.ndimage import gaussian_filter
from matplotlib.figure import Figure

def build_volume(seed=17,nx=48,ny=12,nz=40,spacing_m=20.,fault_count=2):
    rng=np.random.default_rng(seed)
    z,y,x=np.indices((nz,ny,nx),dtype=float)
    # Noncrossing interfaces from positive, spatially varying thickness.
    lateral=rng.normal(size=(ny,nx))
    lateral=gaussian_filter(lateral,(2,4)); lateral/=max(lateral.std(),1e-9)
    fold=.045*nz*np.sin(2*np.pi*x/nx)*np.cos(np.pi*y/max(ny,1))
    shifted=z-fold
    fault=np.zeros_like(z,dtype=bool)
    for k in range(fault_count):
        plane=(k+1)*nx/(fault_count+1)+(.14 if k%2==0 else -.17)*(z-nz/2)+.12*(y-ny/2)
        signed=x-plane; throw=(.09+.035*k)*nz
        shifted-=throw*(signed>=0)*(1 if k%2==0 else -1)
        fault|=np.abs(signed)<=1.1
    h1=.25*nz+np.clip(lateral,-2,2)*.015*nz
    h2=h1+.23*nz+np.clip(lateral,-2,2)*.012*nz
    h3=h2+.25*nz
    facies=np.where(shifted<h1,0,np.where(shifted<h2,1,np.where(shifted<h3,0,2)))
    # Lenticular channel inside upper section, not a calibrated depositional simulator.
    lens=((x/nx-.48)/.31)**2+((y/max(ny,1)-.48)/.35)**2+((shifted/nz-.20)/.044)**2<1
    facies[lens]=1
    corr=gaussian_filter(rng.normal(size=z.shape),(1.4,2.,2.5))
    corr/=max(corr.std(),1e-12); corr=np.clip(corr,-2.5,2.5)
    vp=np.take([2350.,2850.,3850.],facies)*(1+.025*corr)
    vs=np.take([1200.,1500.,2100.],facies)*(1+.022*corr)
    rho=np.take([2250.,2400.,2650.],facies)*(1+.013*corr)
    phi=np.clip(np.take([.10,.27,.06],facies)+.013*corr,.01,.4)
    return dict(volume_vp=vp,volume_vs=vs,volume_rho=rho,volume_porosity=phi,volume_facies=facies.astype('int16'),
                volume_fault=fault.astype('uint8'),spacing_m=np.array(spacing_m),slice_y=np.array(ny//2),model_seed=np.array(seed),x_m=np.arange(nx)*spacing_m,y_m=np.arange(ny)*spacing_m,z_m=np.arange(nz)*spacing_m)

def section(state,key):
    return state["volume_"+key][:,int(state["slice_y"]),:]

def reflectivity(v,rho):
    imp=v*rho; r=np.zeros_like(v); r[1:]=(imp[1:]-imp[:-1])/(imp[1:]+imp[:-1]); return r

def model_figure(s,path):
    v=s["volume_vp"]; d=float(s["spacing_m"]); nz,ny,nx=v.shape
    fig=Figure(figsize=(12,7),layout="constrained"); axs=fig.subplots(2,2)
    for ax,a,title,extent in [(axs[0,0],v[:,ny//2,:],"Inline Vp (m/s)",[0,nx*d,nz*d,0]),
         (axs[0,1],v[:,:,nx//2],"Crossline Vp (m/s)",[0,ny*d,nz*d,0]),
         (axs[1,0],v[nz//2,:,:],"Depth slice Vp (m/s)",[0,nx*d,ny*d,0]),
         (axs[1,1],s["volume_facies"][:,ny//2,:],"Inline facies (synthetic labels)",[0,nx*d,nz*d,0])]:
        im=ax.imshow(a,aspect="auto",extent=extent); ax.set(title=title,xlabel="Distance (m)",ylabel="Depth / distance (m)"); fig.colorbar(im,ax=ax,shrink=.8)
    fig.savefig(path,dpi=130)

def import_legacy(path):
    """Resample a verified existing 2-D model to a bounded isotropic grid."""
    from scipy.interpolate import RegularGridInterpolator
    p=path/"arrays"; read=lambda k:np.load(p/(k+".npy"),allow_pickle=False)
    x,z=read("x_m"),read("z_m"); dx=max(float(np.ptp(x))/55,float(np.ptp(z))/47,float(np.median(np.diff(x))),float(np.median(np.diff(z))))
    if min(np.ptp(x),np.ptp(z))/dx<15: raise ValueError("Legacy section aspect ratio too extreme for bounded wave grid; build a research model.")
    xx=np.arange(int(np.ptp(x)/dx)+1)*dx+x[0]; zz=np.arange(int(np.ptp(z)/dx)+1)*dx+z[0]
    points=np.stack(np.meshgrid(zz,xx,indexing="ij"),axis=-1)
    s={}; 
    for key,name in [("vp","vp_m_s"),("vs","vs_m_s"),("rho","density_kg_m3")]:
        s["volume_"+key]=RegularGridInterpolator((z,x),read(name))(points)[:,None,:]
    s["volume_facies"]=np.full(s["volume_vp"].shape,-1,dtype="int16"); s["volume_fault"]=np.zeros_like(s["volume_facies"],dtype="uint8")
    s.update(spacing_m=np.array(dx),slice_y=np.array(0),x_m=xx,y_m=np.array([0.]),z_m=zz); return s
