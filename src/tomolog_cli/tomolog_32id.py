# #########################################################################
# Copyright (c) 2022, UChicago Argonne, LLC. All rights reserved.         #
#                                                                         #
# Copyright 2022. UChicago Argonne, LLC. This software was produced       #
# under U.S. Government contract DE-AC02-06CH11357 for Argonne National   #
# Laboratory (ANL), which is operated by UChicago Argonne, LLC for the    #
# U.S. Department of Energy. The U.S. Government has rights to use,       #
# reproduce, and distribute this software.  NEITHER THE GOVERNMENT NOR    #
# UChicago Argonne, LLC MAKES ANY WARRANTY, EXPRESS OR IMPLIED, OR        #
# ASSUMES ANY LIABILITY FOR THE USE OF THIS SOFTWARE.  If software is     #
# modified to produce derivative works, such modified software should     #
# be clearly marked, so as not to confuse it with the version available   #
# from ANL.                                                               #
#                                                                         #
# Additionally, redistribution and use in source and binary forms, with   #
# or without modification, are permitted provided that the following      #
# conditions are met:                                                     #
#                                                                         #
#     * Redistributions of source code must retain the above copyright    #
#       notice, this list of conditions and the following disclaimer.     #
#                                                                         #
#     * Redistributions in binary form must reproduce the above copyright #
#       notice, this list of conditions and the following disclaimer in   #
#       the documentation and/or other materials provided with the        #
#       distribution.                                                     #
#                                                                         #
#     * Neither the name of UChicago Argonne, LLC, Argonne National       #
#       Laboratory, ANL, the U.S. Government, nor the names of its        #
#       contributors may be used to endorse or promote products derived   #
#       from this software without specific prior written permission.     #
#                                                                         #
# THIS SOFTWARE IS PROVIDED BY UChicago Argonne, LLC AND CONTRIBUTORS     #
# "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT       #
# LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS       #
# FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL UChicago     #
# Argonne, LLC OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT,        #
# INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING,    #
# BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;        #
# LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER        #
# CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT      #
# LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN       #
# ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE         #
# POSSIBILITY OF SUCH DAMAGE.                                             #
# #########################################################################


import os
import uuid
from ast import literal_eval

import h5py
import numpy as np
import matplotlib
matplotlib.use('Agg')  # use non-GUI backend before importing pyplot
import matplotlib.pyplot as plt
from matplotlib_scalebar.scalebar import ScaleBar
from mpl_toolkits.axes_grid1 import make_axes_locatable
from scipy import ndimage
from PIL import Image

from tomolog_cli import utils
from tomolog_cli import log
from tomolog_cli import TomoLog
from tomolog_cli import cloud

__author__ = "Viktor Nikitin,  Francesco De Carlo"
__copyright__ = "Copyright (c) 2022, UChicago Argonne, LLC."
__docformat__ = 'restructuredtext en'
__all__ = ['TomoLog32ID', ]

FILE_NAME_PROJ1 = 'projection_google1.jpg'
FILE_NAME_3D = 'render3d.jpg'

# objective/resolution is the sample-plane pixel size; 32-ID stores it in nm.
UM_PER_UNIT = {'nm': 1e-3, 'um': 1.0, 'µm': 1.0, 'μm': 1.0, 'mm': 1e3}

# Slide layout in points (Google slide: 720 x 405): info + projection on the
# left, reconstruction grid in the middle, 3D render + recon settings on the
# right, full command line along the bottom.
# Dark theme: black slide, white text, light-blue headings
BACKGROUND = (0.0, 0.0, 0.0)
TEXT = (1.0, 1.0, 1.0)
HEADING = (0.55, 0.8, 1.0)
SCALEBAR = dict(length_fraction=0.25, location='lower right', color='white',
                box_color='black', box_alpha=0.5)

LEFT_X, LEFT_W = 8, 215
MID_X, MID_W = 232, 340
RIGHT_X, RIGHT_W = 580, 135

# tomocupy options worth showing next to the reconstruction (label, flag)
RECON_SETTINGS = [
    ('Rotation axis', 'rotation-axis'),
    ('Laminography angle', 'lamino-angle'),
    ('Algorithm', 'reconstruction-algorithm'),
    ('Filter', 'fbp-filter'),
    ('Stripe removal', 'remove-stripe-method'),
    ('Phase retrieval', 'retrieve-phase-method'),
    ('Phase alpha', 'retrieve-phase-alpha'),
    ('Binning', 'binning'),
]


