"""Shared pyekfmm adapter for 2-D isotropic P-wave eikonal fields.

GeoWorld arrays use (z,x), distances in m, velocities in m/s, and times
in s. pyekfmm uses (x,y,z) in Fortran order; y is a singleton here.
Use km and km/s at the native boundary. Float32 coordinates are important
for the native multi-shot implementation.
"""
from importlib.metadata import version
import numpy as np

ORDER = 2

def backend_metadata():
    return {"solver": "pyekfmm.eikonal", "solver_version": version("pyekfmm"),
            "solver_order": ORDER}

def eikonal_fields(v, h, sources_xz):
    """Return one (z,x) traveltime field per source, shape (ns,nz,nx)."""
    v = np.asarray(v, dtype=np.float64)
    h = float(h)
    s = np.asarray(sources_xz, dtype=np.float64)
    if (v.ndim != 2 or min(v.shape) < 2 or not np.isfinite(v).all()
            or np.any(v <= 0) or not np.isfinite(h) or h <= 0):
        raise ValueError("Expected a finite positive 2-D velocity grid and spacing.")
    nz, nx = v.shape
    if (s.ndim != 2 or s.shape[1] != 2 or len(s) == 0
            or not np.isfinite(s).all() or np.any(s < 0)
            or np.any(s[:,0] > (nx-1)*h) or np.any(s[:,1] > (nz-1)*h)):
        raise ValueError("Sources must be finite (x,z) coordinates inside the grid.")
    try:
        import pyekfmm
    except ImportError as exc:
        raise RuntimeError("This operation requires pyekfmm. Install it in the GeoWorld environment: python -m pip install pyekfmm==0.0.9.0") from exc
    velocity = np.asfortranarray(v.T[:,None,:] / 1000., dtype=np.float32)
    xyz = np.asfortranarray(np.column_stack((s[:,0],np.zeros(len(s)),s[:,1])) / 1000., dtype=np.float32)
    # The one-shot API expects a 1-D vector, not shape (1,3).
    source = xyz[0].copy() if len(s) == 1 else xyz
    d = h / 1000.
    raw = pyekfmm.eikonal(velocity, xyz=source, ax=[0.,d,nx],
                         ay=[0.,d,1], az=[0.,d,nz], order=ORDER, verb=0)
    a = np.asarray(raw, dtype=np.float64)
    if a.size != len(s)*nz*nx or not np.isfinite(a).all() or np.any(a < -1e-6):
        raise RuntimeError("pyekfmm returned invalid traveltime fields.")
    # Native output is x-fast, then z, then source.
    return np.maximum(a.reshape(len(s),nz,nx),0.)
