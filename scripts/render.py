#!/usr/bin/env python3
"""Single-command fixed renderer for 3D Spatial Typography Motion Posters.

Designed for fixed-script sandbox agents:
- Reads inline JSON via --config-json (or --config <file|->)
- Locks 100% original pixels on foreground RGBA planes from subject_cutout mask(s)
- Synthesizes clean subject-free L1 background automatically (Scheme A), with optional Seedream background lock
- Renders true 3D multi-plate perspective 60fps MP4 (default 1080x1920 vertical) + 6-frame visual QA sheet
- Emits a 100% offline HyperFrames HTML bundle (zero external CDN / Google Fonts requests)
"""
from __future__ import annotations

import argparse
import base64
import colorsys
import html
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError as exc:
    print(f"DEPENDENCY_MISSING: {exc}. Install pillow and numpy.", file=sys.stderr)
    raise SystemExit(2)

try:
    import cv2  # type: ignore
    HAS_CV2 = True
except Exception:
    HAS_CV2 = False

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import check_font_glyphs as font_catalog
import layer_builder as lb

ROOT = SCRIPT_DIR.parent
TIMELINE_JS = ROOT / "assets" / "js" / "timeline-runtime.js"
ARK_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"

DEPTH_PRESETS = {
    "low": {
        "maxX": 16.0, "maxY": 6.0, "levY": 5.0, "levRot": 0.9,
        "dollyBg": -0.008, "dollyFg": 0.018, "shadowShift": 9.0,
        "sideRy": -14.0, "explodeSpan": 125.0, "blurL1": 0.5,
        "orbitRy": 4.2, "orbitRx": 1.5,
    },
    "medium": {
        "maxX": 24.0, "maxY": 9.0, "levY": 8.5, "levRot": 1.5,
        "dollyBg": -0.014, "dollyFg": 0.028, "shadowShift": 15.0,
        "sideRy": -21.0, "explodeSpan": 195.0, "blurL1": 0.9,
        "orbitRy": 6.8, "orbitRx": 2.4,
    },
    "high": {
        "maxX": 36.0, "maxY": 13.0, "levY": 13.0, "levRot": 2.2,
        "dollyBg": -0.022, "dollyFg": 0.042, "shadowShift": 22.0,
        "sideRy": -27.0, "explodeSpan": 265.0, "blurL1": 1.4,
        "orbitRy": 10.2, "orbitRx": 3.6,
    },
}

ALLOWED_TOP_KEYS = {
    "source", "mask", "masks", "subject_point",
    "canvas_mode", "orientation", "stage_theme", "accent_color",
    "font_style", "fonts", "depth_intensity", "motion_style", "entry_style",
    "explode_plates", "levitate_hero", "hero_layer", "text_back_after_layer",
    "duration", "fps", "trim_border",
    "headline", "back_blocks", "front_blocks", "blocks",
    "top_left_tag", "top_right_tag", "bottom_left", "bottom_right", "watermark",
    "background",
}


class RenderError(ValueError):
    def __init__(self, code: str, message: str, remedy: str = "", details: dict | None = None):
        self.code = code
        self.message = message
        self.remedy = remedy
        self.details = details or {}
        super().__init__(f"{code}: {message}" + (f" {remedy}" if remedy else ""))


def artifact_relative_path(path: Path) -> str | None:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        return None


def parse_hex_color(val: str, field: str = "color") -> tuple[int, int, int]:
    s = str(val or "").strip()
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", s):
        return (int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16))
    if re.fullmatch(r"#[0-9A-Fa-f]{3}", s):
        return (int(s[1] * 2, 16), int(s[2] * 2, 16), int(s[3] * 2, 16))
    raise RenderError("INVALID_CONFIG", f"{field} must be a #RRGGBB hex color, got {val!r}.")


