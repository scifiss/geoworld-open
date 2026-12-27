"""Bounded linear synthetic elastic contrast inversion and crosswell tomography."""
import numpy as np
from scipy.linalg import toeplitz
from scipy.ndimage import gaussian_filter
from scipy.sparse import coo_matrix, eye, vstack
from scipy.sparse.linalg import lsqr
from matplotlib.figure import Figure

def elastic_prestack(v,vs,rho,noise=.02,seed=19):
    nz,nx=v.shape; theta=np.deg2rad(np.arange(5,46,5)); ratio=.52
    G=np.column_stack([.5*(1+np.tan(theta)**2),-4*ratio**2*np.sin(theta)**2,.5-2*ratio**2*np.sin(theta)**2])
    t=np.arange(nz); q=(np.pi*.16*t)**2; B=toeplitz((1-2*q)*np.exp(-q))
    truth=np.stack([np.vstack([np.zeros((1,nx)),2*np.diff(a,axis=0)/(a[1:]+a[:-1])]) for a in (v,vs,rho)])
    # Fixed-background Aki-Richards, depth-sample convolution. No absolute elastic model.
    clean=np.einsum("ai,zk,ikx->azx",G,B,truth)
    sigma=max(float(np.sqrt(np.mean(clean**2))*noise),1e-9)
    d=clean+np.random.default_rng(seed).normal(0,sigma,clean.shape)
    ug,sg,vg=np.linalg.svd(G,full_matrices=False); ub,sb,vb=np.linalg.svd(B,full_matrices=False)
    lam=.045; sv=sg[:,None]*sb[None,:]
    transformed=np.einsum("ai,zk,azx->ikx",ug,ub,d)
    m=np.einsum("ij,kz,ikx->jzx",vg,vb,transformed*(sv/(sv**2+lam**2))[:,:,None])
    pred=np.einsum("ai,zk,ikx->azx",G,B,m)
    # Conditional Gaussian posterior diagonal under isotropic Gaussian prior with lambda=sigma/prior_std.
    std=np.sqrt(np.einsum("ij,kz,ik->jz",vg**2,vb**2,sigma**2/(sv**2+lam**2)))
    rmse=lambda a:float(np.sqrt(np.mean(a*a)))
    return dict(elastic_truth=truth,elastic_estimate=m,elastic_posterior_std=std,elastic_observed=d,elastic_predicted=pred,elastic_angles_deg=np.rad2deg(theta)),dict(residual_rms=rmse(d-pred),input_rms=rmse(d),contrast_rmse=[rmse(a-b) for a,b in zip(m,truth)],noise_sigma=sigma,regularization=lam,conditional_mean_std=[float(a.mean()) for a in std],prior_std=sigma/lam)

def tomography(v,h,noise=.02,seed=19):
    # Coarsen model for an explicitly straight-ray crosswell slowness inversion.
    from scipy.ndimage import zoom
    nz,nx=v.shape; nzc,nxc=14,18
    vc=zoom(v,(nzc/nz,nxc/nx),order=1)
    dz=h*(nz-1)/(nzc-1); dx=h*(nx-1)/(nxc-1)
    zs=np.linspace(0,(nzc-1)*dz,20); rays=[]
    row=[]; col=[]; val=[]
    for i,a in enumerate(zs):
        for j,b in enumerate(zs):
            n=len(rays); rays.append((i,j)); length=np.hypot((nxc-1)*dx,b-a)
            t=(np.arange(200)+.5)/200; iz=np.clip(np.rint((a+(b-a)*t)/dz).astype(int),0,nzc-1); ix=np.rint((nxc-1)*t).astype(int)
            count=np.bincount(iz*nxc+ix,minlength=nzc*nxc); k=np.flatnonzero(count)
            row.extend([n]*len(k)); col.extend(k); val.extend(count[k]*length/200)
    A=coo_matrix((val,(row,col)),shape=(len(rays),vc.size)).tocsr()
    true=1/vc.ravel(); clean=A@true; rng=np.random.default_rng(seed)
    sigma=max(noise*float(np.std(clean)),1e-8); d=clean+rng.normal(0,sigma,clean.shape)
    test=rng.permutation(len(rays))[:80]; train=np.setdiff1d(np.arange(len(rays)),test)
    prior=np.full(vc.size,1/np.median(vc)); At=A[train]; 
    # Regularized perturbation about constant slowness, physical path lengths in metres.
    rr=[]; cc=[]; vv=[]; k=0
    for z in range(nzc):
        for x in range(nxc):
            for zz,xx in [(z+1,x),(z,x+1)]:
                if zz<nzc and xx<nxc:
                    rr.extend([k,k]); cc.extend([z*nxc+x,zz*nxc+xx]); vv.extend([1,-1]); k+=1
    L=coo_matrix((vv,(rr,cc)),shape=(k,vc.size)).tocsr()
    damp=12.; smooth=65.
    system=vstack([At,damp*eye(vc.size),smooth*L]).tocsr()
    delta=lsqr(system,np.r_[d[train]-At@prior,np.zeros(vc.size+k)],atol=1e-8,btol=1e-8,iter_lim=300)[0]
    est=np.clip(prior+delta,1/5500,1/1300)
    rmse=lambda a:float(np.sqrt(np.mean(a*a)))
    return dict(tomo_truth=vc,tomo_start=(1/prior).reshape(vc.shape),tomo_vp=(1/est).reshape(vc.shape),tomo_observed=d,tomo_predicted=A@est,tomo_test_indices=test),dict(training_rays=len(train),holdout_rays=len(test),initial_holdout_rmse_s=rmse((A@prior-d)[test]),final_holdout_rmse_s=rmse((A@est-d)[test]),initial_velocity_rmse_m_s=rmse(1/prior-1/true),final_velocity_rmse_m_s=rmse(1/est-1/true),noise_sigma_s=sigma)

def inversion_figure(s,path,kind):
    fig=Figure(figsize=(12,7),layout="constrained")
    if kind=="elastic":
        ax=fig.subplots(2,3)
        for j,n in enumerate(["Vp","Vs","density"]):
            lim=max(np.max(np.abs(s["elastic_truth"][j])),np.max(np.abs(s["elastic_estimate"][j])),1e-12)
            for i,key in enumerate(["elastic_truth","elastic_estimate"]):
                im=ax[i,j].imshow(s[key][j],cmap="RdBu_r",vmin=-lim,vmax=lim,aspect="auto"); ax[i,j].set_title(("True " if i==0 else "Inverted ")+n+" contrast"); fig.colorbar(im,ax=ax[i,j],shrink=.7)
    else:
        ax=fig.subplots(1,3)
        for a,key,t in zip(ax,["tomo_truth","tomo_start","tomo_vp"],["True Vp","Starting Vp","Crosswell tomography"]):
            im=a.imshow(s[key],aspect="auto",vmin=s["tomo_truth"].min(),vmax=s["tomo_truth"].max()); a.set_title(t); fig.colorbar(im,ax=a,shrink=.7)
    fig.savefig(path,dpi=130)
