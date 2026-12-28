from __future__ import annotations
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
import sys
import imageio
import os
import matplotlib.animation as animation
from matplotlib.ticker import FormatStrFormatter


def plot3d(
    array,
    ids=None,
    size=8,
    width=2,
    ax=None,
    fig=None,
    recs=None,
    sous=None,
    fig_name=None,
    cbar_label='Value',
    horizons=None,
    bounds=None,
    xlabel='CDP',
    ylabel='Inline',
    zlabel='Time (s)',
    show=False,
    barloc=[0.92, 0.15, 0.02, 0.7],
    fontlabel=14,
    labelpad=20,
    flabel=None,
    title='result',
    titlepad=30,
    **kwargs
):
    """
    Plot three orthogonal slices from a 3D array.

    Expected array shape:
        array[nt, n_inline, n_cdp]

    bounds:
        [cdp_min, cdp_max, inline_min, inline_max, t_min, t_max]
    """

    nt, n_inline, n_cdp = array.shape

    if ids is None:
        ids = [n_cdp // 2, n_inline // 2, nt // 2]

    ix, iy, iz = ids

    if bounds is None:
        x = np.arange(n_cdp)
        y = np.arange(n_inline)
        z = np.arange(nt)
    else:
        cdp_min, cdp_max, inline_min, inline_max, t_min, t_max = bounds
        x = np.linspace(cdp_min, cdp_max, n_cdp)
        y = np.linspace(inline_min, inline_max, n_inline)
        z = np.linspace(t_min, t_max, nt)

    if fig is None:
        fig = plt.figure(figsize=(8, 6))

   
    if ax is not None:
        subplot_spec = ax.get_subplotspec()
        ax.remove()

        gs = matplotlib.gridspec.GridSpecFromSubplotSpec(
            size,
            size,
            subplot_spec=subplot_spec,
            wspace=0.05,
            hspace=0.05
        )
    else:
        gs = matplotlib.gridspec.GridSpec(
            size,
            size,
            wspace=0.05,
            hspace=0.05
        )

    main_end = size - width

    # =========================
    # Top-left: CDP-Inline slice
    # =========================
    ax0 = fig.add_subplot(gs[0:main_end, 0:main_end])

    im0 = ax0.imshow(
        array[iz],
        extent=[x.min(), x.max(), y.max(), y.min()] if bounds is not None else None,
        **kwargs
    )

    if horizons is not None:
        ax0.imshow(horizons[iz], cmap='jet', alpha=0.5)

    ax0.hlines(y[iy], x.min(), x.max(), linestyles='--', color='black')
    ax0.vlines(x[ix], y.min(), y.max(), linestyles='--', color='black')

    ax0.set_xlabel(xlabel,fontsize=fontlabel)
    ax0.set_ylabel(ylabel,fontsize=fontlabel)
    ax0.tick_params(axis='both', labelsize=fontlabel)
    ax0.xaxis.set_ticks_position('top')
    ax0.xaxis.set_label_position('top')

    # =========================
    # Right: Time-Inline slice
    # =========================
    ax1 = fig.add_subplot(gs[0:main_end, main_end:size])

    ax1.imshow(
        array[:, :, ix].T,
        extent=[z.min(), z.max(), y.max(), y.min()] if bounds is not None else None,
        **kwargs
    )

    if horizons is not None:
        ax1.imshow(horizons[:, :, ix].T, cmap='jet', alpha=0.5)

    ax1.hlines(y[iy], z.min(), z.max(), linestyles='--', color='black')
    ax1.vlines(z[iz], y.min(), y.max(), linestyles='--', color='black')

    ax1.set_xlabel(zlabel,fontsize=fontlabel)
    ax1.set_ylabel(ylabel,fontsize=fontlabel)
    ax1.tick_params(axis='both', labelsize=fontlabel)
    ax1.yaxis.set_ticks_position('right')
    ax1.yaxis.set_label_position('right')

    # =========================
    # Bottom: CDP-Time slice
    # =========================
    ax2 = fig.add_subplot(gs[main_end:size, 0:main_end])

    ax2.imshow(
        array[:, iy, :],
        extent=[x.min(), x.max(), z.max(), z.min()] if bounds is not None else None,
        **kwargs
    )

    if horizons is not None:
        ax2.imshow(horizons[:, iy, :], cmap='jet', alpha=0.5)

    ax2.hlines(z[iz], x.min(), x.max(), linestyles='--', color='black')
    ax2.vlines(x[ix], z.min(), z.max(), linestyles='--', color='black')

    ax2.set_xlabel(xlabel,fontsize=fontlabel)
    ax2.set_ylabel(zlabel,fontsize=fontlabel)
    ax2.tick_params(axis='both', labelsize=fontlabel)

    # =========================
    # Colorbar
    # =========================
    cbar = fig.colorbar(
    im0,
    ax=[ax0, ax1, ax2],
    orientation='vertical',
    fraction=0.045,
    pad=0.04
    )      
    cbar.ax.set_position(barloc)
    cbar.set_label(cbar_label, rotation=270, labelpad=labelpad,fontsize=fontlabel)

    # colorbar tick font size
    cbar.ax.tick_params(
    labelsize=fontlabel)

    if recs is not None:
        ax0.scatter(recs[0], recs[1], c='yellow', marker='v')

    if sous is not None:
        ax0.scatter(sous[0], sous[1], c='black', marker='*')

    if fig_name is not None:
        plt.savefig(fig_name, dpi=300, bbox_inches='tight')

    if flabel is not None:
        ax0.text(
            0.02,0.95,
            flabel,
            transform=ax0.transAxes,
            fontsize=18,
            fontweight='bold',
            va='top',
            ha='left'
        )
    if title is not None:
        ax0.set_title(
        title,
        fontsize=fontlabel + 2,
        fontweight='normal',
        y=0.98,
        pad=titlepad
        )

    if show:
        plt.show()