def derive_accent_color(fg_rgba: np.ndarray, stage_theme: str) -> str:
    """Extract a luminous commercial highlight accent color readable over photo shadows and pills."""
    mask = fg_rgba[:, :, 3] > 140
    if not mask.any():
        return "#38BDF8" if stage_theme == "dark" else "#60A5FA"
    pts = fg_rgba[:, :, :3][mask]
    if len(pts) > 4000:
        step = max(1, len(pts) // 4000)
        pts = pts[::step]
    rgb_f = pts.astype(np.float32) / 255.0
    max_c = rgb_f.max(axis=1)
    min_c = rgb_f.min(axis=1)
    sat = np.where(max_c > 1e-3, (max_c - min_c) / np.maximum(max_c, 1e-3), 0.0)
    vivid = pts[(sat > 0.20) & (max_c > 0.22) & (max_c < 0.97)]
    sample = vivid if len(vivid) >= 40 else pts
    med = np.median(sample.astype(np.float32), axis=0) / 255.0
    h, s, v = colorsys.rgb_to_hsv(float(med[0]), float(med[1]), float(med[2]))
    # Accent text always sits inside the photo card / dark frosted pills, so keep high luminous value!
    s = min(0.72, max(0.34, s * 1.12))
    v = min(0.96, max(0.82, v * 1.35))
    r, g, b = colorsys.hsv_to_rgb(h, s, v)
    return f"#{int(round(r * 255)):02X}{int(round(g * 255)):02X}{int(round(b * 255)):02X}"


# ---------------------------------------------------------------------------
# Easing & Timeline State (Bit-exact match with assets/js/timeline-runtime.js)
# ---------------------------------------------------------------------------

def ease_eval(name: str, p: float) -> float:
    p = 0.0 if p <= 0.0 else (1.0 if p >= 1.0 else p)
    if name in ("none", "linear"):
        return p
    if name == "power2.out":
        u = 1.0 - p
        return 1.0 - u * u
    if name == "power3.out":
        u = 1.0 - p
        return 1.0 - u * u * u
    if name == "power4.out":
        u = 1.0 - p
        return 1.0 - u * u * u * u
    if name == "power3.inOut":
        return 4.0 * p * p * p if p < 0.5 else 1.0 - ((-2.0 * p + 2.0) ** 3) / 2.0
    if name == "sine.inOut":
        return -(math.cos(math.pi * p) - 1.0) / 2.0
    return p


class ScalarTimeline:
    """Deterministic pure-function scalar keyframe evaluator matching PosterTimeline."""

    def __init__(self, initial: dict[str, float]):
        self.initial = dict(initial)
        self.ops: list[dict] = []

    def set_val(self, key: str, value: float, at: float = 0.0) -> None:
        self.ops.append({"kind": "set", "key": key, "val": float(value), "start": float(at), "dur": 0.0, "ease": "none", "order": len(self.ops)})

    def to(self, values: dict[str, float], start: float, duration: float, ease: str = "none") -> None:
        for k, v in values.items():
            self.ops.append({
                "kind": "to",
                "key": k,
                "val": float(v),
                "start": float(start),
                "dur": max(1e-4, float(duration)),
                "ease": ease,
                "order": len(self.ops),
            })

    def evaluate(self, t: float) -> dict[str, float]:
        cur = dict(self.initial)
        ordered = sorted(self.ops, key=lambda item: (item["start"], item["order"]))
        for op in ordered:
            if t < op["start"]:
                continue
            k = op["key"]
            if op["kind"] == "set":
                cur[k] = op["val"]
            else:
                raw_p = min(1.0, max(0.0, (t - op["start"]) / op["dur"]))
                ep = ease_eval(op["ease"], raw_p)
                sv = cur.get(k, 0.0)
                cur[k] = sv + (op["val"] - sv) * ep
        return cur


# ---------------------------------------------------------------------------
# Config Validation
# ---------------------------------------------------------------------------

def _resolve_local_path(raw: str, base_dir: Path, field: str) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw:
        raise RenderError("INVALID_CONFIG", f"{field} must be a non-empty file path.")
    if "://" in raw:
        raise RenderError("INVALID_CONFIG", f"{field} must be a local sandbox path, not a URL ({raw!r}).")
    p = Path(raw).expanduser()
    resolved = p.resolve() if p.is_absolute() else (base_dir / p).resolve()
    if not resolved.exists():
        raise RenderError("FILE_NOT_FOUND", f"{field} does not exist at {raw!r}.", "Upload the file to the sandbox with sandbox_upload_files first.")
    return resolved


def validate_and_normalize_config(data: dict, base_dir: Path) -> dict:
    if not isinstance(data, dict):
        raise RenderError("INVALID_CONFIG", "Configuration must be a JSON object.")
    unknown = set(data.keys()) - ALLOWED_TOP_KEYS
    if unknown:
        raise RenderError("INVALID_CONFIG", "Unknown JSON fields: " + ", ".join(sorted(unknown)))

    cfg: dict = {}
    cfg["source"] = _resolve_local_path(data.get("source", ""), base_dir, "source")

    masks_list: list[Path] = []
    if "masks" in data and data["masks"] is not None:
        if not isinstance(data["masks"], list) or not (1 <= len(data["masks"]) <= 4):
            raise RenderError("INVALID_CONFIG", "masks must be a list of 1 to 4 cutout image paths (ordered far to near).")
        for idx, item in enumerate(data["masks"]):
            masks_list.append(_resolve_local_path(item, base_dir, f"masks[{idx}]"))
    elif "mask" in data and data["mask"] is not None:
        masks_list.append(_resolve_local_path(data["mask"], base_dir, "mask"))
    cfg["masks"] = masks_list

    if "subject_point" in data and data["subject_point"] is not None:
        sp = data["subject_point"]
        if (
            not isinstance(sp, list)
            or len(sp) != 2
            or any(not isinstance(v, (int, float)) or isinstance(v, bool) or not (0.0 <= float(v) <= 1.0) for v in sp)
        ):
            raise RenderError("INVALID_CONFIG", "subject_point must be [x, y] in normalized 0..1 coordinates.")
        cfg["subject_point"] = [float(sp[0]), float(sp[1])]
    else:
        cfg["subject_point"] = None

    canvas_mode = str(data.get("canvas_mode", "vertical")).strip().lower()
    if canvas_mode not in ("vertical", "fullbleed", "widescreen"):
        raise RenderError("INVALID_CONFIG", "canvas_mode must be 'vertical' (default), 'fullbleed', or 'widescreen'.")
    cfg["canvas_mode"] = canvas_mode

    orientation = str(data.get("orientation", "vertical")).strip().lower()
    if orientation not in ("vertical", "landscape", "auto"):
        raise RenderError("INVALID_CONFIG", "orientation must be 'vertical', 'landscape', or 'auto'.")
    cfg["orientation"] = orientation

    stage_theme = str(data.get("stage_theme", "dark")).strip().lower()
    if stage_theme not in ("dark", "apple-gray"):
        raise RenderError("INVALID_CONFIG", "stage_theme must be 'dark' or 'apple-gray'.")
    cfg["stage_theme"] = stage_theme

    if "accent_color" in data and data["accent_color"]:
        parse_hex_color(data["accent_color"], "accent_color")
        cfg["accent_color"] = str(data["accent_color"]).strip()
    else:
        cfg["accent_color"] = ""

    font_style = str(data.get("font_style", "editorial")).strip().lower()
    if font_style not in font_catalog.STYLE_PRESETS:
        raise RenderError("INVALID_CONFIG", f"font_style must be one of {sorted(font_catalog.STYLE_PRESETS.keys())}.")
    cfg["font_style"] = font_style

    fonts_raw = data.get("fonts", {})
    if fonts_raw is not None and not isinstance(fonts_raw, dict):
        raise RenderError("INVALID_CONFIG", "fonts must be an object with optional keys display, spec, mono, chinese.")
    cfg["fonts"] = fonts_raw or {}

    depth_intensity = str(data.get("depth_intensity", "medium")).strip().lower()
    if depth_intensity not in DEPTH_PRESETS:
        raise RenderError("INVALID_CONFIG", "depth_intensity must be 'low', 'medium', or 'high'.")
    cfg["depth_intensity"] = depth_intensity

    motion_style = str(data.get("motion_style", "showcase")).strip().lower()
    if motion_style not in ("showcase", "subtle"):
        raise RenderError("INVALID_CONFIG", "motion_style must be 'showcase' or 'subtle'.")
    cfg["motion_style"] = motion_style

    entry_style = str(data.get("entry_style", "bilateral")).strip().lower()
    if entry_style not in ("bilateral", "counter_stack", "editorial_mask", "zero_g_scale"):
        raise RenderError("INVALID_CONFIG", "entry_style must be 'bilateral', 'counter_stack', 'editorial_mask', or 'zero_g_scale'.")
    cfg["entry_style"] = entry_style

    cfg["explode_plates"] = bool(data.get("explode_plates", motion_style != "subtle"))
    cfg["levitate_hero"] = bool(data.get("levitate_hero", False))
    cfg["trim_border"] = bool(data.get("trim_border", True))

    duration = float(data.get("duration", 10.0))
    if not (4.0 <= duration <= 20.0):
        raise RenderError("INVALID_CONFIG", "duration must be between 4.0 and 20.0 seconds.")
    cfg["duration"] = duration

    fps = int(data.get("fps", 60))
    if isinstance(data.get("fps"), bool) or not (24 <= fps <= 60):
        raise RenderError("INVALID_CONFIG", "fps must be an integer between 24 and 60.")
    cfg["fps"] = fps

    # Normalize headline (required so posters always carry image-specific copy)
    hl_raw = data.get("headline")
    if isinstance(hl_raw, str) and hl_raw.strip():
        txt = hl_raw.strip()
        mid = max(1, len(txt) // 2)
        if " " in txt:
            parts = txt.split(None, 1)
            hl = {"left": parts[0], "right": " " + parts[1]}
        else:
            hl = {"left": txt[:mid], "right": txt[mid:]}
    elif isinstance(hl_raw, dict):
        if "text" in hl_raw and not ("left" in hl_raw or "right" in hl_raw):
            txt = str(hl_raw.get("text") or "").strip()
            mid = max(1, len(txt) // 2)
            hl = dict(hl_raw)
            hl["left"], hl["right"] = txt[:mid], txt[mid:]
        else:
            hl = dict(hl_raw)
    else:
        raise RenderError(
            "INVALID_CONFIG",
            "headline is required (provide a short string or {'left': '...', 'right': '...'}).",
            "Write a concise commercial headline derived from the subject.",
        )

    left_s = str(hl.get("left", "")).strip()
    right_s = str(hl.get("right", ""))
    if not (left_s + right_s.strip()):
        raise RenderError("INVALID_CONFIG", "headline text cannot be empty.")
    if len(left_s + right_s.strip()) > 26:
        raise RenderError("COPY_TOO_LONG", "headline must be concise (at most 26 characters total).", "Use a bold 1-3 word masthead or 2-6 Chinese characters.")
    if "color" in hl and hl["color"]:
        parse_hex_color(hl["color"], "headline.color")
    cfg["headline"] = {
        "left": left_s,
        "right": right_s,
        "top_px": hl.get("top_px"),
        "top_ratio": hl.get("top_ratio"),
        "font_size": hl.get("font_size"),
        "color": str(hl.get("color", "#FFFFFF")).strip(),
    }

    def norm_blocks(raw_list, field_name: str, max_items: int) -> list[dict]:
        if raw_list is None:
            return []
        if not isinstance(raw_list, list) or len(raw_list) > max_items:
            raise RenderError("INVALID_CONFIG", f"{field_name} must be a list of at most {max_items} copy block objects.")
        out = []
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                raise RenderError("INVALID_CONFIG", f"{field_name}[{idx}] must be an object.")
            side = str(item.get("side", "left" if idx % 2 == 0 else "right")).strip().lower()
            if side not in ("left", "right"):
                raise RenderError("INVALID_CONFIG", f"{field_name}[{idx}].side must be 'left' or 'right'.")
            en = str(item.get("en", "")).strip()
            cn = str(item.get("cn", "")).strip()
            sub = str(item.get("sub", "")).strip()
            if not (en or cn or sub):
                continue
            out.append({
                "side": side,
                "top_px": item.get("top_px"),
                "top_ratio": item.get("top_ratio"),
                "en": en[:42],
                "cn": cn[:24],
                "sub": sub[:48],
                "pill": bool(item.get("pill", False)),
            })
        return out

    cfg["back_blocks"] = norm_blocks(data.get("back_blocks"), "back_blocks", 2)
    raw_front = data.get("front_blocks") if "front_blocks" in data else data.get("blocks")
    # Cap foreground selling-point blocks to 2 most impactful items so vertical mobile layout stays clean & breathable
    cfg["front_blocks"] = norm_blocks(raw_front, "front_blocks", 3)[:2]

    cfg["top_left_tag"] = str(data.get("top_left_tag", "")).strip()[:36]
    cfg["top_right_tag"] = str(data.get("top_right_tag", "")).strip()[:36]
    cfg["watermark"] = str(data.get("watermark", "")).strip()[:32]

    bl = data.get("bottom_left")
    if bl is not None:
        if not isinstance(bl, dict):
            raise RenderError("INVALID_CONFIG", "bottom_left must be an object {'brand', 'name', 'spec'}.")
        cfg["bottom_left"] = {
            "brand": str(bl.get("brand", "")).strip()[:32],
            "name": str(bl.get("name", "")).strip()[:24],
            "spec": str(bl.get("spec", "")).strip()[:40],
        }
    else:
        cfg["bottom_left"] = None

    br = data.get("bottom_right")
    if br is not None:
        if not isinstance(br, dict):
            raise RenderError("INVALID_CONFIG", "bottom_right must be an object {'cn', 'en'}.")
        cfg["bottom_right"] = {
            "cn": str(br.get("cn", "")).strip()[:16],
            "en": str(br.get("en", "")).strip()[:36],
        }
    else:
        cfg["bottom_right"] = None

    cfg["hero_layer_raw"] = data.get("hero_layer")
    cfg["text_back_after_raw"] = data.get("text_back_after_layer")

    # Optional background configuration (Scheme A auto by default; Seedream continuation supported)
    bg_cfg = data.get("background")
    if bg_cfg is not None:
        if not isinstance(bg_cfg, dict):
            raise RenderError("INVALID_CONFIG", "background must be an object.")
        allowed_bg = {"mode", "image", "scene", "model", "timeout"}
        if set(bg_cfg.keys()) - allowed_bg:
            raise RenderError("INVALID_CONFIG", f"background supports only {sorted(allowed_bg)}.")
        mode = str(bg_cfg.get("mode", "seedream" if ("scene" in bg_cfg or "model" in bg_cfg) else "auto")).strip().lower()
        if mode not in ("auto", "seedream"):
            raise RenderError("INVALID_CONFIG", "background.mode must be 'auto' or 'seedream'.")
        bg_norm: dict = {"mode": mode, "scene": str(bg_cfg.get("scene", "")).strip()[:400], "timeout": int(bg_cfg.get("timeout", 180))}
        if "model" in bg_cfg and bg_cfg["model"]:
            m_val = str(bg_cfg["model"]).strip()
            if not re.fullmatch(r"(?:ep-[A-Za-z0-9_-]+|doubao-seedream-5-0-pro-[A-Za-z0-9_-]+)", m_val):
                raise RenderError("INVALID_CONFIG", "background.model must be a valid Seedream 5.0 Pro deployment ID.")
            bg_norm["model"] = m_val
        if "image" in bg_cfg and bg_cfg["image"]:
            bg_norm["image"] = _resolve_local_path(bg_cfg["image"], base_dir, "background.image")
        cfg["background"] = bg_norm
    else:
        cfg["background"] = {"mode": "auto", "scene": "", "timeout": 180}

    return cfg


# ---------------------------------------------------------------------------
# Mixed-Script Supersampled Typography Sprite Renderer
# ---------------------------------------------------------------------------

class MixedFontRenderer:
    def __init__(self, suite: dict[str, tuple[Path, str]]):
        self.suite = suite
        self.cjk_default = suite["chinese"][0]
        self.sans_fallback = font_catalog.FONTS_DIR / font_catalog.BUNDLED_FILES["NotoSansSC-Bold"]
        self._font_cache: dict[tuple[Path, int], ImageFont.FreeTypeFont] = {}

    def get_pil_font(self, path: Path, size_px: int) -> ImageFont.FreeTypeFont:
        key = (path, max(8, int(size_px)))
        if key not in self._font_cache:
            self._font_cache[key] = ImageFont.truetype(str(key[0]), key[1])
        return self._font_cache[key]

    def verify_all_strings(self, strings: list[str]) -> None:
        missing: list[str] = []
        disp = self.suite["display"][0]
        for s in strings:
            if not s:
                continue
            _, miss = font_catalog.segment_text_runs(s, disp, self.cjk_default, self.sans_fallback)
            missing.extend(miss)
        if missing:
            uniq = "".join(dict.fromkeys(missing))
            raise RenderError("MISSING_GLYPHS", f"Bundled fonts do not cover characters: {uniq!r}.", "Replace unsupported rare symbols or emojis.")

    def measure_line(self, text: str, primary_path: Path, size_px: int, tracking_px: float = 0.0) -> tuple[int, int]:
        if not text:
            return (0, size_px)
        runs, _ = font_catalog.segment_text_runs(text, primary_path, self.cjk_default, self.sans_fallback)
        dummy = ImageDraw.Draw(Image.new("L", (4, 4)))
        total_w = 0.0
        max_h = int(round(size_px * 1.18))
        char_count = 0
        for run_str, fpath in runs:
            fnt = self.get_pil_font(fpath, size_px)
            if tracking_px == 0.0:
                bbox = dummy.textbbox((0, 0), run_str, font=fnt)
                total_w += max(0, bbox[2] - bbox[0])
                max_h = max(max_h, bbox[3] - bbox[1] + 6)
            else:
                for ch in run_str:
                    bbox = dummy.textbbox((0, 0), ch, font=fnt)
                    adv = dummy.textlength(ch, font=fnt)
                    total_w += max(adv, float(bbox[2] - bbox[0])) + tracking_px
                    max_h = max(max_h, bbox[3] - bbox[1] + 6)
                    char_count += 1
        if tracking_px != 0.0 and char_count > 0:
            total_w -= tracking_px
        return (int(math.ceil(max(1.0, total_w))), max_h)

    def render_line_rgba(
        self,
        text: str,
        primary_path: Path,
        size_px: int,
        color_rgb: tuple[int, int, int],
        alpha: int = 255,
        tracking_px: float = 0.0,
        shadow_blur: float = 10.0,
        shadow_offset_y: int = 4,
        shadow_alpha: int = 148,
    ) -> Image.Image:
        """Render one line at 2x supersampling with crisp edges and soft drop shadow."""
        if not text:
            return Image.new("RGBA", (2, 2), (0, 0, 0, 0))
        ss = 2
        s_size = size_px * ss
        s_track = tracking_px * ss
        runs, _ = font_catalog.segment_text_runs(text, primary_path, self.cjk_default, self.sans_fallback)

        dummy = ImageDraw.Draw(Image.new("L", (8, 8)))
        # Measure exact ink bounds using consistent baseline anchor="ls" where supported, else top alignment
        pieces: list[tuple[str, ImageFont.FreeTypeFont, float]] = []
        cursor_x = 0.0
        max_ascent = int(round(s_size * 0.88))
        max_descent = int(round(s_size * 0.28))

        for run_str, fpath in runs:
            fnt = self.get_pil_font(fpath, s_size)
            ascent, descent = fnt.getmetrics()
            max_ascent = max(max_ascent, ascent)
            max_descent = max(max_descent, descent)
            if abs(s_track) < 0.05:
                adv = float(dummy.textlength(run_str, font=fnt))
                bb = dummy.textbbox((0, 0), run_str, font=fnt)
                pieces.append((run_str, fnt, cursor_x))
                cursor_x += max(adv, float(bb[2]))
            else:
                for ch in run_str:
                    adv = float(dummy.textlength(ch, font=fnt))
                    pieces.append((ch, fnt, cursor_x))
                    cursor_x += adv + s_track

        if abs(s_track) >= 0.05 and pieces:
            cursor_x = max(2.0, cursor_x - s_track)

        pad = int(math.ceil((shadow_blur + abs(shadow_offset_y) + 10) * ss))
        w2 = int(math.ceil(cursor_x)) + pad * 2 + int(s_size * 0.16)
        h2 = max_ascent + max_descent + pad * 2
        baseline_y = pad + max_ascent

        glyph_mask = Image.new("L", (w2, h2), 0)
        g_draw = ImageDraw.Draw(glyph_mask)
        for seg_txt, fnt, x_pos in pieces:
            ascent, _ = fnt.getmetrics()
            g_draw.text((pad + x_pos, baseline_y - ascent), seg_txt, font=fnt, fill=255)

        out2 = Image.new("RGBA", (w2, h2), (0, 0, 0, 0))
        if shadow_alpha > 0 and shadow_blur > 0:
            sh_mask = Image.new("L", (w2, h2), 0)
            sh_mask.paste(glyph_mask, (0, int(round(shadow_offset_y * ss))))
            sh_mask = sh_mask.filter(ImageFilter.GaussianBlur(radius=shadow_blur * ss * 0.55))
            sh_arr = (np.array(sh_mask, dtype=np.float32) * (shadow_alpha / 255.0)).clip(0, 255).astype(np.uint8)
            sh_rgba = np.zeros((h2, w2, 4), dtype=np.uint8)
            sh_rgba[:, :, 3] = sh_arr
            out2 = Image.alpha_composite(out2, Image.fromarray(sh_rgba, mode="RGBA"))

        fg_arr = np.zeros((h2, w2, 4), dtype=np.uint8)
        fg_arr[:, :, 0] = color_rgb[0]
        fg_arr[:, :, 1] = color_rgb[1]
        fg_arr[:, :, 2] = color_rgb[2]
        fg_arr[:, :, 3] = (np.array(glyph_mask, dtype=np.float32) * (alpha / 255.0)).clip(0, 255).astype(np.uint8)
        out2 = Image.alpha_composite(out2, Image.fromarray(fg_arr, mode="RGBA"))

        out1 = out2.resize((max(2, w2 // ss), max(2, h2 // ss)), Image.Resampling.LANCZOS)
        bbox = out1.getbbox()
        if bbox:
            out1 = out1.crop(bbox)
        return out1


def build_copy_block_sprite(
    tr: MixedFontRenderer,
    block: dict,
    accent_rgb: tuple[int, int, int],
    max_width: int,
) -> Image.Image:
    """Render a multi-line commercial selling-point block (.cb-en + .cb-cn + .cb-sub)."""
    align = block["side"]
    lines_im: list[Image.Image] = []

    if block.get("en"):
        im_en = tr.render_line_rgba(
            block["en"].upper(),
            tr.suite["mono"][0],
            size_px=18,
            color_rgb=accent_rgb,
            tracking_px=2.2,
            shadow_blur=10.0,
            shadow_offset_y=3,
            shadow_alpha=198,
        )
        lines_im.append(im_en)

    if block.get("cn"):
        cn_size = 35
        w_est, _ = tr.measure_line(block["cn"], tr.suite["chinese"][0], cn_size, tracking_px=1.0)
        if w_est > max_width:
            cn_size = max(22, int(cn_size * max_width / max(1, w_est)))
        im_cn = tr.render_line_rgba(
            block["cn"],
            tr.suite["chinese"][0],
            size_px=cn_size,
            color_rgb=(255, 255, 255),
            tracking_px=1.0,
            shadow_blur=13.0,
            shadow_offset_y=4,
            shadow_alpha=210,
        )
        lines_im.append(im_cn)

    if block.get("sub"):
        # Allow explicit \n or soft two-line split if wider than max_width
        sub_lines = [s.strip() for s in str(block["sub"]).splitlines() if s.strip()]
        for sl in sub_lines[:2]:
            sub_sz = 19
            w_est, _ = tr.measure_line(sl, tr.suite["spec"][0], sub_sz, tracking_px=0.5)
            if w_est > max_width:
                sub_sz = max(14, int(sub_sz * max_width / max(1, w_est)))
            im_sub = tr.render_line_rgba(
                sl,
                tr.suite["spec"][0],
                size_px=sub_sz,
                color_rgb=(244, 248, 255),
                alpha=244,
                tracking_px=0.5,
                shadow_blur=10.0,
                shadow_offset_y=3,
                shadow_alpha=192,
            )
            lines_im.append(im_sub)

    if not lines_im:
        return Image.new("RGBA", (4, 4), (0, 0, 0, 0))

    gap = 5
    inner_w = max(im.width for im in lines_im)
    inner_h = sum(im.height for im in lines_im) + gap * (len(lines_im) - 1)

    pill = bool(block.get("pill", False))
    pad_x = 16 if pill else 0
    pad_y = 12 if pill else 0
    tot_w = inner_w + pad_x * 2
    tot_h = inner_h + pad_y * 2

    canvas = Image.new("RGBA", (tot_w, tot_h), (0, 0, 0, 0))
    if pill:
        bg_pill = Image.new("RGBA", (tot_w, tot_h), (0, 0, 0, 0))
        d = ImageDraw.Draw(bg_pill)
        d.rounded_rectangle([0, 0, tot_w - 1, tot_h - 1], radius=14, fill=(10, 14, 24, 138), outline=(255, 255, 255, 58), width=1)
        canvas = Image.alpha_composite(canvas, bg_pill)

    cy = pad_y
    for im in lines_im:
        cx = (tot_w - pad_x - im.width) if align == "right" else pad_x
        canvas.alpha_composite(im, (max(0, cx), cy))
        cy += im.height + gap
    return canvas


def build_footer_left_sprite(tr: MixedFontRenderer, bl: dict, accent_rgb: tuple[int, int, int], max_w: int) -> Image.Image:
    rows: list[Image.Image] = []
    if bl.get("brand"):
        rows.append(tr.render_line_rgba(bl["brand"].upper(), tr.suite["mono"][0], 16, accent_rgb, tracking_px=2.3, shadow_blur=9, shadow_offset_y=3, shadow_alpha=195))
    if bl.get("name"):
        sz = 27
        w_est, _ = tr.measure_line(bl["name"], tr.suite["chinese"][0], sz, 0.8)
        if w_est > max_w:
            sz = max(18, int(sz * max_w / max(1, w_est)))
        rows.append(tr.render_line_rgba(bl["name"], tr.suite["chinese"][0], sz, (255, 255, 255), tracking_px=0.8, shadow_blur=12, shadow_offset_y=4, shadow_alpha=205))
    if bl.get("spec"):
        sz = 17
        w_est, _ = tr.measure_line(bl["spec"], tr.suite["spec"][0], sz, 0.4)
        if w_est > max_w:
            sz = max(13, int(sz * max_w / max(1, w_est)))
        rows.append(tr.render_line_rgba(bl["spec"], tr.suite["spec"][0], sz, (240, 246, 255), alpha=238, tracking_px=0.4, shadow_blur=9, shadow_offset_y=3, shadow_alpha=190))
    if not rows:
        return Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    w = max(r.width for r in rows)
    h = sum(r.height for r in rows) + 4 * (len(rows) - 1)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    y = 0
    for r in rows:
        out.alpha_composite(r, (0, y))
        y += r.height + 4
    return out


def build_footer_right_sprite(tr: MixedFontRenderer, br: dict, accent_rgb: tuple[int, int, int], max_w: int) -> Image.Image:
    rows: list[Image.Image] = []
    if br.get("cn"):
        sz = 50
        w_est, _ = tr.measure_line(br["cn"], tr.suite["slogan"][0], sz, 2.2)
        if w_est > max_w:
            sz = max(28, int(sz * max_w / max(1, w_est)))
        rows.append(tr.render_line_rgba(br["cn"], tr.suite["slogan"][0], sz, (255, 255, 255), tracking_px=2.2, shadow_blur=15, shadow_offset_y=5, shadow_alpha=210))
    if br.get("en"):
        sz = 16
        w_est, _ = tr.measure_line(br["en"].upper(), tr.suite["mono"][0], sz, 2.2)
        if w_est > max_w:
            sz = max(12, int(sz * max_w / max(1, w_est)))
        rows.append(tr.render_line_rgba(br["en"].upper(), tr.suite["mono"][0], sz, accent_rgb, tracking_px=2.2, shadow_blur=9, shadow_offset_y=3, shadow_alpha=195))
    if not rows:
        return Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    w = max(r.width for r in rows)
    h = sum(r.height for r in rows) + 5 * (len(rows) - 1)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    y = 0
    for r in rows:
        out.alpha_composite(r, (w - r.width, y))
        y += r.height + 5
    return out


# ---------------------------------------------------------------------------
# 3D Perspective Projection & Fast Premultiplied uint8 SIMD Compositing Engine
# ---------------------------------------------------------------------------

def to_premultiplied(rgba: np.ndarray) -> np.ndarray:
    """Convert uint8 RGBA [H, W, 4] to uint8 premultiplied [H, W, 4]."""
    arr = rgba.astype(np.uint16)
    a = arr[:, :, 3:4]
    out = np.empty_like(rgba, dtype=np.uint8)
    out[:, :, :3] = ((arr[:, :, :3] * a + 127) // 255).astype(np.uint8)
    out[:, :, 3:4] = rgba[:, :, 3:4]
    return out


def blit_sprite_premult(
    canvas_pre: np.ndarray,
    sprite_pre: np.ndarray,
    x: float,
    y: float,
    opacity: float = 1.0,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    clip_top: int | None = None,
    clip_bottom: int | None = None,
) -> None:
    """Alpha-over blit a premultiplied uint8 sprite onto a premultiplied uint8 plate buffer."""
    if opacity <= 0.004:
        return
    sp = sprite_pre
    sh, sw, _ = sp.shape
    if abs(scale_x - 1.0) > 0.004 or abs(scale_y - 1.0) > 0.004:
        nw = max(2, int(round(sw * scale_x)))
        nh = max(2, int(round(sh * scale_y)))
        x += (sw - nw) * 0.5
        y += (sh - nh) * 0.5
        if HAS_CV2:
            sp = cv2.resize(sp, (nw, nh), interpolation=cv2.INTER_LINEAR)
        else:
            sp = np.array(Image.fromarray(sp, mode="RGBA").resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.uint8)
        sh, sw, _ = sp.shape

    ix = int(round(x))
    iy = int(round(y))
    ch, cw, _ = canvas_pre.shape

    y_min = 0 if clip_top is None else max(0, clip_top)
    y_max = ch if clip_bottom is None else min(ch, clip_bottom)

    dx0 = max(0, ix)
    dy0 = max(y_min, iy)
    dx1 = min(cw, ix + sw)
    dy1 = min(y_max, iy + sh)
    if dx1 <= dx0 or dy1 <= dy0:
        return

    sx0 = dx0 - ix
    sy0 = dy0 - iy
    sub = sp[sy0 : sy0 + (dy1 - dy0), sx0 : sx0 + (dx1 - dx0)].astype(np.uint16)
    if opacity < 0.996:
        op_i = int(round(opacity * 255.0))
        sub = (sub * op_i + 127) // 255

    dst_slice = canvas_pre[dy0:dy1, dx0:dx1]
    inv_a = 255 - sub[:, :, 3:4]
    blended = (dst_slice.astype(np.uint16) * inv_a + 127) // 255 + sub
    np.clip(blended, 0, 255, out=blended)
    dst_slice[:] = blended.astype(np.uint8)


def project_plate_corners(
    poster_w: int,
    poster_h: int,
    vid_w: int,
    vid_h: int,
    z_plate: float,
    rig_scale: float,
    rot_x_deg: float,
    rot_y_deg: float,
    perspective: float = 1600.0,
) -> np.ndarray:
    """Project 4 corners of [0, poster_w] x [0, poster_h] at z_plate under CSS preserve-3d rig transform."""
    hw = poster_w * 0.5
    hh = poster_h * 0.5
    local_corners = np.array([
        [-hw, -hh, z_plate],
        [ hw, -hh, z_plate],
        [ hw,  hh, z_plate],
        [-hw,  hh, z_plate],
    ], dtype=np.float64) * float(rig_scale)

    rx = math.radians(rot_x_deg)
    ry = math.radians(rot_y_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)

    out = np.zeros((4, 2), dtype=np.float32)
    for idx in range(4):
        x, y, z = local_corners[idx]
        x1 = x
        y1 = y * cx - z * sx
        z1 = y * sx + z * cx

        x2 = x1 * cy + z1 * sy
        y2 = y1
        z2 = -x1 * sy + z1 * cy

        denom = max(120.0, perspective - z2)
        scale_p = perspective / denom
        out[idx, 0] = float(vid_w * 0.5 + x2 * scale_p)
        out[idx, 1] = float(vid_h * 0.5 + y2 * scale_p)
    return out


def _solve_pil_perspective_coeffs(src_pts: np.ndarray, dst_pts: np.ndarray) -> tuple[float, ...]:
    matrix = []
    rhs = []
    for (sx, sy), (dx, dy) in zip(src_pts, dst_pts):
        matrix.append([dx, dy, 1, 0, 0, 0, -sx * dx, -sx * dy])
        matrix.append([0, 0, 0, dx, dy, 1, -sy * dx, -sy * dy])
        rhs.append(sx)
        rhs.append(sy)
    res = np.linalg.solve(np.array(matrix, dtype=np.float64), np.array(rhs, dtype=np.float64))
    return tuple(float(v) for v in res)


def warp_and_composite_plate(
    stage_rgb_u8: np.ndarray,
    plate_premult_u8: np.ndarray,
    dst_corners: np.ndarray,
) -> None:
    """Perspective-warp a premultiplied uint8 RGBA plate into its tight bounding box on stage_rgb_u8."""
    vid_h, vid_w, _ = stage_rgb_u8.shape
    ph, pw, _ = plate_premult_u8.shape

    vx0 = max(0, int(math.floor(float(dst_corners[:, 0].min()) - 2)))
    vy0 = max(0, int(math.floor(float(dst_corners[:, 1].min()) - 2)))
    vx1 = min(vid_w, int(math.ceil(float(dst_corners[:, 0].max()) + 3)))
    vy1 = min(vid_h, int(math.ceil(float(dst_corners[:, 1].max()) + 3)))
    if vx1 <= vx0 or vy1 <= vy0:
        return

    rw, rh = vx1 - vx0, vy1 - vy0
    src_pts = np.array([[0, 0], [pw, 0], [pw, ph], [0, ph]], dtype=np.float32)
    shifted_dst = dst_corners - np.array([[vx0, vy0]], dtype=np.float32)

    if HAS_CV2:
        H = cv2.getPerspectiveTransform(src_pts, shifted_dst)
        warped = cv2.warpPerspective(
            plate_premult_u8,
            H,
            (rw, rh),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
    else:
        coeffs = _solve_pil_perspective_coeffs(src_pts, shifted_dst)
        warped = np.array(
            Image.fromarray(plate_premult_u8, mode="RGBA").transform(
                (rw, rh), Image.Transform.PERSPECTIVE, coeffs, Image.Resampling.BILINEAR
            ),
            dtype=np.uint8,
        )

    # Restrict alpha blend to active non-transparent rows (huge speedup on text & foreground plates!)
    row_max = warped[:, :, 3].max(axis=1)
    nz = np.flatnonzero(row_max)
    if len(nz) == 0:
        return
    r0, r1 = int(nz[0]), int(nz[-1]) + 1
    w_sub = warped[r0:r1]
    roi = stage_rgb_u8[vy0 + r0 : vy0 + r1, vx0:vx1]
    a_u16 = w_sub[:, :, 3:4].astype(np.uint16)
    inv_a = 255 - a_u16
    out_u16 = (roi.astype(np.uint16) * inv_a + 127) // 255 + w_sub[:, :, :3].astype(np.uint16)
    np.clip(out_u16, 0, 255, out=out_u16)
    roi[:] = out_u16.astype(np.uint8)


def apply_card_mask_and_rim_inplace(
    plate_u8: np.ndarray,
    card_mask_u8: np.ndarray | None,
    rim_premult_u8: np.ndarray | None,
    rim_opacity: float,
    radius_px: int = 26,
) -> None:
    if card_mask_u8 is not None and radius_px > 0:
        r = radius_px + 2
        for sy, sx in ((slice(0, r), slice(0, r)), (slice(0, r), slice(-r, None)), (slice(-r, None), slice(0, r)), (slice(-r, None), slice(-r, None))):
            p_c = plate_u8[sy, sx]
            m_c = card_mask_u8[sy, sx].astype(np.uint16)
            p_c[:] = ((p_c.astype(np.uint16) * m_c + 127) // 255).astype(np.uint8)
    if rim_premult_u8 is not None and rim_opacity > 0.006:
        op_i = int(round(rim_opacity * 255.0))
        b = max(6, radius_px + 4)
        ph, pw, _ = plate_u8.shape
        # Top strip, bottom strip, middle-left strip, middle-right strip (0.9% of pixels instead of 100%!)
        for sy, sx in (
            (slice(0, b), slice(0, pw)),
            (slice(ph - b, ph), slice(0, pw)),
            (slice(b, ph - b), slice(0, 8)),
            (slice(b, ph - b), slice(pw - 8, pw)),
        ):
            r_sub = (rim_premult_u8[sy, sx].astype(np.uint16) * op_i + 127) // 255
            inv_a = 255 - r_sub[:, :, 3:4]
            dst_s = plate_u8[sy, sx]
            res = (dst_s.astype(np.uint16) * inv_a + 127) // 255 + r_sub
            np.clip(res, 0, 255, out=res)
            dst_s[:] = res.astype(np.uint8)


def transform_image_layer_into_plate(
    img_premult_u8: np.ndarray,
    card_mask_u8: np.ndarray | None,
    tx: float,
    ty: float,
    scale: float,
    rot_deg: float,
    rim_premult_u8: np.ndarray | None,
    rim_opacity: float,
    radius_px: int = 26,
) -> np.ndarray:
    """Apply inner 2D parallax/dolly/levitation inside the rounded card frame [poster_h, poster_w, 4] in uint8."""
    ph, pw, _ = img_premult_u8.shape
    cx, cy = pw * 0.5, ph * 0.5

    if HAS_CV2:
        M = cv2.getRotationMatrix2D((cx, cy), -rot_deg, scale)
        M[0, 2] += tx
        M[1, 2] += ty
        warped = cv2.warpAffine(
            img_premult_u8,
            M,
            (pw, ph),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0, 0),
        )
    else:
        rad = math.radians(rot_deg)
        c_r, s_r = math.cos(rad) / scale, math.sin(rad) / scale
        a, b = c_r, s_r
        c_off = cx - a * (cx + tx) - b * (cy + ty)
        d, e = -s_r, c_r
        f_off = cy - d * (cx + tx) - e * (cy + ty)
        warped = np.array(
            Image.fromarray(img_premult_u8, mode="RGBA").transform(
                (pw, ph), Image.Transform.AFFINE, (a, b, c_off, d, e, f_off), Image.Resampling.BILINEAR
            ),
            dtype=np.uint8,
        )

    apply_card_mask_and_rim_inplace(warped, card_mask_u8, rim_premult_u8, rim_opacity, radius_px)
    return warped


def build_stage_backdrop(
    vid_w: int,
    vid_h: int,
    stage_theme: str,
    accent_rgb: tuple[int, int, int],
    watermark: str,
    tr: MixedFontRenderer,
) -> np.ndarray:
    """Precompute 1080x1920 studio stage radial gradient with subtle anti-banding dither."""
    yy = np.linspace(0.0, 1.0, vid_h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, vid_w, dtype=np.float32)[None, :]

    if stage_theme == "apple-gray":
        dx = (xx - 0.50) / 0.84
        dy = (yy - 0.40) / 0.76
        r = np.clip(np.sqrt(dx * dx + dy * dy), 0.0, 1.0)
        c0 = np.array([245.0, 246.0, 249.0], dtype=np.float32)
        c1 = np.array([229.0, 232.0, 239.0], dtype=np.float32)
        c2 = np.array([207.0, 212.0, 223.0], dtype=np.float32)
        t1 = np.clip(r / 0.5, 0.0, 1.0)[:, :, None]
        t2 = np.clip((r - 0.5) / 0.5, 0.0, 1.0)[:, :, None]
        bg = np.where(r[:, :, None] <= 0.5, c0 + (c1 - c0) * t1, c1 + (c2 - c1) * t2)
        wm_rgb, wm_a = (29, 29, 31), 76
    else:
        dx = (xx - 0.50) * (vid_w / max(vid_w, vid_h))
        dy = (yy - 0.46) * (vid_h / max(vid_w, vid_h))
        r = np.clip(np.sqrt(dx * dx + dy * dy) * 1.65, 0.0, 1.0)
        acc = np.array(accent_rgb, dtype=np.float32)
        base_mid = np.array([9.0, 13.0, 22.0], dtype=np.float32)
        c0 = base_mid * 0.84 + acc * 0.16
        c1 = base_mid
        c2 = np.array([4.0, 6.0, 11.0], dtype=np.float32)
        t1 = np.clip(r / 0.55, 0.0, 1.0)[:, :, None]
        t2 = np.clip((r - 0.55) / 0.45, 0.0, 1.0)[:, :, None]
        bg = np.where(r[:, :, None] <= 0.55, c0 + (c1 - c0) * t1, c1 + (c2 - c1) * t2)
        wm_rgb, wm_a = (255, 255, 255), 68

    # Deterministic 0.7-LSB studio grain prevents H.264 dark gradient banding
    rng = np.random.default_rng(2026)
    noise = rng.normal(0.0, 0.65, size=bg.shape).astype(np.float32)
    bg_u8 = np.clip(bg + noise, 0.0, 255.0).astype(np.uint8)

    if watermark:
        im = Image.fromarray(bg_u8, mode="RGB").convert("RGBA")
        wm_sp = tr.render_line_rgba(watermark, tr.suite["spec"][0], 17, wm_rgb, alpha=wm_a, tracking_px=1.2, shadow_blur=0, shadow_alpha=0)
        im.alpha_composite(wm_sp, (32, 28))
        bg_u8 = np.array(im.convert("RGB"), dtype=np.uint8)

    return bg_u8


def make_rounded_mask_and_rim(w: int, h: int, radius: int, stage_theme: str = "dark") -> tuple[np.ndarray | None, np.ndarray, np.ndarray]:
    """Return (card_mask_u8 [H,W,1] | None, rim_premult_u8 [H,W,4], drop_shadow_premult_u8 [Hs,Ws,4])."""
    ss = 2
    if radius > 0:
        mask2 = Image.new("L", (w * ss, h * ss), 0)
        d = ImageDraw.Draw(mask2)
        d.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
        mask1 = mask2.resize((w, h), Image.Resampling.LANCZOS)
        card_mask_u8: np.ndarray | None = np.array(mask1, dtype=np.uint8)[:, :, None]
    else:
        mask1 = Image.new("L", (w, h), 255)
        card_mask_u8 = None

    rim2 = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    dr = ImageDraw.Draw(rim2)
    outer_col = (45, 58, 82, 130) if stage_theme == "apple-gray" else (255, 255, 255, 220)
    inner_col = (255, 255, 255, 255)
    if radius > 0:
        dr.rounded_rectangle([1, 1, w * ss - 2, h * ss - 2], radius=max(1, radius * ss), outline=outer_col, width=3)
        dr.rounded_rectangle([4, 4, w * ss - 5, h * ss - 5], radius=max(1, radius * ss - 3), outline=inner_col, width=3)
    else:
        dr.rectangle([2, 2, w * ss - 3, h * ss - 3], outline=inner_col, width=4)
    rim1 = rim2.resize((w, h), Image.Resampling.LANCZOS)
    rim_premult = to_premultiplied(np.array(rim1, dtype=np.uint8))

    # Card drop shadow texture (padded by 72px on each side)
    spad = 72
    sh_mask = Image.new("L", (w + spad * 2, h + spad * 2), 0)
    sh_mask.paste(mask1, (spad, spad + 18))
    sh_mask = sh_mask.filter(ImageFilter.GaussianBlur(radius=34))
    sh_factor = 0.34 if stage_theme == "apple-gray" else 0.70
    sh_rgba = np.zeros((h + spad * 2, w + spad * 2, 4), dtype=np.uint8)
    sh_rgba[:, :, 3] = (np.array(sh_mask, dtype=np.float32) * sh_factor).clip(0, 255).astype(np.uint8)
    return card_mask_u8, rim_premult, to_premultiplied(sh_rgba)


# ---------------------------------------------------------------------------
# Offline HyperFrames Bundle Generator (Zero External URLs)
# ---------------------------------------------------------------------------

def esc_html(text: str) -> str:
    return html.escape(str(text or "")).replace("\n", "<br/>")


def write_offline_hyperframes_bundle(
    bundle_dir: Path,
    cfg: dict,
    suite: dict[str, tuple[Path, str]],
    bg_rgb: np.ndarray,
    fg_rgbas: list[np.ndarray],
    vid_w: int,
    vid_h: int,
    poster_w: int,
    poster_h: int,
    accent_hex: str,
    headline_resolved: dict,
    back_blocks_resolved: list[dict],
    front_blocks_resolved: list[dict],
    plate_specs: list[dict],
    depth: dict,
) -> dict:
    """Emit a 100% self-contained HyperFrames composition in bundle_dir (zero external network calls)."""
    assets_dir = bundle_dir / "assets"
    fonts_out = assets_dir / "fonts"
    js_out = assets_dir / "js"
    fonts_out.mkdir(parents=True, exist_ok=True)
    js_out.mkdir(parents=True, exist_ok=True)

    shutil.copy2(TIMELINE_JS, js_out / "timeline-runtime.js")

    # Stage image layers
    Image.fromarray(bg_rgb, mode="RGB").save(assets_dir / "L1.jpg", quality=94)
    for idx, fg in enumerate(fg_rgbas, start=2):
        Image.fromarray(fg, mode="RGBA").save(assets_dir / f"L{idx}.png", optimize=True)

    # Copy only the fonts actually used by this poster + @font-face declarations
    copied_fonts: dict[str, str] = {}
    font_faces_css: list[str] = []
    for role_key in ("display", "spec", "mono", "chinese", "slogan"):
        ttf_path, _ = suite[role_key]
        if ttf_path.name not in copied_fonts:
            shutil.copy2(ttf_path, fonts_out / ttf_path.name)
            copied_fonts[ttf_path.name] = f"PosterFont_{len(copied_fonts) + 1}"
            fam_alias = copied_fonts[ttf_path.name]
            font_faces_css.append(
                f"@font-face {{ font-family: '{fam_alias}'; src: url('assets/fonts/{ttf_path.name}') format('truetype'); font-display: block; }}"
            )

    css_display = copied_fonts[suite["display"][0].name]
    css_spec = copied_fonts[suite["spec"][0].name]
    css_mono = copied_fonts[suite["mono"][0].name]
    css_cn = copied_fonts[suite["chinese"][0].name]
    css_slogan = copied_fonts[suite["slogan"][0].name]

    pad_x = 56 if cfg["canvas_mode"] == "fullbleed" else 36
    pad_top = 118 if cfg["canvas_mode"] == "fullbleed" else 32
    pad_bot = 168 if cfg["canvas_mode"] == "fullbleed" else 34
    radius_px = 0 if cfg["canvas_mode"] == "fullbleed" else 26

    def blocks_to_html(items: list[dict], prefix: str) -> str:
        out = []
        for bi, b in enumerate(items):
            align = "right" if b["side"] == "right" else "left"
            pos_css = f"right:{pad_x}px;text-align:right;" if align == "right" else f"left:{pad_x}px;text-align:left;"
            pill_cls = " copy-pill" if b.get("pill") else ""
            out.append(
                f'<div class="copy-block{pill_cls}" id="{prefix}{bi}" data-side="{align}" style="top:{b["resolved_top_px"]}px;{pos_css}">'
                + (f'<div class="cb-en">{esc_html(b["en"])}</div>' if b.get("en") else "")
                + (f'<div class="cb-cn">{esc_html(b["cn"])}</div>' if b.get("cn") else "")
                + (f'<div class="cb-sub">{esc_html(b["sub"])}</div>' if b.get("sub") else "")
                + "</div>"
            )
        return "\n".join(out)

    n_layers = 1 + len(fg_rgbas)
    hero_idx = int(cfg["hero_idx"])
    hero_asset = f"assets/L{hero_idx}.png"

    plates_html: list[str] = []
    for p in plate_specs:
        if p["kind"] == "image":
            cls = "plate plate-bg" if p["is_bg"] else "plate plate-fg"
            plates_html.append(
                f'<div class="{cls}" id="{p["id"]}">'
                f'<img class="layer-img" id="{p["imgId"]}" src="{p["asset"]}" alt="{p["id"]}" />'
                f'<div class="plate-rim" id="{p["rimId"]}"></div>'
                f"</div>"
            )
        elif p["kind"] == "text_back":
            plates_html.append(
                f'<div class="plate plate-text-back" id="plateTextBack">'
                f'<div class="plane-inner" id="typoBackPlane">'
                f'<div class="hero-headline" style="top:{headline_resolved["top_px"]}px;font-size:{headline_resolved["font_size"]}px;color:{headline_resolved["color"]};">'
                f'<span class="hl-left" id="hlLeft">{esc_html(headline_resolved["left"])}</span>'
                f'<span class="hl-right" id="hlRight">{esc_html(headline_resolved["right"])}</span>'
                f"</div>"
                f'{blocks_to_html(back_blocks_resolved, "backBlk")}'
                f"</div>"
                f'<div class="cast-shadow" id="castShadow"></div>'
                f'<div class="plate-rim" id="rimTextBack"></div>'
                f"</div>"
            )
        elif p["kind"] == "text_front":
            tl_html = f'<div class="corner-tag top-left" id="topLeftTag">{esc_html(cfg["top_left_tag"])}</div>' if cfg["top_left_tag"] else ""
            tr_html = f'<div class="corner-tag top-right" id="topRightTag">{esc_html(cfg["top_right_tag"])}</div>' if cfg["top_right_tag"] else ""
            bl = cfg["bottom_left"]
            bl_html = ""
            if bl and any(bl.values()):
                bl_html = (
                    f'<div class="bot-left" id="botLeft">'
                    + (f'<div class="pm-brand">{esc_html(bl["brand"])}</div>' if bl.get("brand") else "")
                    + (f'<div class="pm-name">{esc_html(bl["name"])}</div>' if bl.get("name") else "")
                    + (f'<div class="pm-spec">{esc_html(bl["spec"])}</div>' if bl.get("spec") else "")
                    + "</div>"
                )
            br = cfg["bottom_right"]
            br_html = ""
            if br and any(br.values()):
                br_html = (
                    f'<div class="bot-right" id="botRight">'
                    + (f'<div class="slogan-cn">{esc_html(br["cn"])}</div>' if br.get("cn") else "")
                    + (f'<div class="slogan-en">{esc_html(br["en"])}</div>' if br.get("en") else "")
                    + "</div>"
                )
            plates_html.append(
                f'<div class="plate plate-front" id="plateFront">'
                f'<div class="plane-inner" id="typoFrontPlane">'
                f"{tl_html}{tr_html}{blocks_to_html(front_blocks_resolved, 'frontBlk')}{bl_html}{br_html}"
                f"</div>"
                f'<div class="plate-rim" id="rimFront"></div>'
                f"</div>"
            )

    if cfg["stage_theme"] == "apple-gray":
        stage_bg_css = "radial-gradient(ellipse 84% 76% at 50% 40%, #F5F6F9 0%, #E5E8EF 50%, #CFD4DF 100%)"
        wm_color = "rgba(29, 29, 31, 0.28)"
        plate_shadow_css = "0 32px 84px rgba(18, 28, 46, 0.24)"
    else:
        stage_bg_css = f"radial-gradient(circle at 50% 46%, {accent_hex}26 0%, #090d16 55%, #04060b 100%)"
        wm_color = "rgba(255, 255, 255, 0.26)"
        plate_shadow_css = "0 36px 96px rgba(0, 0, 0, 0.78)"

    dur = cfg["duration"]
    s_factor = dur / 12.0
    t_b2 = round(2.2 * s_factor, 3)
    d_b2a = round(2.8 * s_factor, 3)
    t_b2b = round(5.0 * s_factor, 3)
    d_b2b = round(3.0 * s_factor, 3)
    t_b3 = round(8.05 * s_factor, 3)
    d_b3a = round(1.3 * s_factor, 3)
    t_b3b = round(9.35 * s_factor, 3)
    d_b3b = round(1.1 * s_factor, 3)
    t_b3c = round(10.5 * s_factor, 3)
    d_b3c = round(1.4 * s_factor, 3)

    entry_style = cfg["entry_style"]
    motion_style = cfg["motion_style"]
    if entry_style == "editorial_mask":
        entry_js = (
            "    PosterTimeline.set('.hero-headline', { overflow: 'hidden', paddingBottom: '12px' });\n"
            "    tl.set(['#hlLeft', '#hlRight'], { opacity: 0, y: 72, scaleX: 1.05 }, 0);\n"
            "    tl.set('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', { opacity: 0, y: 24 }, 0);\n"
            "    tl.set('#castShadow', { opacity: 0 }, 0);\n"
            f"    tl.to(st, {{ dolly: 0.16, duration: {round(1.0*s_factor,3)}, ease: 'power2.out' }}, 0);\n"
            f"    tl.to(['#hlLeft', '#hlRight'], {{ opacity: 1, y: 0, scaleX: 1.0, duration: {round(1.35*s_factor,3)}, ease: 'power3.out' }}, {round(0.75*s_factor,3)});\n"
            f"    tl.to('#castShadow', {{ opacity: 0.56, duration: {round(0.85*s_factor,3)}, ease: 'power2.out' }}, {round(1.05*s_factor,3)});\n"
            f"    tl.to('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', {{ opacity: 1, y: 0, duration: {round(0.85*s_factor,3)}, stagger: 0.09, ease: 'power2.out' }}, {round(1.3*s_factor,3)});"
        )
    elif entry_style == "zero_g_scale":
        entry_js = (
            "    tl.set('.hero-headline', { opacity: 0, y: 74, scale: 1.18 }, 0);\n"
            "    tl.set('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', { opacity: 0, y: 34 }, 0);\n"
            "    tl.set('#castShadow', { opacity: 0 }, 0);\n"
            f"    tl.to(st, {{ dolly: 0.16, duration: {round(1.0*s_factor,3)}, ease: 'power2.out' }}, 0);\n"
            f"    tl.to('.hero-headline', {{ opacity: 1, y: 0, scale: 1.0, duration: {round(1.15*s_factor,3)}, ease: 'power4.out' }}, {round(0.75*s_factor,3)});\n"
            f"    tl.to('#castShadow', {{ opacity: 0.58, duration: {round(0.80*s_factor,3)}, ease: 'power2.out' }}, {round(0.98*s_factor,3)});\n"
            f"    tl.to('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', {{ opacity: 1, y: 0, duration: {round(0.85*s_factor,3)}, stagger: 0.08, ease: 'power3.out' }}, {round(1.2*s_factor,3)});"
        )
    elif entry_style == "counter_stack":
        entry_js = (
            "    tl.set('#hlLeft', { opacity: 0, x: -115 }, 0);\n"
            "    tl.set('#hlRight', { opacity: 0, x: 115 }, 0);\n"
            "    tl.set('.copy-block[data-side=\"left\"], #topLeftTag, #botLeft', { opacity: 0, x: -45 }, 0);\n"
            "    tl.set('.copy-block[data-side=\"right\"], #topRightTag, #botRight', { opacity: 0, x: 45 }, 0);\n"
            "    tl.set('#castShadow', { opacity: 0 }, 0);\n"
            f"    tl.to(st, {{ dolly: 0.16, duration: {round(1.0*s_factor,3)}, ease: 'power2.out' }}, 0);\n"
            f"    tl.to('#hlLeft', {{ opacity: 1, x: 0, duration: {round(0.95*s_factor,3)}, ease: 'power3.out' }}, {round(0.75*s_factor,3)});\n"
            f"    tl.to('#hlRight', {{ opacity: 1, x: 0, duration: {round(0.95*s_factor,3)}, ease: 'power3.out' }}, {round(0.88*s_factor,3)});\n"
            f"    tl.to('#castShadow', {{ opacity: 0.58, duration: {round(0.80*s_factor,3)}, ease: 'power2.out' }}, {round(0.98*s_factor,3)});\n"
            f"    tl.to('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', {{ opacity: 1, x: 0, duration: {round(0.72*s_factor,3)}, stagger: 0.08, ease: 'power3.out' }}, {round(1.18*s_factor,3)});"
        )
    else:
        dx_val = 20 if motion_style == "subtle" else 110
        entry_js = (
            f"    tl.set('#hlLeft', {{ opacity: 0, x: -{dx_val} }}, 0);\n"
            f"    tl.set('#hlRight', {{ opacity: 0, x: {dx_val} }}, 0);\n"
            f"    tl.set('.copy-block[data-side=\"left\"], #topLeftTag, #botLeft', {{ opacity: 0, x: -{int(dx_val * 0.55)} }}, 0);\n"
            f"    tl.set('.copy-block[data-side=\"right\"], #topRightTag, #botRight', {{ opacity: 0, x: {int(dx_val * 0.55)} }}, 0);\n"
            "    tl.set('#castShadow', { opacity: 0 }, 0);\n"
            f"    tl.to(st, {{ dolly: 0.16, duration: {round(1.0*s_factor,3)}, ease: 'power2.out' }}, 0);\n"
            f"    tl.to(['#hlLeft', '#hlRight'], {{ opacity: 1, x: 0, duration: {round(0.92*s_factor,3)}, ease: 'power3.out' }}, {round(0.75*s_factor,3)});\n"
            f"    tl.to('#castShadow', {{ opacity: 0.58, duration: {round(0.80*s_factor,3)}, ease: 'power2.out' }}, {round(0.98*s_factor,3)});\n"
            f"    tl.to('.copy-block, #topLeftTag, #topRightTag, #botLeft, #botRight', {{ opacity: 1, x: 0, duration: {round(0.72*s_factor,3)}, stagger: 0.08, ease: 'power3.out' }}, {round(1.18*s_factor,3)});"
        )

    if cfg["explode_plates"]:
        beat3_js = (
            f"    tl.to(st, {{ camX: -0.2, camY: 0.08, rotY: DEPTH.sideRy, rotX: 7.5, explode: 1, dolly: 0.65, duration: {d_b3a}, ease: 'power3.inOut' }}, {t_b3});\n"
            f"    tl.to(st, {{ rotY: DEPTH.sideRy * 0.86, rotX: 6.2, duration: {d_b3b}, ease: 'sine.inOut' }}, {t_b3b});\n"
            f"    tl.to(st, {{ camX: 0, camY: 0, rotY: 0, rotX: 0, explode: 0, dolly: 0.45, duration: {d_b3c}, ease: 'power3.inOut' }}, {t_b3c});"
        )
    else:
        beat3_js = f"    tl.to(st, {{ camX: 0, camY: 0, rotY: 0, rotX: 0, dolly: 0.55, duration: {round(3.6*s_factor,3)}, ease: 'sine.inOut' }}, {t_b3});"

    font_faces_joined = "\n    ".join(font_faces_css)
    html_out = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>3D Spatial Typography Poster</title>
  <script src="assets/js/timeline-runtime.js"></script>
  <style>
    {font_faces_joined}
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    html, body {{
      width: {vid_w}px; height: {vid_h}px; overflow: hidden;
      background: #060910;
      font-family: '{css_spec}', '{css_cn}', sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    #root {{
      position: relative; width: {vid_w}px; height: {vid_h}px; overflow: hidden;
      background: {stage_bg_css};
      display: flex; align-items: center; justify-content: center;
    }}
    .watermark {{
      position: absolute; top: 28px; left: 32px; z-index: 100;
      font-family: '{css_spec}', '{css_cn}', sans-serif; font-size: 16px; font-weight: 700;
      color: {wm_color}; pointer-events: none;
    }}
    .poster-rig {{
      position: relative; width: {poster_w}px; height: {poster_h}px;
      transform-style: preserve-3d;
      transform: perspective(1600px) rotateY(0deg) rotateX(0deg);
      will-change: transform;
    }}
    .plate {{
      position: absolute; inset: 0; border-radius: {radius_px}px; overflow: hidden;
      backface-visibility: hidden; will-change: transform, opacity;
    }}
    .plate-bg {{ box-shadow: {plate_shadow_css}; }}
    .plate-fg, .plate-text-back, .plate-front {{ background: transparent; pointer-events: none; }}
    .layer-img {{
      position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover;
      will-change: transform, filter;
    }}
    .plane-inner {{ position: absolute; inset: 0; will-change: transform; }}
    .plate-rim {{
      position: absolute; inset: 0; border-radius: {radius_px}px;
      border: 2px solid rgba(255, 255, 255, 0); pointer-events: none; z-index: 40;
    }}
    .hero-headline {{
      position: absolute; left: 0; right: 0; text-align: center; line-height: 0.92;
      font-family: '{css_display}', '{css_cn}', sans-serif;
      font-weight: 900; letter-spacing: -0.015em;
      text-shadow: 0 10px 34px rgba(0,0,0,0.45);
      white-space: nowrap;
    }}
    .hl-left, .hl-right {{ display: inline-block; will-change: transform, opacity; }}
    .cast-shadow {{
      position: absolute; inset: 0;
      background: url('{hero_asset}') center / cover no-repeat;
      filter: brightness(0) blur(14px);
      mix-blend-mode: multiply; opacity: 0; pointer-events: none; will-change: transform, opacity;
    }}
    .copy-block {{ position: absolute; max-width: {int(poster_w * 0.44)}px; will-change: transform, opacity; }}
    .copy-pill {{ background: rgba(10,14,24,0.54); border: 1px solid rgba(255,255,255,0.22); border-radius: 14px; padding: 12px 16px; }}
    .cb-en {{ font-family: '{css_mono}', '{css_cn}', monospace; font-size: 18px; font-weight: 700; letter-spacing: 0.14em; color: {accent_hex}; text-shadow: 0 3px 12px rgba(0,0,0,0.72); }}
    .cb-cn {{ font-family: '{css_cn}', sans-serif; font-size: 35px; font-weight: 800; color: #ffffff; margin-top: 5px; text-shadow: 0 4px 18px rgba(0,0,0,0.78); }}
    .cb-sub {{ font-family: '{css_spec}', '{css_cn}', sans-serif; font-size: 19px; color: rgba(244,248,255,0.95); margin-top: 5px; line-height: 1.42; text-shadow: 0 3px 12px rgba(0,0,0,0.72); }}
    .corner-tag {{
      position: absolute; top: {pad_top}px; font-family: '{css_mono}', '{css_cn}', monospace;
      font-size: 17px; font-weight: 700; letter-spacing: 0.14em; color: rgba(248,250,255,0.96);
      text-shadow: 0 3px 14px rgba(0,0,0,0.72); will-change: transform, opacity;
    }}
    .corner-tag.top-left {{ left: {pad_x}px; }}
    .corner-tag.top-right {{ right: {pad_x}px; text-align: right; }}
    .bot-left {{ position: absolute; left: {pad_x}px; bottom: {pad_bot}px; will-change: transform, opacity; }}
    .pm-brand {{ font-family: '{css_mono}', monospace; font-size: 16px; letter-spacing: 0.18em; color: {accent_hex}; }}
    .pm-name {{ font-family: '{css_cn}', sans-serif; font-size: 27px; font-weight: 800; color: #ffffff; margin-top: 4px; text-shadow: 0 4px 16px rgba(0,0,0,0.75); }}
    .pm-spec {{ font-family: '{css_spec}', '{css_cn}', sans-serif; font-size: 17px; color: rgba(240,246,255,0.92); margin-top: 4px; }}
    .bot-right {{ position: absolute; right: {pad_x}px; bottom: {pad_bot}px; text-align: right; will-change: transform, opacity; }}
    .slogan-cn {{ font-family: '{css_slogan}', '{css_cn}', sans-serif; font-size: 50px; font-weight: 900; letter-spacing: 0.05em; color: #ffffff; line-height: 1.05; text-shadow: 0 6px 24px rgba(0,0,0,0.78); }}
    .slogan-en {{ font-family: '{css_mono}', monospace; font-size: 16px; font-weight: 700; letter-spacing: 0.16em; color: {accent_hex}; margin-top: 6px; text-shadow: 0 3px 12px rgba(0,0,0,0.72); }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="poster-3d" data-width="{vid_w}" data-height="{vid_h}" data-start="0" data-duration="{dur}">
    {f'<div class="watermark">{esc_html(cfg["watermark"])}</div>' if cfg["watermark"] else ''}
    <div class="poster-rig" id="posterRig">
      {"".join(plates_html)}
    </div>
  </div>
  <script>
    const DEPTH = {json.dumps(depth)};
    const PLATES = {json.dumps(plate_specs)};
    const LEVITATE = {json.dumps(cfg["levitate_hero"])};
    const DURATION = {dur};

    const rig = document.getElementById('posterRig');
    const castShadow = document.getElementById('castShadow');
    const plateEls = PLATES.map((p, idx) => ({{
      spec: p,
      idx,
      el: document.getElementById(p.id),
      img: p.imgId ? document.getElementById(p.imgId) : null,
      rim: document.getElementById(p.rimId),
      plane: p.kind === 'text_back' ? document.getElementById('typoBackPlane') : (p.kind === 'text_front' ? document.getElementById('typoFrontPlane') : null),
    }}));

    const st = {{ camX: 0, camY: 0, rotY: 0, rotX: 0, dolly: 0, explode: 0, levPhase: 0, blurL1: 0 }};

    function renderFrame() {{
      const rigScale = 1.0 - 0.08 * st.explode;
      rig.style.transform = `perspective(1600px) scale(${{rigScale.toFixed(4)}}) rotateY(${{st.rotY.toFixed(3)}}deg) rotateX(${{st.rotX.toFixed(3)}}deg)`;
      let heroTx = 0, heroTy = 0, heroScale = 1.08, backTx = 0, backTy = 0;

      for (const item of plateEls) {{
        const p = item.spec;
        const baseZ = (item.idx - plateEls.length * 0.5) * 2.5;
        const z = baseZ + p.norm * (DEPTH.explodeSpan * 0.5) * st.explode;
        item.el.style.transform = `translateZ(${{z.toFixed(2)}}px)`;
        if (item.rim) {{
          item.rim.style.borderColor = `rgba(255, 255, 255, ${{(0.46 * st.explode).toFixed(3)}})`;
        }}
        const tx = st.camX * DEPTH.maxX * p.norm;
        const ty = st.camY * DEPTH.maxY * p.norm;

        if (p.kind === 'image' && item.img) {{
          const baseScale = 1.10;
          const dollyDelta = p.is_bg ? DEPTH.dollyBg * st.dolly : DEPTH.dollyFg * ((p.norm + 1) * 0.5) * st.dolly;
          const sc = baseScale + dollyDelta;
          let levY = 0, levR = 0;
          if (p.is_hero && LEVITATE) {{
            levY = Math.sin(st.levPhase) * DEPTH.levY;
            levR = Math.cos(st.levPhase * 0.7) * DEPTH.levRot;
          }}
          item.img.style.transform = `translate3d(${{tx.toFixed(2)}}px, ${{(ty + levY).toFixed(2)}}px, 0) rotate(${{levR.toFixed(2)}}deg) scale(${{sc.toFixed(4)}})`;
          if (p.is_bg) item.img.style.filter = `blur(${{st.blurL1.toFixed(2)}}px)`;
          if (p.is_hero) {{ heroTx = tx; heroTy = ty + levY; heroScale = sc; }}
        }} else if (item.plane) {{
          item.plane.style.transform = `translate3d(${{tx.toFixed(2)}}px, ${{ty.toFixed(2)}}px, 0)`;
          if (p.kind === 'text_back') {{ backTx = tx; backTy = ty; }}
        }}
      }}

      if (castShadow) {{
        const sx = (heroTx - backTx) * 0.65 + st.camX * DEPTH.shadowShift * 0.4;
        const sy = (heroTy - backTy) * 0.65 + 10;
        castShadow.style.transform = `translate3d(${{sx.toFixed(2)}}px, ${{sy.toFixed(2)}}px, 0) scale(${{heroScale.toFixed(4)}})`;
      }}
    }}

    const tl = PosterTimeline.timeline({{ paused: true, onUpdate: renderFrame }});
{entry_js}
    tl.to(st, {{ camX: 0.90, camY: 0.30, rotY: DEPTH.orbitRy, rotX: -DEPTH.orbitRx, dolly: 0.65, blurL1: DEPTH.blurL1, duration: {d_b2a}, ease: 'sine.inOut' }}, {t_b2});
    tl.to(st, {{ camX: -0.92, camY: -0.26, rotY: -DEPTH.orbitRy, rotX: DEPTH.orbitRx, dolly: 1.0, duration: {d_b2b}, ease: 'sine.inOut' }}, {t_b2b});
    tl.to(st, {{ levPhase: Math.PI * 3.5, duration: DURATION, ease: 'none' }}, 0);
{beat3_js}

    window.__timelines = window.__timelines || {{}};
    window.__timelines['poster-3d'] = tl;
    window.addEventListener('hf-seek', function (e) {{
      if (e && e.detail && typeof e.detail.time === 'number') tl.seek(e.detail.time);
    }});
    tl.seek(0);
  </script>
</body>
</html>
"""
    if "http://" in html_out or "https://" in html_out:
        raise RenderError("EXTERNAL_URL_FORBIDDEN", "Generated bundle unexpectedly contained an external HTTP/HTTPS URL.")

    (bundle_dir / "index.html").write_text(html_out, encoding="utf-8")
    (bundle_dir / "hyperframes.json").write_text(
        json.dumps(
            {
                "name": "poster-3d",
                "version": "2.0.0",
                "entry": "index.html",
                "width": vid_w,
                "height": vid_h,
                "fps": cfg["fps"],
                "duration": dur,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return {"entry_html": str(bundle_dir / "index.html"), "fonts_staged": list(copied_fonts.keys())}


# ---------------------------------------------------------------------------
# QA Contact Sheets (Layers QA + 6-Keyframe Video QA)
# ---------------------------------------------------------------------------

def save_layers_qa_sheet(qa_path: Path, orig_card_rgb: np.ndarray, bg_rgb: np.ndarray, fg_rgbas: list[np.ndarray]) -> list[dict]:
    ph, pw, _ = bg_rgb.shape
    tw = 300
    th = max(120, int(round(tw * ph / pw)))

    cb = np.zeros((th, tw, 3), dtype=np.uint8)
    for y in range(0, th, 16):
        for x in range(0, tw, 16):
            cb[y : y + 16, x : x + 16] = 38 if ((x // 16 + y // 16) % 2 == 0) else 56
    cb_pil = Image.fromarray(cb, "RGB").convert("RGBA")

    panels: list[tuple[str, Image.Image]] = [
        ("Framed Source", Image.fromarray(orig_card_rgb, "RGB").resize((tw, th), Image.Resampling.LANCZOS)),
        ("L1 Clean BG", Image.fromarray(bg_rgb, "RGB").resize((tw, th), Image.Resampling.LANCZOS)),
    ]
    recomp = Image.fromarray(bg_rgb, "RGB").convert("RGBA").resize((tw, th), Image.Resampling.LANCZOS)
    layer_stats: list[dict] = [
        {"layer": "L1", "size": [pw, ph], "mode": "RGB", "alpha_zero_pct": 0.0, "alpha_ok": True}
    ]
    for idx, fg in enumerate(fg_rgbas, start=2):
        zero_pct = round(float((fg[:, :, 3] == 0).mean() * 100.0), 1)
        fg_small = Image.fromarray(fg, "RGBA").resize((tw, th), Image.Resampling.LANCZOS)
        recomp = Image.alpha_composite(recomp, fg_small)
        panels.append((f"L{idx} RGBA ({zero_pct}% empty)", Image.alpha_composite(cb_pil, fg_small).convert("RGB")))
        layer_stats.append({
            "layer": f"L{idx}",
            "size": [pw, ph],
            "mode": "RGBA",
            "alpha_zero_pct": zero_pct,
            "alpha_ok": bool(5.0 < zero_pct < 99.5),
        })

    panels.append(("Re-Composited", recomp.convert("RGB")))
    sheet = Image.new("RGB", (tw * len(panels), th + 40), (11, 15, 24))
    draw = ImageDraw.Draw(sheet)
    for idx, (label, img) in enumerate(panels):
        sheet.paste(img, (idx * tw, 40))
        draw.text((idx * tw + 10, 12), label, fill=(238, 244, 255))
    sheet.save(qa_path)
    return layer_stats


def save_keyframes_qa_sheet(qa_path: Path, captured_frames: list[tuple[float, np.ndarray]]) -> None:
    if not captured_frames:
        return
    fh, fw, _ = captured_frames[0][1].shape
    if fh >= fw:
        tw = 340
        th = int(round(tw * fh / fw))
    else:
        tw = 560
        th = int(round(tw * fh / fw))

    cols = 3
    rows = (len(captured_frames) + cols - 1) // cols
    sheet = Image.new("RGB", (tw * cols, th * rows), (8, 10, 16))
    for idx, (ts, rgb) in enumerate(captured_frames):
        thumb = Image.fromarray(rgb, "RGB").resize((tw, th), Image.Resampling.LANCZOS)
        d = ImageDraw.Draw(thumb)
        d.rectangle([10, 10, 128, 38], fill=(8, 11, 18))
        d.text((20, 17), f"t = {ts:.2f}s", fill=(245, 248, 255))
        sheet.paste(thumb, ((idx % cols) * tw, (idx // cols) * th))
    sheet.save(qa_path)


# ---------------------------------------------------------------------------
# Optional Seedream Two-Stage / Env API Helper
# ---------------------------------------------------------------------------

def maybe_handle_seedream_background(
    cfg: dict,
    work_dir: Path,
    src_rgb_arr: np.ndarray,
    union_alpha: np.ndarray,
) -> tuple[np.ndarray | None, dict | None]:
    """Handle optional Seedream 5.0 Pro background fill when explicitly requested via background config."""
    bg_cfg = cfg["background"]
    if bg_cfg.get("image"):
        locked = lb.apply_external_background(src_rgb_arr, union_alpha, bg_cfg["image"])
        return locked, {"provider": "seedream-external-image", "original_bg_locked": True}

    if bg_cfg.get("mode") != "seedream":
        return None, None

    h, w, _ = src_rgb_arr.shape
    dilate_px = max(9, int(round(min(h, w) * 0.018)))
    mask_pil = Image.fromarray(((union_alpha > 18).astype(np.uint8)) * 255, mode="L").filter(ImageFilter.MaxFilter(size=dilate_px | 1))
    hole = np.array(mask_pil, dtype=np.uint8) > 32

    # Choose high-contrast solid marker color absent from background
    marker = np.array([255, 0, 255], dtype=np.uint8)
    req_arr = src_rgb_arr.copy()
    req_arr[hole] = marker
    req_path = work_dir / "background-request.png"
    Image.fromarray(req_arr, "RGB").save(req_path)

    scene_note = f" Scene context: {bg_cfg['scene']}" if bg_cfg.get("scene") else ""
    prompt = (
        "Remove the solid #FF00FF magenta cutout region and reconstruct only the missing natural background surface, "
        "continuing the exact surrounding lighting, perspective, depth of field, and material texture. "
        "Keep all non-magenta pixels completely unchanged. Do not add any person, product, text, logo, or extra object."
        + scene_note
    )

    api_key = os.environ.get("ARK_API_KEY") or os.environ.get("SEEDREAM_API_KEY")
    model_id = bg_cfg.get("model") or os.environ.get("BANANA3_SEEDREAM_MODEL") or os.environ.get("REDTHREAD_SEEDREAM_MODEL") or os.environ.get("ARK_IMAGE_MODEL")

    if api_key and model_id:
        b64_req = base64.b64encode(req_path.read_bytes()).decode("ascii")
        payload = {
            "model": model_id,
            "prompt": prompt,
            "image": f"data:image/png;base64,{b64_req}",
            "response_format": "b64_json",
        }
        req = Request(
            f"{ARK_BASE_URL}/images/generations",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=bg_cfg.get("timeout", 180)) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            b64_out = body["data"][0]["b64_json"]
            gen_path = work_dir / "background-generated.png"
            gen_path.write_bytes(base64.b64decode(b64_out))
            locked = lb.apply_external_background(src_rgb_arr, union_alpha, gen_path)
            return locked, {"provider": "seedream-ark-api", "original_bg_locked": True}
        except (HTTPError, URLError, KeyError, ValueError) as exc:
            raise RenderError("BACKGROUND_API_FAILED", f"Seedream background request failed: {exc}", "Stop or use default automatic background synthesis.") from exc

    # No sandbox API key: return structured needs_background response (exit 2) for two-stage host tool continuation
    needs_resp = {
        "status": "needs_background",
        "background": {
            "requested_model": "Seedream 5.0 Pro",
            "request_image": str(req_path),
            "reference_image": {
                "path": str(req_path),
                "relative_path": artifact_relative_path(req_path),
            },
            "prompt": prompt,
            "target_size": [w, h],
        },
    }
    return None, needs_resp


# ---------------------------------------------------------------------------
# Main End-to-End Orchestrator
# ---------------------------------------------------------------------------

def locate_ffmpeg() -> str | None:
    for candidate in (
        shutil.which("ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
        "/opt/aiservice/render/node_modules/ffmpeg-static/ffmpeg",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    opt_root = Path("/opt/aiservice/render/node_modules")
    if opt_root.is_dir():
        for p in opt_root.glob("**/ffmpeg"):
            if p.is_file() and os.access(p, os.X_OK):
                return str(p)
    try:
        import imageio_ffmpeg  # type: ignore
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def auto_segment_macos_if_needed(source_rgb_path: Path, work_dir: Path, subject_point: list[float] | None) -> Path:
    if sys.platform != "darwin":
        raise RenderError(
            "MASK_REQUIRED",
            "mask (or masks) is required.",
            "Run host tool subject_cutout on the target subject, upload the cutout via sandbox_upload_files, and pass its sandbox path in 'mask'.",
        )
    swift_script = SCRIPT_DIR / "segment_macos.swift"
    out_mask = work_dir / "auto_vision_mask.png"
    cmd = ["swift", str(swift_script), str(source_rgb_path), str(out_mask)]
    if subject_point is not None:
        cmd.extend([str(subject_point[0]), str(subject_point[1])])
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0 or not out_mask.exists():
        raise RenderError("SEGMENTATION_FAILED", proc.stderr.strip() or "Apple Vision segmentation failed.", "Provide an explicit mask path.")
    return out_mask


def run_pipeline(cfg: dict, out_dir: Path) -> tuple[dict, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / "work"
    outputs_dir = out_dir / "outputs"
    bundle_dir = out_dir / "bundle"
    work_dir.mkdir(parents=True, exist_ok=True)
    outputs_dir.mkdir(parents=True, exist_ok=True)
    bundle_dir.mkdir(parents=True, exist_ok=True)

    # 1. Resolve offline font suite & verify 100% glyph coverage before doing heavy work
    suite = font_catalog.resolve_font_suite(cfg["font_style"], cfg["fonts"])
    tr = MixedFontRenderer(suite)
    all_copy: list[str] = [
        cfg["headline"]["left"],
        cfg["headline"]["right"],
        cfg["top_left_tag"],
        cfg["top_right_tag"],
        cfg["watermark"],
    ]
    for blk in cfg["back_blocks"] + cfg["front_blocks"]:
        all_copy.extend([blk.get("en", ""), blk.get("cn", ""), blk.get("sub", "")])
    if cfg["bottom_left"]:
        all_copy.extend(list(cfg["bottom_left"].values()))
    if cfg["bottom_right"]:
        all_copy.extend(list(cfg["bottom_right"].values()))
    tr.verify_all_strings(all_copy)

    # 2. Load EXIF-corrected source image & parse cutout mask(s)
    src_im = lb.load_exif_rgb(cfg["source"])
    orig_w, orig_h = src_im.size
    src_arr = np.array(src_im, dtype=np.uint8)

    mask_paths = list(cfg["masks"])
    segmentation_source = "external-mask"
    if not mask_paths:
        norm_src_png = work_dir / "source_exif.png"
        src_im.save(norm_src_png)
        mask_paths = [auto_segment_macos_if_needed(norm_src_png, work_dir, cfg["subject_point"])]
        segmentation_source = "macos-vision-fallback"

    raw_alphas = [lb.parse_cutout_alpha(mp, (orig_w, orig_h)) for mp in mask_paths]

    # Optional solid letterbox trim synchronized across source and all masks
    border_trimmed = False
    if cfg["trim_border"]:
        crop_box = lb.detect_solid_border_crop(src_arr, raw_alphas)
        if crop_box is not None:
            cx0, cy0, cx1, cy1 = crop_box
            src_arr = src_arr[cy0:cy1, cx0:cx1]
            raw_alphas = [a[cy0:cy1, cx0:cx1] for a in raw_alphas]
            border_trimmed = True

    # Subtract nearer foreground masks from farther midground masks so overlapping regions never double-render
    disjoint_alphas: list[np.ndarray] = []
    nearer_union = np.zeros_like(raw_alphas[0], dtype=np.float32)
    for alpha in reversed(raw_alphas):
        af = alpha.astype(np.float32)
        occluded_af = np.clip(af * (1.0 - nearer_union / 255.0), 0.0, 255.0).astype(np.uint8)
        disjoint_alphas.append(occluded_af)
        nearer_union = np.maximum(nearer_union, af)
    disjoint_alphas.reverse()

    union_alpha = np.zeros_like(disjoint_alphas[0], dtype=np.uint8)
    for a in disjoint_alphas:
        union_alpha = np.maximum(union_alpha, a)

    # 3. Synthesize clean L1 background (Scheme A automatic, or Seedream continuation)
    seedream_bg, seedream_info = maybe_handle_seedream_background(cfg, work_dir, src_arr, union_alpha)
    if seedream_info and seedream_info.get("status") == "needs_background":
        return seedream_info, 2

    if seedream_bg is not None:
        clean_bg_full = seedream_bg
        bg_complexity = 0.0
        bg_meta = seedream_info or {"provider": "seedream", "original_bg_locked": True}
    else:
        clean_bg_full, bg_complexity = lb.synthesize_clean_background(src_arr, union_alpha)
        bg_meta = {"provider": "builtin-multiscale-inpaint", "original_bg_locked": True, "bg_complexity": bg_complexity}

    fg_rgbas_full = [lb.defringe_foreground_rgba(src_arr, a) for a in disjoint_alphas]

    # 4. Resolve canvas dimensions (Default: 1080x1920 vertical!) & adaptive subject-preserving card framing
    cur_h, cur_w, _ = src_arr.shape
    canvas_mode = cfg["canvas_mode"]
    if canvas_mode == "vertical":
        vid_w, vid_h = 1080, 1920
        poster_w = 920
        raw_card_h = int(round(poster_w * cur_h / max(1, cur_w)))
        # Clamp card height to editorial vertical range [1240..1540] so landscape/square photos also frame cleanly!
        poster_h = max(1240, min(1540, raw_card_h)) // 2 * 2
    elif canvas_mode == "fullbleed":
        if cfg["orientation"] == "landscape" or (cfg["orientation"] == "auto" and cur_w > cur_h * 1.15):
            vid_w, vid_h = 1920, 1080
        else:
            vid_w, vid_h = 1080, 1920
        poster_w, poster_h = vid_w, vid_h
    else:
        vid_w, vid_h = 1920, 1080
        poster_h = 920
        raw_card_w = int(round(poster_h * cur_w / max(1, cur_h)))
        poster_w = max(660, min(880, raw_card_w)) // 2 * 2

    bg_card, fg_cards, frame_meta = lb.frame_layers_to_target(clean_bg_full, fg_rgbas_full, poster_w, poster_h)
    orig_framed_bg, _, _ = lb.frame_layers_to_target(src_arr, fg_rgbas_full, poster_w, poster_h)

    # Apply subtle optical top masthead & bottom footer editorial scrim onto L1 ONLY when photo highlights are bright/busy,
    # keeping hero foreground L2 100% bright while guaranteeing effortless white-text legibility over sunlit leaves/sky!
    top_band_h = max(32, int(round(poster_h * 0.28)))
    bot_band_h = max(32, int(round(poster_h * 0.22)))
    luma_card = 0.299 * bg_card[:, :, 0].astype(np.float32) + 0.587 * bg_card[:, :, 1].astype(np.float32) + 0.114 * bg_card[:, :, 2].astype(np.float32)
    top_p88 = float(np.percentile(luma_card[:top_band_h, :], 88))
    bot_p88 = float(np.percentile(luma_card[poster_h - bot_band_h :, :], 88))
    scrim_mult = np.ones((poster_h, 1, 1), dtype=np.float32)
    if top_p88 > 125.0:
        top_strength = min(0.42, max(0.14, (top_p88 - 105.0) / 310.0))
        t_curve = 0.5 * (1.0 + np.cos(np.linspace(0.0, math.pi, top_band_h, dtype=np.float32)))
        scrim_mult[:top_band_h, 0, 0] *= (1.0 - top_strength * t_curve)
    if bot_p88 > 125.0 and (cfg["bottom_left"] or cfg["bottom_right"]):
        bot_strength = min(0.38, max(0.12, (bot_p88 - 105.0) / 330.0))
        b_curve = 0.5 * (1.0 - np.cos(np.linspace(0.0, math.pi, bot_band_h, dtype=np.float32)))
        scrim_mult[poster_h - bot_band_h :, 0, 0] *= (1.0 - bot_strength * b_curve)
    bg_card = np.clip(bg_card.astype(np.float32) * scrim_mult, 0.0, 255.0).astype(np.uint8)

    # Save Layers QA sheet
    qa_layers_path = work_dir / "qa_layers.png"
    layer_stats = save_layers_qa_sheet(qa_layers_path, orig_framed_bg, bg_card, fg_cards)

    # Resolve accent color
    accent_hex = cfg["accent_color"] or derive_accent_color(fg_cards[-1], cfg["stage_theme"])
    accent_rgb = parse_hex_color(accent_hex, "accent_color")

    # 5. Layout Typography Elements with Auto-Fit & Mobile Vertical Safe-Zone Clamping
    pad_x = 56 if canvas_mode == "fullbleed" else 36
    pad_top = 118 if canvas_mode == "fullbleed" else 34
    pad_bot = 168 if canvas_mode == "fullbleed" else 36
    safe_inner_w = poster_w - pad_x * 2

    hl_cfg = cfg["headline"]
    hl_text_full = hl_cfg["left"] + hl_cfg["right"]
    default_hl_size = int(round(poster_w * 0.275))
    req_hl_size = int(hl_cfg["font_size"]) if hl_cfg.get("font_size") else default_hl_size
    req_hl_size = max(52, min(int(poster_w * 0.36), req_hl_size))

    # Measure & auto-fit headline so it NEVER clips horizontally
    est_w, _ = tr.measure_line(hl_text_full, suite["display"][0], req_hl_size, tracking_px=-1.5)
    if est_w > safe_inner_w:
        req_hl_size = max(44, int(math.floor(req_hl_size * (safe_inner_w / float(est_w)) * 0.96)))

    hl_color_rgb = parse_hex_color(hl_cfg["color"], "headline.color")
    sp_hl_left = tr.render_line_rgba(
        hl_cfg["left"], suite["display"][0], req_hl_size, hl_color_rgb, tracking_px=-1.2, shadow_blur=17.0, shadow_offset_y=6, shadow_alpha=195
    ) if hl_cfg["left"] else Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    sp_hl_right = tr.render_line_rgba(
        hl_cfg["right"], suite["display"][0], req_hl_size, hl_color_rgb, tracking_px=-1.2, shadow_blur=17.0, shadow_offset_y=6, shadow_alpha=195
    ) if hl_cfg["right"] else Image.new("RGBA", (2, 2), (0, 0, 0, 0))

    hl_gap = 14 if (hl_cfg["left"].endswith(" ") or hl_cfg["right"].startswith(" ")) else 2
    hl_total_w = sp_hl_left.width + (hl_gap if (hl_cfg["left"] and hl_cfg["right"]) else 0) + sp_hl_right.width
    hl_max_h = max(sp_hl_left.height, sp_hl_right.height)

    # Editorial Masthead Rule: keep headline locked in the upper masthead golden zone (top 6%..19.5%)
    # instead of sinking to the middle of the frame on full-body wide shots!
    subj_top_norm = frame_meta["subject_box_in_card"][1]
    if hl_cfg.get("top_px") is not None:
        hl_top_px = int(hl_cfg["top_px"])
    elif hl_cfg.get("top_ratio") is not None:
        hl_top_px = int(round(float(hl_cfg["top_ratio"]) * poster_h))
    else:
        min_top = pad_top + (34 if (cfg["top_left_tag"] or cfg["top_right_tag"]) else 8)
        max_top = int(round(poster_h * 0.22))
        if subj_top_norm <= 0.33:
            ideal_top = int(round(subj_top_norm * poster_h - hl_max_h * 0.56))
        else:
            # Distant environmental subject: anchor prominently in upper magazine masthead zone
            ideal_top = int(round(poster_h * 0.115))
        hl_top_px = max(min_top, min(max(min_top, max_top), ideal_top))

    hl_x_left = int(round((poster_w - hl_total_w) * 0.5))
    hl_x_right = hl_x_left + sp_hl_left.width + (hl_gap if (hl_cfg["left"] and hl_cfg["right"]) else 0)
    headline_resolved = {
        "left": hl_cfg["left"],
        "right": hl_cfg["right"],
        "top_px": hl_top_px,
        "font_size": req_hl_size,
        "color": hl_cfg["color"],
    }

    # Anti-clutter guardrail: if >=4 copy zones are already populated and both top corner tags were filled,
    # keep only top_left_tag so the upper masthead breathes like a luxury cover.
    active_zones = int(bool(cfg["front_blocks"])) + len(cfg["front_blocks"]) + int(bool(cfg["bottom_left"])) + int(bool(cfg["bottom_right"]))
    eff_tr_tag = "" if (cfg["top_left_tag"] and cfg["top_right_tag"] and active_zones >= 3) else cfg["top_right_tag"]
    cfg["top_right_tag"] = eff_tr_tag

    # Resolve corner tags & footers (tuned for 540x960 mobile transcode legibility)
    sp_tl = (
        tr.render_line_rgba(cfg["top_left_tag"].upper(), suite["mono"][0], 17, (248, 250, 255), alpha=245, tracking_px=2.0, shadow_blur=9, shadow_offset_y=3, shadow_alpha=198)
        if cfg["top_left_tag"] else None
    )
    sp_tr = (
        tr.render_line_rgba(eff_tr_tag.upper(), suite["mono"][0], 17, (248, 250, 255), alpha=245, tracking_px=2.0, shadow_blur=9, shadow_offset_y=3, shadow_alpha=198)
        if eff_tr_tag else None
    )

    footer_max_w = int(round(safe_inner_w * 0.48))
    sp_bl = build_footer_left_sprite(tr, cfg["bottom_left"], accent_rgb, footer_max_w) if (cfg["bottom_left"] and any(cfg["bottom_left"].values())) else None
    sp_br = build_footer_right_sprite(tr, cfg["bottom_right"], accent_rgb, footer_max_w) if (cfg["bottom_right"] and any(cfg["bottom_right"].values())) else None

    footer_reserved_y = poster_h - pad_bot - max(sp_bl.height if sp_bl else 0, sp_br.height if sp_br else 0) - 24

    def layout_block_sprites(blocks: list[dict], base_ratio: float, is_front: bool = False) -> tuple[list[dict], list[tuple[np.ndarray, int, int, str]]]:
        resolved_list: list[dict] = []
        sprites_out: list[tuple[np.ndarray, int, int, str]] = []
        next_free_y = {"left": max(pad_top + 40, hl_top_px + int(hl_max_h * 0.85)), "right": max(pad_top + 40, hl_top_px + int(hl_max_h * 0.85))}
        max_blk_w = int(round(safe_inner_w * 0.45))
        is_portrait = (poster_h >= poster_w)
        for idx, blk in enumerate(blocks):
            sp_im = build_copy_block_sprite(tr, blk, accent_rgb, max_blk_w)
            side = blk["side"]
            if blk.get("top_px") is not None:
                ty = int(blk["top_px"])
            elif blk.get("top_ratio") is not None:
                ty = int(round(float(blk["top_ratio"]) * poster_h))
            else:
                # In vertical mobile videos, keep auto left-side blocks below 0.57 to avoid platform middle-left watermarks
                side_base = (0.58 if (is_front and is_portrait and side == "left") else (0.52 if (is_front and is_portrait) else base_ratio))
                ty = int(round(poster_h * (side_base + idx * 0.14)))
            ty = max(next_free_y[side], min(footer_reserved_y - sp_im.height, ty))
            next_free_y[side] = ty + sp_im.height + 18
            tx = (poster_w - pad_x - sp_im.width) if side == "right" else pad_x
            b_copy = dict(blk)
            b_copy["resolved_top_px"] = ty
            resolved_list.append(b_copy)
            sprites_out.append((to_premultiplied(np.array(sp_im, dtype=np.uint8)), tx, ty, side))
        return resolved_list, sprites_out

    back_blocks_resolved, back_block_sprites = layout_block_sprites(cfg["back_blocks"], 0.34, is_front=False)
    front_blocks_resolved, front_block_sprites = layout_block_sprites(cfg["front_blocks"], 0.52, is_front=True)

    # 6. Build Ordered Z-Plates (Strictly Monotonic Z, Zero Plane Intersection)
    n_layers = 1 + len(fg_cards)
    hero_idx = int(cfg["hero_layer_raw"]) if cfg["hero_layer_raw"] is not None else n_layers
    hero_idx = max(2, min(n_layers, hero_idx))
    cfg["hero_idx"] = hero_idx

    text_back_after = int(cfg["text_back_after_raw"]) if cfg["text_back_after_raw"] is not None else (hero_idx - 1)
    text_back_after = max(1, min(n_layers - 1, text_back_after))

    plate_specs: list[dict] = []
    for idx in range(1, n_layers + 1):
        norm = -1.0 + 2.0 * (idx - 1) / max(1, n_layers - 1)
        plate_specs.append({
            "kind": "image",
            "layer_idx": idx,
            "id": f"plateL{idx}",
            "imgId": f"layerL{idx}",
            "rimId": f"rimL{idx}",
            "asset": "assets/L1.jpg" if idx == 1 else f"assets/L{idx}.png",
            "is_bg": (idx == 1),
            "is_hero": (idx == hero_idx),
            "norm": round(norm, 4),
        })
        if idx == text_back_after:
            next_norm = -1.0 + 2.0 * idx / max(1, n_layers - 1)
            plate_specs.append({
                "kind": "text_back",
                "id": "plateTextBack",
                "rimId": "rimTextBack",
                "norm": round((norm + next_norm) * 0.5, 4),
            })

    has_front = bool(front_block_sprites or sp_tl or sp_tr or sp_bl or sp_br)
    if has_front:
        plate_specs.append({
            "kind": "text_front",
            "id": "plateFront",
            "rimId": "rimFront",
            "norm": 1.34,
        })

    depth = dict(DEPTH_PRESETS[cfg["depth_intensity"]])
    # When using builtin non-AI background inpaint on high-complexity scenes (foliage, cafe chairs, street clutter),
    # tighten photo-to-photo explosion span so L1 only reveals the crisp texture-cloned rim (zero blurry hole),
    # while plateFront (norm=1.34) still delivers dramatic 4-plate 3D glass separation!
    if seedream_bg is None and bg_complexity >= 0.26:
        atten_factor = 1.0 - 0.32 * min(1.0, (bg_complexity - 0.22) / 0.65)
        depth["sideRy"] = round(depth["sideRy"] * max(0.72, atten_factor), 2)
        depth["explodeSpan"] = round(depth["explodeSpan"] * max(0.68, atten_factor), 1)
        depth["maxX"] = round(depth["maxX"] * max(0.76, atten_factor), 1)

    # 7. Write Offline HyperFrames HTML Bundle (Zero External Network Calls)
    bundle_meta = write_offline_hyperframes_bundle(
        bundle_dir=bundle_dir,
        cfg=cfg,
        suite=suite,
        bg_rgb=bg_card,
        fg_rgbas=fg_cards,
        vid_w=vid_w,
        vid_h=vid_h,
        poster_w=poster_w,
        poster_h=poster_h,
        accent_hex=accent_hex,
        headline_resolved=headline_resolved,
        back_blocks_resolved=back_blocks_resolved,
        front_blocks_resolved=front_blocks_resolved,
        plate_specs=plate_specs,
        depth=depth,
    )

    # 8. Build Deterministic 60fps Scalar Timeline for True 3D Multi-Plate Renderer
    dur = cfg["duration"]
    s_f = dur / 12.0
    front_items_order: list[tuple[str, np.ndarray, int, int, str]] = []
    if sp_tl is not None:
        front_items_order.append(("tl", to_premultiplied(np.array(sp_tl, dtype=np.uint8)), pad_x, pad_top, "left"))
    if sp_tr is not None:
        front_items_order.append(("tr", to_premultiplied(np.array(sp_tr, dtype=np.uint8)), poster_w - pad_x - sp_tr.width, pad_top, "right"))
    for bi, (sp_pre, bx, by, bside) in enumerate(front_block_sprites):
        front_items_order.append((f"fb{bi}", sp_pre, bx, by, bside))
    if sp_bl is not None:
        front_items_order.append(("bl", to_premultiplied(np.array(sp_bl, dtype=np.uint8)), pad_x, poster_h - pad_bot - sp_bl.height, "left"))
    if sp_br is not None:
        front_items_order.append(("br", to_premultiplied(np.array(sp_br, dtype=np.uint8)), poster_w - pad_x - sp_br.width, poster_h - pad_bot - sp_br.height, "right"))

    all_anim_items: list[tuple[str, str]] = [(f"bb{i}", b[3]) for i, b in enumerate(back_block_sprites)] + [(it[0], it[4]) for it in front_items_order]

    init_state: dict[str, float] = {
        "camX": 0.0, "camY": 0.0, "rotY": 0.0, "rotX": 0.0,
        "dolly": 0.0, "explode": 0.0, "levPhase": 0.0, "blurL1": 0.0,
        "hlL_op": 0.0, "hlL_x": 0.0, "hlL_y": 0.0, "hlL_sc": 1.0, "hlL_sx": 1.0,
        "hlR_op": 0.0, "hlR_x": 0.0, "hlR_y": 0.0, "hlR_sc": 1.0, "hlR_sx": 1.0,
        "cast_op": 0.0,
    }
    for key_id, _ in all_anim_items:
        init_state[f"{key_id}_op"] = 0.0
        init_state[f"{key_id}_x"] = 0.0
        init_state[f"{key_id}_y"] = 0.0

    tl = ScalarTimeline(init_state)
    tl.to({"dolly": 0.16}, 0.0, 1.0 * s_f, "power2.out")
    tl.to({"levPhase": math.pi * 3.5}, 0.0, dur, "none")

    es = cfg["entry_style"]
    if es == "editorial_mask":
        tl.set_val("hlL_y", 72.0, 0.0)
        tl.set_val("hlR_y", 72.0, 0.0)
        tl.set_val("hlL_sx", 1.05, 0.0)
        tl.set_val("hlR_sx", 1.05, 0.0)
        tl.to({"hlL_op": 1.0, "hlL_y": 0.0, "hlL_sx": 1.0, "hlR_op": 1.0, "hlR_y": 0.0, "hlR_sx": 1.0}, 0.75 * s_f, 1.35 * s_f, "power3.out")
        tl.to({"cast_op": 0.56}, 1.05 * s_f, 0.85 * s_f, "power2.out")
        for idx, (kid, _) in enumerate(all_anim_items):
            tl.set_val(f"{kid}_y", 24.0, 0.0)
            tl.to({f"{kid}_op": 1.0, f"{kid}_y": 0.0}, 1.30 * s_f + idx * 0.09 * s_f, 0.85 * s_f, "power2.out")
    elif es == "zero_g_scale":
        tl.set_val("hlL_y", 74.0, 0.0)
        tl.set_val("hlR_y", 74.0, 0.0)
        tl.set_val("hlL_sc", 1.18, 0.0)
        tl.set_val("hlR_sc", 1.18, 0.0)
        tl.to({"hlL_op": 1.0, "hlL_y": 0.0, "hlL_sc": 1.0, "hlR_op": 1.0, "hlR_y": 0.0, "hlR_sc": 1.0}, 0.75 * s_f, 1.15 * s_f, "power4.out")
        tl.to({"cast_op": 0.58}, 0.98 * s_f, 0.80 * s_f, "power2.out")
        for idx, (kid, _) in enumerate(all_anim_items):
            tl.set_val(f"{kid}_y", 34.0, 0.0)
            tl.to({f"{kid}_op": 1.0, f"{kid}_y": 0.0}, 1.20 * s_f + idx * 0.08 * s_f, 0.85 * s_f, "power3.out")
    elif es == "counter_stack":
        tl.set_val("hlL_x", -115.0, 0.0)
        tl.set_val("hlR_x", 115.0, 0.0)
        tl.to({"hlL_op": 1.0, "hlL_x": 0.0}, 0.75 * s_f, 0.95 * s_f, "power3.out")
        tl.to({"hlR_op": 1.0, "hlR_x": 0.0}, 0.88 * s_f, 0.95 * s_f, "power3.out")
        tl.to({"cast_op": 0.58}, 0.98 * s_f, 0.80 * s_f, "power2.out")
        for idx, (kid, kside) in enumerate(all_anim_items):
            tl.set_val(f"{kid}_x", -45.0 if kside == "left" else 45.0, 0.0)
            tl.to({f"{kid}_op": 1.0, f"{kid}_x": 0.0}, 1.18 * s_f + idx * 0.08 * s_f, 0.72 * s_f, "power3.out")
    else:
        dx_v = 20.0 if cfg["motion_style"] == "subtle" else 110.0
        tl.set_val("hlL_x", -dx_v, 0.0)
        tl.set_val("hlR_x", dx_v, 0.0)
        tl.to({"hlL_op": 1.0, "hlL_x": 0.0, "hlR_op": 1.0, "hlR_x": 0.0}, 0.75 * s_f, 0.92 * s_f, "power3.out")
        tl.to({"cast_op": 0.58}, 0.98 * s_f, 0.80 * s_f, "power2.out")
        for idx, (kid, kside) in enumerate(all_anim_items):
            tl.set_val(f"{kid}_x", (-0.55 * dx_v) if kside == "left" else (0.55 * dx_v), 0.0)
            tl.to({f"{kid}_op": 1.0, f"{kid}_x": 0.0}, 1.18 * s_f + idx * 0.08 * s_f, 0.72 * s_f, "power3.out")

    # Beat 2: 3D Commercial Parallax Sweep
    tl.to({"camX": 0.90, "camY": 0.30, "rotY": depth["orbitRy"], "rotX": -depth["orbitRx"], "dolly": 0.65, "blurL1": depth["blurL1"]}, 2.2 * s_f, 2.8 * s_f, "sine.inOut")
    tl.to({"camX": -0.92, "camY": -0.26, "rotY": -depth["orbitRy"], "rotX": depth["orbitRx"], "dolly": 1.0}, 5.0 * s_f, 3.0 * s_f, "sine.inOut")

    # Beat 3: Multi-plate 3D Glass Explosion or Gentle Luxury Float
    if cfg["explode_plates"]:
        tl.to({"camX": -0.20, "camY": 0.08, "rotY": depth["sideRy"], "rotX": 7.5, "explode": 1.0, "dolly": 0.65}, 8.05 * s_f, 1.3 * s_f, "power3.inOut")
        tl.to({"rotY": depth["sideRy"] * 0.86, "rotX": 6.2}, 9.35 * s_f, 1.1 * s_f, "sine.inOut")
        tl.to({"camX": 0.0, "camY": 0.0, "rotY": 0.0, "rotX": 0.0, "explode": 0.0, "dolly": 0.45}, 10.5 * s_f, 1.4 * s_f, "power3.inOut")
    else:
        tl.to({"camX": 0.0, "camY": 0.0, "rotY": 0.0, "rotX": 0.0, "dolly": 0.55}, 8.05 * s_f, 3.6 * s_f, "sine.inOut")

    # 9. Precompute GPU-style Premultiplied uint8 Textures & Settled Static Text Plates
    stage_base_u8 = build_stage_backdrop(vid_w, vid_h, cfg["stage_theme"], accent_rgb, cfg["watermark"], tr)
    radius_px = 0 if canvas_mode == "fullbleed" else 26
    card_mask_u8, rim_premult, card_shadow_premult = make_rounded_mask_and_rim(poster_w, poster_h, radius_px, cfg["stage_theme"])

    bg_rgba_sharp = np.dstack([bg_card, np.full((poster_h, poster_w), 255, dtype=np.uint8)])
    bg_blur_pil = Image.fromarray(bg_card, "RGB").filter(ImageFilter.GaussianBlur(radius=max(0.5, depth["blurL1"] * 1.15)))
    bg_rgba_blur = np.dstack([np.array(bg_blur_pil, dtype=np.uint8), np.full((poster_h, poster_w), 255, dtype=np.uint8)])

    l1_sharp_pre = to_premultiplied(bg_rgba_sharp)
    l1_blur_pre = to_premultiplied(bg_rgba_blur)
    fg_pre_list = [to_premultiplied(fg) for fg in fg_cards]
    touches_bottom = bool(frame_meta.get("touches_bottom", False))

    # Soft cast shadow texture derived from hero silhouette alpha (pre-baked at full 0.58 opacity for fast blit)
    hero_alpha_pil = Image.fromarray(fg_cards[hero_idx - 2][:, :, 3], mode="L").filter(ImageFilter.GaussianBlur(radius=14))
    cast_sh_rgba = np.zeros((poster_h, poster_w, 4), dtype=np.uint8)
    cast_sh_rgba[:, :, 3] = np.array(hero_alpha_pil, dtype=np.uint8)
    cast_sh_pre = to_premultiplied(cast_sh_rgba)

    hl_left_pre = to_premultiplied(np.array(sp_hl_left, dtype=np.uint8)) if hl_cfg["left"] else None
    hl_right_pre = to_premultiplied(np.array(sp_hl_right, dtype=np.uint8)) if hl_cfg["right"] else None
    hl_clip_bottom = (hl_top_px + hl_max_h + 10) if es == "editorial_mask" else None

    # Pre-bake settled static text canvases (used once Beat 1 entrance settles for 5x faster Beat 2 & Beat 3!)
    settled_front_pre = np.zeros((poster_h, poster_w, 4), dtype=np.uint8)
    for _, sp_pre, bx, by, _ in front_items_order:
        blit_sprite_premult(settled_front_pre, sp_pre, bx, by, opacity=1.0)

    settled_back_text_pre = np.zeros((poster_h, poster_w, 4), dtype=np.uint8)
    if hl_left_pre is not None:
        blit_sprite_premult(settled_back_text_pre, hl_left_pre, hl_x_left, hl_top_px, opacity=1.0)
    if hl_right_pre is not None:
        blit_sprite_premult(settled_back_text_pre, hl_right_pre, hl_x_right, hl_top_px, opacity=1.0)
    for sp_pre, bx, by, _ in back_block_sprites:
        blit_sprite_premult(settled_back_text_pre, sp_pre, bx, by, opacity=1.0)

    t_entrance_settled = (1.35 + 0.88 + 0.12 * max(1, len(all_anim_items))) * s_f

    def synthesize_frame(t: float) -> np.ndarray:
        st = tl.evaluate(t)
        frame = stage_base_u8.copy()
        rig_scale = 1.0 - 0.08 * st["explode"]
        rim_op = 0.52 * st["explode"]
        is_settled = (t >= t_entrance_settled)

        # 0) Render card drop shadow behind L1 (only in non-fullbleed stage modes)
        if canvas_mode != "fullbleed":
            l1_base_z = (0 - len(plate_specs) * 0.5) * 2.5 + plate_specs[0]["norm"] * (depth["explodeSpan"] * 0.5) * st["explode"] - 12.0
            spad = 72
            sh_corners = project_plate_corners(
                poster_w + spad * 2, poster_h + spad * 2, vid_w, vid_h,
                l1_base_z, rig_scale, st["rotX"], st["rotY"],
            )
            warp_and_composite_plate(frame, card_shadow_premult, sh_corners)

        hero_norm = -1.0 + 2.0 * (hero_idx - 1) / max(1, n_layers - 1)
        hero_sc = 1.10 + depth["dollyFg"] * ((hero_norm + 1.0) * 0.5) * st["dolly"]
        max_upward_shift = -poster_h * (hero_sc - 1.0) * 0.48
        hero_tx = st["camX"] * depth["maxX"] * hero_norm
        raw_hero_ty = st["camY"] * depth["maxY"] * hero_norm + (math.sin(st["levPhase"]) * depth["levY"] if cfg["levitate_hero"] else 0.0)
        hero_ty = max(max_upward_shift, raw_hero_ty) if touches_bottom else raw_hero_ty

        for p_idx, p in enumerate(plate_specs):
            base_z = (p_idx - len(plate_specs) * 0.5) * 2.5
            z_val = base_z + p["norm"] * (depth["explodeSpan"] * 0.5) * st["explode"]
            tx = st["camX"] * depth["maxX"] * p["norm"]
            ty = st["camY"] * depth["maxY"] * p["norm"]

            if p["kind"] == "image":
                l_idx = p["layer_idx"]
                if l_idx == 1:
                    b_blend = min(1.0, max(0.0, st["blurL1"] / max(0.01, depth["blurL1"])))
                    if b_blend <= 0.03:
                        src_pre = l1_sharp_pre
                    elif b_blend >= 0.97:
                        src_pre = l1_blur_pre
                    elif HAS_CV2:
                        src_pre = cv2.addWeighted(l1_sharp_pre, 1.0 - b_blend, l1_blur_pre, b_blend, 0.0)
                    else:
                        w_i = int(round(b_blend * 255))
                        src_pre = ((l1_sharp_pre.astype(np.uint16) * (255 - w_i) + l1_blur_pre.astype(np.uint16) * w_i + 127) // 255).astype(np.uint8)
                    # Unified 1.10 base scale matches foreground at camX=0 so zero inpaint halo ever leaks in front view!
                    sc = 1.10 + depth["dollyBg"] * st["dolly"]
                    eff_ty = max(-poster_h * (sc - 1.0) * 0.48, ty) if touches_bottom else ty
                    lev_r = 0.0
                else:
                    src_pre = fg_pre_list[l_idx - 2]
                    sc = 1.10 + depth["dollyFg"] * ((p["norm"] + 1.0) * 0.5) * st["dolly"]
                    if p["is_hero"] and cfg["levitate_hero"]:
                        lev_y = math.sin(st["levPhase"]) * depth["levY"]
                        lev_r = math.cos(st["levPhase"] * 0.7) * depth["levRot"]
                    else:
                        lev_y, lev_r = 0.0, 0.0
                    eff_ty = max(-poster_h * (sc - 1.0) * 0.48, ty + lev_y) if touches_bottom else (ty + lev_y)
                plate_buf = transform_image_layer_into_plate(src_pre, card_mask_u8, tx, eff_ty, sc, lev_r, rim_premult, rim_op, radius_px)

            elif p["kind"] == "text_back":
                if is_settled:
                    plate_buf = transform_image_layer_into_plate(settled_back_text_pre, None, tx, ty, 1.0, 0.0, None, 0.0)
                else:
                    plate_buf = np.zeros((poster_h, poster_w, 4), dtype=np.uint8)
                    if hl_left_pre is not None:
                        blit_sprite_premult(
                            plate_buf, hl_left_pre,
                            hl_x_left + tx + st["hlL_x"], hl_top_px + ty + st["hlL_y"],
                            opacity=st["hlL_op"], scale_x=st["hlL_sc"] * st["hlL_sx"], scale_y=st["hlL_sc"],
                            clip_bottom=None if hl_clip_bottom is None else int(round(hl_clip_bottom + ty)),
                        )
                    if hl_right_pre is not None:
                        blit_sprite_premult(
                            plate_buf, hl_right_pre,
                            hl_x_right + tx + st["hlR_x"], hl_top_px + ty + st["hlR_y"],
                            opacity=st["hlR_op"], scale_x=st["hlR_sc"] * st["hlR_sx"], scale_y=st["hlR_sc"],
                            clip_bottom=None if hl_clip_bottom is None else int(round(hl_clip_bottom + ty)),
                        )
                    for bi, (sp_pre, bx, by, _) in enumerate(back_block_sprites):
                        blit_sprite_premult(
                            plate_buf, sp_pre,
                            bx + tx + st[f"bb{bi}_x"], by + ty + st[f"bb{bi}_y"],
                            opacity=st[f"bb{bi}_op"],
                        )
                if st["cast_op"] > 0.008:
                    csx = (hero_tx - tx) * 0.65 + st["camX"] * depth["shadowShift"] * 0.4
                    csy = (hero_ty - ty) * 0.65 + 10.0
                    sh_warped = transform_image_layer_into_plate(cast_sh_pre, None, csx, csy, hero_sc, 0.0, None, 0.0)
                    op_i = int(round(float(st["cast_op"]) * 255.0))
                    sh_a = (sh_warped[:, :, 3:4].astype(np.uint16) * op_i + 127) // 255
                    inv_a = 255 - sh_a
                    plate_buf[:, :, :3] = ((plate_buf[:, :, :3].astype(np.uint16) * inv_a + 127) // 255).astype(np.uint8)
                    plate_buf[:, :, 3:4] = np.clip((plate_buf[:, :, 3:4].astype(np.uint16) * inv_a + 127) // 255 + sh_a, 0, 255).astype(np.uint8)
                apply_card_mask_and_rim_inplace(plate_buf, card_mask_u8, rim_premult, rim_op, radius_px)

            else:  # text_front
                if is_settled:
                    plate_buf = transform_image_layer_into_plate(settled_front_pre, card_mask_u8, tx, ty, 1.0, 0.0, rim_premult, rim_op, radius_px)
                else:
                    plate_buf = np.zeros((poster_h, poster_w, 4), dtype=np.uint8)
                    for kid, sp_pre, bx, by, _ in front_items_order:
                        blit_sprite_premult(
                            plate_buf, sp_pre,
                            bx + tx + st[f"{kid}_x"], by + ty + st[f"{kid}_y"],
                            opacity=st[f"{kid}_op"],
                        )
                    apply_card_mask_and_rim_inplace(plate_buf, card_mask_u8, rim_premult, rim_op, radius_px)

            corners = project_plate_corners(poster_w, poster_h, vid_w, vid_h, z_val, rig_scale, st["rotX"], st["rotY"])
            warp_and_composite_plate(frame, plate_buf, corners)

        return frame

    # 10. Encode 60fps H.264 MP4 & Extract 6 Visual QA Keyframes
    qa_times = [
        round(0.95 * s_f, 2),
        round(1.90 * s_f, 2),
        round(3.60 * s_f, 2),
        round(6.40 * s_f, 2),
        round(9.10 * s_f, 2),
        round(11.65 * s_f, 2),
    ]
    qa_keyframes_path = work_dir / "qa_keyframes.png"
    final_mp4_path = outputs_dir / "final.mp4"
    ffmpeg_bin = locate_ffmpeg()

    if ffmpeg_bin is None:
        # Fallback if sandbox has no local ffmpeg: still build 6-frame QA PNG & return bundle for render_hyperframes_video
        captured = [(qt, synthesize_frame(qt)) for qt in qa_times]
        save_keyframes_qa_sheet(qa_keyframes_path, captured)
        resp = {
            "status": "needs_hyperframes_render",
            "bundle": {
                "path": str(bundle_dir),
                "relative_path": artifact_relative_path(bundle_dir),
                "entry_html": bundle_meta["entry_html"],
            },
            "render_params": {
                "Video": {"Quality": "standard"},
                "Output": {"Format": "mp4", "Fps": cfg["fps"]},
            },
            "qa": {
                "keyframes_sheet": str(qa_keyframes_path),
                "keyframes_relative_path": artifact_relative_path(qa_keyframes_path),
                "layers_sheet": str(qa_layers_path),
                "layers_relative_path": artifact_relative_path(qa_layers_path),
            },
            "visual_review": "not_performed",
        }
        return resp, 0

    total_frames = max(1, int(round(dur * cfg["fps"])))
    qa_frame_indices = {min(total_frames - 1, max(0, int(round(qt * cfg["fps"])))): qt for qt in qa_times}
    captured_frames: list[tuple[float, np.ndarray]] = []

    ff_cmd = [
        ffmpeg_bin, "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-s", f"{vid_w}x{vid_h}",
        "-pix_fmt", "rgb24",
        "-r", str(cfg["fps"]),
        "-i", "-",
        "-an",
        "-vcodec", "libx264",
        "-preset", "veryfast",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(final_mp4_path),
    ]
    proc = subprocess.Popen(ff_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for f_idx in range(total_frames):
            t_sec = f_idx / float(cfg["fps"])
            rgb = synthesize_frame(t_sec)
            proc.stdin.write(rgb.tobytes())
            if f_idx in qa_frame_indices:
                captured_frames.append((qa_frame_indices[f_idx], rgb))
        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait()
    except Exception as exc:
        proc.kill()
        raise RenderError("VIDEO_ENCODE_FAILED", f"FFmpeg video encoding failed: {exc}") from exc

    if ret != 0 or not final_mp4_path.exists() or final_mp4_path.stat().st_size < 1024:
        err_msg = stderr_bytes.decode("utf-8", errors="replace")[-400:]
        raise RenderError("VIDEO_ENCODE_FAILED", f"FFmpeg exited with code {ret}: {err_msg}")

    save_keyframes_qa_sheet(qa_keyframes_path, captured_frames)

    report = {
        "status": "success",
        "artifact": {
            "path": str(final_mp4_path),
            "relative_path": artifact_relative_path(final_mp4_path),
            "format": "mp4",
            "canvas": [vid_w, vid_h],
            "poster_card": [poster_w, poster_h],
            "fps": cfg["fps"],
            "duration": dur,
            "bytes": final_mp4_path.stat().st_size,
        },
        "qa": {
            "keyframes_sheet": str(qa_keyframes_path),
            "keyframes_relative_path": artifact_relative_path(qa_keyframes_path),
            "layers_sheet": str(qa_layers_path),
            "layers_relative_path": artifact_relative_path(qa_layers_path),
        },
        "bundle": {
            "path": str(bundle_dir),
            "relative_path": artifact_relative_path(bundle_dir),
        },
        "composition": {
            "canvas_mode": canvas_mode,
            "stage_theme": cfg["stage_theme"],
            "accent_color": accent_hex,
            "depth_intensity": cfg["depth_intensity"],
            "motion_style": cfg["motion_style"],
            "entry_style": cfg["entry_style"],
            "explode_plates": cfg["explode_plates"],
            "layers_count": n_layers,
            "hero_layer": hero_idx,
            "text_back_after_layer": text_back_after,
            "headline": headline_resolved,
            "framing": frame_meta,
            "fonts": {k: v[1] for k, v in suite.items() if k != "slogan"},
        },
        "checks": {
            "glyph_coverage": "ok",
            "pixel_locked_foreground": True,
            "external_network_urls": 0,
            "border_trimmed": border_trimmed,
            "layers": layer_stats,
        },
        "background": bg_meta,
        "segmentation": {"source": segmentation_source, "foreground_planes": len(fg_cards)},
        "visual_review": "not_performed",
    }
    (out_dir / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Render 3D Spatial Typography Motion Poster in one fixed command.")
    parser.add_argument("--out", required=True, help="Output task directory inside sandbox workspace")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--config-json", help="Inline JSON configuration object")
    group.add_argument("--config", help="Path to JSON file, or '-' for stdin")
    args = parser.parse_args()

    out_dir = Path(args.out).expanduser()
    out_dir = out_dir.resolve() if out_dir.is_absolute() else (Path.cwd() / out_dir).resolve()

    try:
        if args.config_json is not None:
            try:
                raw_data = json.loads(args.config_json)
            except ValueError as exc:
                raise RenderError("INVALID_CONFIG", f"Malformed --config-json: {exc}", "Pass a valid single-quoted JSON object.") from exc
            base_dir = Path.cwd()
        else:
            if args.config == "-":
                raw_text, base_dir = sys.stdin.read(), Path.cwd()
            else:
                cfg_path = Path(args.config).expanduser().resolve()
                raw_text, base_dir = cfg_path.read_text(encoding="utf-8"), cfg_path.parent
            try:
                raw_data = json.loads(raw_text)
            except ValueError as exc:
                raise RenderError("INVALID_CONFIG", f"Malformed JSON config: {exc}") from exc

        cfg = validate_and_normalize_config(raw_data, base_dir)
        result, code = run_pipeline(cfg, out_dir)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        raise SystemExit(code)
    except (RenderError, lb.LayerError) as err:
        fail_payload = {
            "status": "failed",
            "error": {
                "code": err.code,
                "message": err.message,
                "remedy": err.remedy,
                "details": err.details,
            },
        }
        print(json.dumps(fail_payload, ensure_ascii=False, indent=2))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