class TomoLog32ID(TomoLog):
    '''
    Class to publish experiment meta data, tomography projection and reconstruction on a
    google slide document. Scale bars use the TXM sample-plane pixel size; the slide also
    carries a quick 3D render and the key reconstruction settings.
    '''

    def __init__(self, args):
        super().__init__(args)
        self.energy_key             = '/measurement/instrument/monochromator/energy'
        self.zone_plate_key         = '/measurement/instrument/zone_plate/outermost_zone_width'
        self.sample_name_key        = '/measurement/sample/name'
        self.phase_ring_setup_y_key = '/measurement/instrument/phase_ring/setup/y'
        self.detector_maker_key     = '/measurement/instrument/detector/manufacturer'
        self.detector_model_key     = '/measurement/instrument/detector/model'
        self.scintillator_key       = '/measurement/instrument/detection_system/scintillator/type'
        self.scint_thickness_key    = '/measurement/instrument/detection_system/scintillator/active_thickness'

        self.binning_rec = 1
        self.mct_resolution = -1        # nano-CT sample pixel size [µm]
        self.microct_resolution = -1    # micro-CT (exchange/data2) pixel size [µm]
        self.double_fov = False
        self.volume_size = 192          # read_recon keeps a ~192^3 copy for the 3D render
        self.file_name_proj1 = FILE_NAME_PROJ1
        self.file_name_3d = FILE_NAME_3D

    # ----- metadata -----
    def setup_resolutions(self):
        if self.args.pixel_size != -1 and self.args.magnification != -1:
            # --pixel-size/--magnification overrides are in µm
            self.mct_resolution = self.args.pixel_size / self.args.magnification
        else:
            value, unit = self.meta[self.resolution_key][:2]
            self.mct_resolution = float(value) * UM_PER_UNIT.get(str(unit or 'nm').strip(), 1e-3)
        self.microct_resolution = float(self.meta[self.pixel_size_key][0])
        log.info('Sample pixel size: %.4f um' % self.mct_resolution)

    def publish_descr(self, presentation_id, page_id):
        descr = super().publish_descr(presentation_id, page_id)
        descr += self.read_meta_item(
            "Energy: {self.meta[self.energy_key][0]:.02f} {self.meta[self.energy_key][1]}")
        descr += self.read_meta_item(
            "Zone plate: {self.meta[self.zone_plate_key][0]} {self.meta[self.zone_plate_key][1]} outermost zone")
        descr += self.read_meta_item(
            "Detector: {self.meta[self.detector_maker_key][0]} {self.meta[self.detector_model_key][0]}, "
            "binning {self.meta[self.binning_key][0]}")
        descr += self.read_meta_item(
            "Scintillator: {self.meta[self.scintillator_key][0]} "
            "{self.meta[self.scint_thickness_key][0]:g} {self.meta[self.scint_thickness_key][1]}")
        descr += self.read_meta_item(
            "Sample: {self.meta[self.sample_name_key][0]}")
        descr = descr[:-1]
        self.google_slide.create_textbox_with_bullets(
            presentation_id, page_id, descr, LEFT_W, 150, LEFT_X, 30, 7, TEXT)

    def publish_note(self, presentation_id, page_id):
        if self.args.note is not None:
            log.info('Publish note')
            self.google_slide.create_textbox_with_text(
                presentation_id, page_id, self.args.note, LEFT_W, 20, LEFT_X, 350, 8, TEXT)

    # ----- data -----
    def read_raw(self):
        log.info('Reading nanoCT projection')
        proj = []
        with h5py.File(self.args.file_name) as fid:
            proj.append(fid['exchange/data'][0][:])
            if 'exchange/data2' in fid:
                proj.append(fid['exchange/data2'][:])
                log.info('Reading microCT projection')
        return proj

    def read_recon(self):
        recon = super().read_recon()
        # Zernike phase contrast inverts the image; the phase ring sits at y≈0 when in
        try:
            ring_y = float(self.meta[self.phase_ring_setup_y_key][0])
        except (KeyError, TypeError, ValueError):
            ring_y = float('nan')
        if recon and abs(ring_y) < 1e-2:
            log.info('Phase ring in: inverting reconstruction contrast')
            recon = [-r for r in recon]
            if self.recon_volume is not None:
                self.recon_volume = -self.recon_volume
        return recon

    @staticmethod
    def recon_settings(rec_line):
        """Bullet lines for the key options of the tomocupy command line."""
        toks = rec_line.split()
        opts = {}
        for i, tok in enumerate(toks):
            if tok.startswith('--'):
                nxt = toks[i + 1] if i + 1 < len(toks) else ''
                opts[tok[2:]] = '' if nxt.startswith('--') else nxt
        lines = []
        for label, flag in RECON_SETTINGS:
            value = opts.get(flag)
            if value and value.lower() != 'none':
                lines.append(f'{label}: {value}')
        return '\n'.join(lines)

    # ----- plots -----
    def plot_projection(self, proj, fname, resolution=None):
        log.info('Plot projection')
        mmin, mmax = utils.find_min_max(proj)
        plt.style.use('dark_background')
        fig, ax = plt.subplots(figsize=(6, 4), constrained_layout=True)
        im = ax.imshow(np.clip(proj, mmin, mmax), cmap='gray')
        ax.axis('off')
        ax.add_artist(ScaleBar(self.mct_resolution if resolution is None else resolution,
                               'um', **SCALEBAR))
        cax = make_axes_locatable(ax).append_axes('right', size='4%', pad=0.05)
        fig.colorbar(im, cax=cax, format='%.1e')
        fig.savefig(fname, bbox_inches='tight', pad_inches=0.02, dpi=200)
        plt.close(fig)

    def plot_recon(self, recon, fname):
        log.info('Plot reconstruction')
        if self.args.min == self.args.max:
            self.args.min, self.args.max = utils.find_min_max(
                np.concatenate([r.ravel() for r in recon]))
        zooms = literal_eval(self.args.zoom)
        zooms = zooms if isinstance(zooms, list) else [zooms]
        names, pos = ['x', 'y', 'z'], [self.args.idx, self.args.idy, self.args.idz]
        px = self.mct_resolution * self.binning_rec
        # row heights follow each slice's aspect so the panels pack without gaps
        aspects = [r.shape[0] / r.shape[1] for r in recon]
        col_w = 4.2
        plt.style.use('dark_background')
        fig, axes = plt.subplots(3, len(zooms), squeeze=False, constrained_layout=True,
                                 figsize=(col_w * len(zooms) + 1.0, col_w * sum(aspects) + 0.8),
                                 gridspec_kw={'height_ratios': aspects})
        for k in range(3):
            for j, zoom in enumerate(zooms):
                s0, s1 = recon[k].shape
                crop = recon[k][s0//2 - s0//2//zoom:s0//2 + s0//2//zoom,
                                s1//2 - s1//2//zoom:s1//2 + s1//2//zoom]
                ax = axes[k, j]
                im = ax.imshow(crop, cmap='gray', vmin=self.args.min, vmax=self.args.max)
                ax.axis('off')
                ax.add_artist(ScaleBar(px, 'um', **SCALEBAR))
                if k == 0:
                    ax.set_title(f'zoom {zoom}x', fontsize=15)
                if j == 0:
                    ax.text(0.02, 0.98, f'{names[k]} = {pos[k]}', transform=ax.transAxes,
                            fontsize=14, color='white', va='top', ha='left',
                            bbox=dict(facecolor='black', alpha=0.6, pad=2, lw=0))
        fig.colorbar(im, ax=axes[:, -1], shrink=0.5, pad=0.02)
        fig.savefig(fname, bbox_inches='tight', pad_inches=0.02, dpi=150)
        plt.close(fig)

    def render_3d(self, vol, fname, size_px=480):
        """Oblique 3D view of the low-resolution copy gathered while reading
        the reconstruction: turned 35° about the vertical axis and tilted
        towards the viewer, rendered by front-to-back alpha compositing
        (material translucent, dense features bright)."""
        log.info('Render 3D view')
        lo, hi = np.percentile(vol, [1, 99.9])
        t = np.clip((vol - lo) / max(hi - lo, 1e-12), 0, 1).astype(np.float32)
        # tomocupy reconstructs a cylinder: blank the corners outside it, which
        # also lets the turn run without reshaping (nothing leaves the frame)
        ny, nx = t.shape[1:]
        yy, xx = np.ogrid[:ny, :nx]
        t[:, np.hypot(yy - (ny - 1) / 2, xx - (nx - 1) / 2) > 0.48 * min(ny, nx)] = 0
        inside = t[t > 0]
        thr = np.percentile(inside, 30) if inside.size else 0.5
        r = ndimage.rotate(t, 35, axes=(1, 2), reshape=False, order=1)
        r = ndimage.rotate(r, -25, axes=(0, 1), reshape=True, order=1)
        alpha = np.clip((r - thr) / max(1 - thr, 1e-6), 0, 1) * 0.06
        trans = np.cumprod(1 - alpha, axis=1)
        trans = np.concatenate([np.ones_like(trans[:, :1]), trans[:, :-1]], axis=1)
        img = (r * alpha * trans).sum(axis=1)
        img = (img / (img.max() or 1)) ** 0.6
        ys, xs = np.nonzero(img > 0.02)          # crop to the sample
        if ys.size:
            m = 4
            img = img[max(ys.min() - m, 0):ys.max() + m, max(xs.min() - m, 0):xs.max() + m]
        rgb = (plt.get_cmap('bone')(img)[..., :3] * 255).astype(np.uint8)
        h, w = rgb.shape[:2]
        scale = size_px / max(h, w)
        Image.fromarray(rgb).resize((max(1, round(w * scale)), max(1, round(h * scale))),
                                    Image.BICUBIC).save(fname, quality=92)

    # ----- slide -----
    def init_slide(self):
        """New slide with the dark background and the file name as title."""
        try:
            presentation_id = self.args.presentation_url.split('/')[-2]
        except AttributeError:
            log.error("Set --presentation-url to point to a valid Google slide location")
            exit()
        page_id = str(uuid.uuid4())
        self.google_slide.create_slide(presentation_id, page_id)
        self.google_slide.set_page_background(presentation_id, page_id, BACKGROUND)
        self.google_slide.create_textbox_with_text(
            presentation_id, page_id, os.path.basename(self.args.file_name)[:-3],
            MID_X - LEFT_X, 26, LEFT_X, 2, 14, TEXT, bold=True)
        return presentation_id, page_id

    def recon_title(self):
        px_nm = self.mct_resolution * self.binning_rec * 1000
        binning = f' (binning {self.binning_rec})' if self.binning_rec > 1 else ''
        return f'Reconstruction  ·  {px_nm:.1f} nm/pixel{binning}  ·  zoom {self.args.zoom}'

    def publish_proj(self, presentation_id, page_id, proj):
        # 32-ID datasets may include both nanoCT and microCT data as proj[0] and proj[1]
        self.google_slide.create_textbox_with_text(
            presentation_id, page_id, 'Nano-CT projection', LEFT_W, 14, LEFT_X, 184, 8, HEADING)
        self.plot_projection(proj[0], self.file_name_proj0)
        proj_url = cloud.upload(self.args, self.file_name_proj0)
        log.info('Publish nanoCT projection')
        self.google_slide.create_image(
            presentation_id, page_id, proj_url, LEFT_W, 148, LEFT_X, 198)
        if len(proj) > 1:
            self.google_slide.create_textbox_with_text(
                presentation_id, page_id, 'Micro-CT projection', RIGHT_W, 14, RIGHT_X, 290, 8, HEADING)
            self.plot_projection(proj[1], self.file_name_proj1, resolution=self.microct_resolution)
            proj_url = cloud.upload(self.args, self.file_name_proj1)
            log.info('Publish microCT projection')
            self.google_slide.create_image(
                presentation_id, page_id, proj_url, RIGHT_W, 70, RIGHT_X, 302)

    def publish_recon(self, presentation_id, page_id, recon):
        if len(recon) != 3:
            return
        self.google_slide.create_textbox_with_text(
            presentation_id, page_id, self.recon_title(), MID_W, 16, MID_X, 4, 9, HEADING)
        self.plot_recon(recon, self.file_name_recon)
        recon_url = cloud.upload(self.args, self.file_name_recon)
        log.info('Publish reconstruction')
        self.google_slide.create_image(
            presentation_id, page_id, recon_url, MID_W, 345, MID_X, 22)

        if self.recon_volume is not None:
            self.google_slide.create_textbox_with_text(
                presentation_id, page_id, '3D render', RIGHT_W, 16, RIGHT_X, 4, 9, HEADING)
            self.render_3d(self.recon_volume, self.file_name_3d)
            render_url = cloud.upload(self.args, self.file_name_3d)
            log.info('Publish 3D render')
            self.google_slide.create_image(
                presentation_id, page_id, render_url, RIGHT_W, RIGHT_W, RIGHT_X, 22)

        rec_line = self.read_rec_line()
        settings = self.recon_settings(rec_line)
        if settings:
            self.google_slide.create_textbox_with_bullets(
                presentation_id, page_id, settings, RIGHT_W, 120, RIGHT_X, 165, 7, TEXT)
        if rec_line:
            self.google_slide.create_textbox_with_text(
                presentation_id, page_id, rec_line, 704, 30, LEFT_X, 372, 5.5, TEXT)
