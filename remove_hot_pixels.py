#!/usr/bin/env python3
"""Repair confirmed hot pixels in one raw Bayer FITS using a master-dark map.

Requirements: numpy, scipy, astropy. Run this before Bayer-to-RGB conversion.
The dark is used only to identify locations; it is never subtracted.
Run without arguments to enter the dark and light paths interactively.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from astropy.io import fits
from scipy.ndimage import median_filter


PLANES = ((0, 0), (0, 1), (1, 0), (1, 1))


def prompt_input_file(prompt):
    while True:
        value = input(prompt).strip()
        if len(value) >= 2 and value[0] in ('"', "'") and value[-1] == value[0]:
            value = value[1:-1]
        if value:
            path = Path(value).expanduser()
            if path.is_file():
                return path
        print('没有找到这个文件，请粘贴 FITS 文件的完整地址（不要只填文件夹）。')


def default_output_path(light):
    suffix = light.suffix if light.suffix.lower() in ('.fit', '.fits', '.fts') else '.fit'
    output = light.with_name(f'{light.stem}_hotfix{suffix}')
    number = 2
    while output.exists() or output.is_symlink():
        output = light.with_name(f'{light.stem}_hotfix_{number}{suffix}')
        number += 1
    return output


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('light', nargs='?', type=Path, help='Original 2-D Bayer light FITS')
    ap.add_argument('master_dark', nargs='?', type=Path, help='2-D Bayer master dark FITS, same sensor and readout')
    ap.add_argument('output', nargs='?', type=Path, help='Path of a new, corrected Bayer FITS')
    ap.add_argument('--mask', type=Path, help='Optional new FITS map: 1 = changed, 0 = untouched')
    ap.add_argument('--dark-min', type=float, default=60, help='Minimum hot-pixel prominence in the dark, ADU (default: 60)')
    ap.add_argument('--light-min', type=float, default=40, help='Minimum positive prominence in the light, ADU (default: 40)')
    ap.add_argument('--light-sigma', type=float, default=3.25, help='Light threshold in robust sigma above nearby pixels (default: 3.25)')
    ap.add_argument('--dark-scale', type=float, help='Override conversion of dark FITS values to ADU')
    args = ap.parse_args()
    paths = (args.light, args.master_dark, args.output)
    if all(path is None for path in paths):
        try:
            args.master_dark = prompt_input_file('在此输入暗场文件地址：')
            args.light = prompt_input_file('在此输入亮场文件地址：')
        except (EOFError, KeyboardInterrupt):
            ap.exit(1, '\n已取消。也可以在命令行依次传入亮场、主暗场和输出文件地址。\n')
        args.output = default_output_path(args.light)
        print(f'结果将保存到：{args.output.resolve()}')
    elif any(path is None for path in paths):
        ap.error('请传入全部三个地址（亮场、主暗场、输出），或不传地址，按提示输入。')
    return args


def load_adu(path: Path, requested_scale=None):
    original, header = fits.getdata(path, header=True, memmap=False)
    if original.ndim != 2:
        raise ValueError(f'{path.name}: expected a two-dimensional raw Bayer image (not RGB)')
    if not np.isfinite(original).all():
        raise ValueError(f'{path.name}: input contains NaN or infinity')
    bins = original[::8, ::8]
    normalized = original.dtype.kind == 'f' and 0 < np.percentile(bins, 99.8) <= 1.01
    scale = (65535.0 if normalized else 1.0) if requested_scale is None else requested_scale
    return original, header, original.astype(np.float32) * scale, scale


def robust_sigma(values):
    values = values[::5, 2::5]
    return 1.4826 * float(np.median(np.abs(values - np.median(values))))


def hot_locations(light, dark, dark_min=60, light_min=40, light_sigma=3.25):
    dark_map = np.zeros(light.shape, dtype=bool)
    candidate = np.zeros(light.shape, dtype=bool)
    prominence = np.empty(light.shape, dtype=np.float32)
    light_floor = np.empty(light.shape, dtype=np.float32)
    thresholds = []
    for row, col in PLANES:
        region = np.s_[row::2, col::2]
        d_residual = dark[region] - median_filter(dark[region], size=5, mode='mirror')
        near = median_filter(light[region], size=5, mode='mirror')
        l_residual = light[region] - near
        d_limit = max(dark_min, 7.0 * robust_sigma(d_residual))
        l_limit = max(light_min, light_sigma * robust_sigma(l_residual))
        dark_map[region] = d_residual >= d_limit
        candidate[region] = dark_map[region] & (l_residual >= l_limit)
        prominence[region] = l_residual
        light_floor[region] = near
        thresholds.append((round(d_limit, 1), round(l_limit, 1)))

    # True stars usually brighten several nearby sensor sites. Exclude already
    # known dark-map outliers from this test, so clustered defects can be repaired.
    y, x = np.nonzero(candidate)
    meaningful = np.zeros(y.size, dtype=np.uint8)
    strong = np.zeros(y.size, dtype=np.uint8)
    H, W = light.shape
    mid = prominence[y, x]
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            if not 0 < dx*dx + dy*dy <= 5:
                continue
            yy, xx = y+dy, x+dx
            valid = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
            yy = np.clip(yy, 0, H-1)
            xx = np.clip(xx, 0, W-1)
            value = prominence[yy, xx]
            valid &= ~dark_map[yy, xx]
            meaningful += valid & (value >= np.maximum(32.0, .29 * mid))
            strong += valid & (value >= np.maximum(48.0, .55 * mid))
    protected = (meaningful >= 3) | (strong >= 2)
    result = candidate.copy()
    result[y[protected], x[protected]] = False
    return result, dark_map, light_floor, thresholds, int(protected.sum())


def repair_same_plane(light, selected, dark_map, light_floor):
    corrected = light.copy()
    H, W = light.shape
    y, x = np.nonzero(selected)
    if not y.size:
        return corrected
    neighbors = []
    for dy in (-4, -2, 0, 2, 4):
        for dx in (-4, -2, 0, 2, 4):
            if (dy, dx) == (0, 0):
                continue
            yy, xx = y+dy, x+dx
            valid = (yy >= 0) & (yy < H) & (xx >= 0) & (xx < W)
            yy = np.clip(yy, 0, H-1)
            xx = np.clip(xx, 0, W-1)
            valid &= ~dark_map[yy, xx]
            neighbors.append(np.where(valid, light[yy, xx], np.nan))
    ring = np.stack(neighbors)
    usable = np.isfinite(ring).any(axis=0)
    estimate = light_floor[y, x].copy()
    estimate[usable] = np.nanmedian(ring[:, usable], axis=0)
    corrected[y, x] = estimate
    return corrected


def main():
    args = parse_args()
    if min(args.dark_min, args.light_min, args.light_sigma) <= 0 or (args.dark_scale is not None and args.dark_scale <= 0):
        raise ValueError('All thresholds and scales must be positive.')
    outputs = [args.output] + ([args.mask] if args.mask else [])
    if len(set(v.resolve() for v in outputs)) != len(outputs):
        raise ValueError('Choose different paths for the image and mask.')
    if any(v.exists() for v in outputs):
        raise FileExistsError('Output or mask exists already; choose a new name.')
    raw, h, light, scale = load_adu(args.light)
    _, dh, dark, dark_scale = load_adu(args.master_dark, args.dark_scale)
    if light.shape != dark.shape:
        raise ValueError('Light and dark must have matching uncropped dimensions.')
    pattern = str(h.get('BAYERPAT', '')).strip().upper()
    if pattern not in ('RGGB', 'BGGR', 'GRBG', 'GBRG'):
        raise ValueError('Raw light must contain a valid FITS BAYERPAT keyword.')
    for key in ('BAYERPAT','GAIN','CAMERA','XBINNING','YBINNING','XBAYROFF','YBAYROFF','ROWORDER'):
        if key in h and key in dh and h[key] != dh[key]:
            raise ValueError(f'Light and dark do not match for {key}: {h[key]} vs {dh[key]}')
    selected, dark_map, floor, thresholds, protected = hot_locations(
        light, dark, args.dark_min, args.light_min, args.light_sigma)
    corrected = repair_same_plane(light, selected, dark_map, floor)
    restored = raw.copy()  # Preserve every untouched value exactly, including FITS storage type.
    values = corrected[selected] / scale
    if np.issubdtype(raw.dtype, np.integer):
        limits = np.iinfo(raw.dtype)
        values = np.clip(np.rint(values), limits.min, limits.max)
    restored[selected] = values.astype(raw.dtype)
    assert np.array_equal(raw[~selected], restored[~selected])
    changed = int((raw != restored).sum())
    if changed != int(selected.sum()):
        selected &= raw != restored
    for key in ('CHECKSUM','DATASUM','DATAMIN','DATAMAX','MIPS-LO','MIPS-HI'):
        h.pop(key,None)
    # FITS header cards are ASCII even when the source file name is Unicode.
    dark_label = args.master_dark.name.encode('ascii', 'backslashreplace').decode('ascii')
    h.add_history('Confirmed hot pixels repaired with neighboring same-phase Bayer samples.')
    h.add_history(f'Dark-map source: {dark_label}; no dark or bias subtraction.')
    h.add_history(f'Raw pixels changed: {changed}; positive hot-pixel repair applied before debayer.')
    fits.writeto(args.output, restored, h, checksum=True, overwrite=False)
    if args.mask:
        mask_header = fits.Header()
        mask_header['BAYERPAT'] = pattern
        mask_header['BUNIT'] = ('mask', '1 changed; 0 unchanged')
        fits.writeto(args.mask, selected.astype('u1'), mask_header, checksum=True, overwrite=False)
    print(f'Master dark scale to ADU: {dark_scale:g}; dark/light thresholds by Bayer phase: {thresholds}')
    print(f'Master-dark candidates: {int(dark_map.sum()):,}; protected with neighboring detail: {protected:,}')
    print(f'Repaired: {changed:,}/{raw.size:,} ({100*changed/raw.size:.4f}%). Untouched pixels retained exactly.')
    print(args.output)


if __name__ == '__main__':
    main()
