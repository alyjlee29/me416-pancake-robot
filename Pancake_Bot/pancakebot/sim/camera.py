"""Synthetic overhead camera for the prototype: the CAD's 10" pan (from the
config) on a hob, seen by a camera on a mast at the gantry's rear rail, with an
arm reaching over the pan (the camera and heat source aren't in the CAD yet).
The pan wall is drawn at its real height (so its rim is shifted by
perspective, as in a real photo), batter sits on the pan floor, and ArUco
markers are only drawn when `camera.calibration == "markers"`.

The real vision pipeline (calibration -> pan detection -> segmentation ->
measurement) runs unchanged on these images."""
from __future__ import annotations

import cv2
import numpy as np

from ..config import MachineConfig
from .plant import BatterSim


def rot_x(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_z(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def look_at(C, target, roll_deg=0.0):
    """World->camera rotation for a camera at C looking at target, with +Y of
    the world roughly 'up' in the image (x_c right, y_c down, z_c forward)."""
    z = np.asarray(target, float) - C
    z /= np.linalg.norm(z)
    x = np.cross(z, [0.0, 1.0, 0.0])
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.vstack([x, y, z])
    return rot_z(np.radians(roll_deg)) @ R


class SimCamera:
    def __init__(self, cfg: MachineConfig, pan_center_mm=None, mast=(6.0, 120.0, 470.0), roll_deg=2.0,
                 seed=0, world_ppm=3.0):
        self.cfg = cfg
        cam = cfg.camera
        self.W, self.H = cam.width, cam.height
        self.ppm = world_ppm
        self.rng = np.random.default_rng(seed)
        nominal = np.asarray(cfg.pancake_center_mm, float)
        self.pan_center = np.asarray(pan_center_mm if pan_center_mm is not None else nominal, float)
        # camera on a mast above the rear rail, aimed at the nominal pan centre
        C = np.array([nominal[0] + mast[0], nominal[1] + mast[1], mast[2]])
        R = look_at(C, [nominal[0], nominal[1], 0.0], roll_deg)
        self.R, self.t = R, -R @ C
        f = 1.0 * self.H * 470.0 / 420.0
        self.K = np.array([[f, 0, self.W / 2], [0, f, self.H / 2], [0, 0, 1]])
        self.H_mm2cam = self.plane_h(0.0)
        ws = np.asarray(cfg.workspace_mm, float)
        self.lo = np.array([-80.0, -80.0])
        self.hi = ws + 80.0
        wpx = ((self.hi - self.lo) * self.ppm).astype(int)
        self.world_size = (int(wpx[0]), int(wpx[1]))           # (w, h)
        # world image px -> mm   (row 0 = far edge, i.e. max Y)
        self.M_wpx2mm = np.array([[1 / self.ppm, 0, self.lo[0]], [0, -1 / self.ppm, self.hi[1]], [0, 0, 1]])
        self._static = self._render_static()

    def plane_h(self, z: float) -> np.ndarray:
        """Homography from the horizontal plane at height z (mm above the pan floor) to the image."""
        Hm = self.K @ np.c_[self.R[:, 0], self.R[:, 1], z * self.R[:, 2] + self.t]
        return Hm / Hm[2, 2]

    def _mm2wpx(self, pts):
        pts = np.asarray(pts, float)
        return np.c_[(pts[:, 0] - self.lo[0]) * self.ppm, (self.hi[1] - pts[:, 1]) * self.ppm]

    def _render_static(self):
        """Everything in the pan-floor plane: counter, hob, pan floor (+ markers)."""
        w, h = self.world_size
        img = np.zeros((h, w, 3), np.float32)
        img[:] = (196, 204, 210)                                       # light counter
        c = self.pan_center
        hob = self._mm2wpx(np.array([c + [-170, 190], c + [170, -190]])).astype(int)
        cv2.rectangle(img, tuple(hob[0]), tuple(hob[1]), (28, 28, 30), -1)   # induction hob glass
        r_flat = self.cfg.pan.flat_diameter_mm / 2
        ctr = self._mm2wpx(c[None])[0]
        yy, xx = np.mgrid[0:h, 0:w]
        d = np.hypot(xx - ctr[0], yy - ctr[1]) / self.ppm
        floor = d <= r_flat
        glare = 22 * np.exp(-((xx - ctr[0] + 30 * self.ppm) ** 2 + (yy - ctr[1] + 40 * self.ppm) ** 2)
                            / (2 * (60 * self.ppm) ** 2))
        img[floor] = (np.array([44, 44, 48], np.float32) + glare[floor][:, None])
        if self.cfg.camera.calibration == "markers":
            self._draw_markers(img)
        return img

    def _draw_markers(self, img):
        d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, self.cfg.camera.aruco_dict))
        s = self.cfg.camera.marker_size_mm
        w, h = self.world_size
        for mid, (mx, my) in self.cfg.camera.marker_centers_mm.items():
            q = s * 0.75
            (qu0, qv0), (qu1, qv1) = self._mm2wpx(np.array([[mx - q, my + q], [mx + q, my - q]])).astype(int)
            img[max(qv0, 0):qv1, max(qu0, 0):qu1] = 245
            side = 240
            mk = cv2.aruco.generateImageMarker(d, int(mid), side).astype(np.float32)
            uc, vc = self._mm2wpx(np.array([[mx - s / 2, my + s / 2]]))[0]
            k = s * self.ppm / side
            # marker px a (edge at a=-0.5) -> world u = uc + (a + 0.5) * k
            A = np.array([[k, 0, uc + 0.5 * k], [0, k, vc + 0.5 * k]])
            warped = cv2.warpAffine(mk, A, (w, h), flags=cv2.INTER_AREA, borderValue=-1)
            cover = cv2.warpAffine(np.ones_like(mk), A, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
            val = np.clip(warped, 0, 255) * (225 / 255.0) + 15
            img[:] = img * (1 - cover[..., None]) + val[..., None] * cover[..., None]

    def _circle_px(self, z, r, n=180):
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        pts = np.c_[self.pan_center[0] + r * np.cos(a), self.pan_center[1] + r * np.sin(a)]
        return cv2.perspectiveTransform(pts.reshape(-1, 1, 2), self.plane_h(z)).reshape(-1, 2)

    def render(self, batter: BatterSim | None, now: float = 0.0) -> np.ndarray:
        img = self._static.copy()
        if batter is not None and batter.covered.any():
            col, alpha = batter.top_colors(now)
            # sim grid (row=y up) -> world image (row=y down)
            A = np.array([[self.ppm / batter.ppm, 0, (batter.origin[0] - self.lo[0]) * self.ppm],
                          [0, -self.ppm / batter.ppm, (self.hi[1] - batter.origin[1]) * self.ppm]])
            w, h = self.world_size
            colw = cv2.warpAffine(col, A, (w, h), flags=cv2.INTER_LINEAR)
            aw = cv2.warpAffine(alpha, A, (w, h), flags=cv2.INTER_LINEAR)[..., None]
            img = img * (1 - aw) + colw * aw
        Hc = self.H_mm2cam @ self.M_wpx2mm
        out = cv2.warpPerspective(img, Hc, (self.W, self.H), flags=cv2.INTER_LINEAR, borderValue=(60, 60, 60))
        # pan wall at its true height: rim circle (z = wall height) projected separately,
        # so it occludes whatever is behind it and is offset by perspective
        pan = self.cfg.pan
        rim = self._circle_px(pan.wall_height_mm, pan.rim_diameter_mm / 2)
        base = self._circle_px(0.0, pan.flat_diameter_mm / 2)
        floor_img = out.copy()
        wall = np.zeros((self.H, self.W), np.uint8)
        cv2.fillPoly(wall, [np.round(rim * 16).astype(np.int32)], 1, cv2.LINE_AA, shift=4)
        floor_mask = np.zeros((self.H, self.W), np.uint8)
        cv2.fillPoly(floor_mask, [np.round(base * 16).astype(np.int32)], 1, cv2.LINE_AA, shift=4)
        yy, xx = np.mgrid[0:self.H, 0:self.W]
        shade = 70 + 25 * np.cos(np.arctan2(yy - self.H / 2, xx - self.W / 2) - 0.8)
        out[wall > 0] = np.stack([shade, shade, shade + 4], -1)[wall > 0]
        out[floor_mask > 0] = floor_img[floor_mask > 0]
        cv2.polylines(out, [np.round(rim * 16).astype(np.int32)], True, (150, 150, 155), 3, cv2.LINE_AA, shift=4)
        r2 = ((xx - self.W / 2) ** 2 + (yy - self.H / 2) ** 2) / (0.6 * self.W) ** 2
        out *= (1 - 0.25 * r2)[..., None]
        out = cv2.GaussianBlur(out, (0, 0), 0.8)
        out += self.rng.normal(0, 3.0, out.shape)
        return np.clip(out, 0, 255).astype(np.uint8)

    def render_served(self, batter: BatterSim, flip_time: float, center_mm, diameter_mm, ppm=3.0) -> np.ndarray:
        """Bottom side, flipped back to the served orientation (for the HMI preview)."""
        col = batter.bottom_colors(flip_time)
        R = diameter_mm / 2 + 15
        n = int(2 * R * ppm)
        # display px (u,v) -> pan mm. Flipping the pancake un-mirrors X:
        #   x = cx + R - u/ppm ,  y = cy + R - v/ppm (row 0 = far side)
        x0 = (center_mm[0] + R - batter.origin[0]) * batter.ppm
        y0 = (center_mm[1] + R - batter.origin[1]) * batter.ppm
        M = np.array([[-batter.ppm / ppm, 0, x0], [0, -batter.ppm / ppm, y0]])
        img = cv2.warpAffine(col, M, (n, n), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        cov = cv2.warpAffine(batter.covered.astype(np.float32), M, (n, n), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP)
        plate = np.full_like(img, 235)
        out = plate * (1 - cov[..., None]) + img * cov[..., None]
        return np.clip(out, 0, 255).astype(np.uint8)
