#!/usr/bin/env python3
"""
CJK font discovery shared by the report scripts (matplotlib + fpdf2).

Lookup order: PRIVATE_FINANCE_FONT env var → known macOS / Linux / Windows locations.
Nothing is hardcoded to a single machine; when no CJK font exists a warning is printed
so missing glyphs are never silent.
"""

import glob
import os
import sys

_CANDIDATES = [
    # macOS
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*.asset/AssetData/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/wenquanyi/wqy-microhei/wqy-microhei.ttc",
    # Windows
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
]


def find_cjk_font():
    """Return the path of the first available CJK-capable font file, or None."""
    env = os.environ.get("PRIVATE_FINANCE_FONT")
    if env:
        path = os.path.expanduser(env)
        if os.path.isfile(path):
            return path
        print(f"[警告] PRIVATE_FINANCE_FONT 指向的字体不存在: {path}，改用自动查找。", file=sys.stderr)
    for pattern in _CANDIDATES:
        for path in sorted(glob.glob(pattern)):
            if os.path.isfile(path):
                return path
    return None


def setup_matplotlib_cjk():
    """Register a CJK font with matplotlib and put it first in font.sans-serif. Returns the path or None."""
    from matplotlib import rcParams
    from matplotlib.font_manager import fontManager, FontProperties

    rcParams["axes.unicode_minus"] = False
    path = find_cjk_font()
    if not path:
        print("[警告] 未找到中文字体，图表中的中文可能显示为方框。"
              "可设置 PRIVATE_FINANCE_FONT=/path/to/font.ttf", file=sys.stderr)
        return None
    fontManager.addfont(path)
    name = FontProperties(fname=path).get_name()
    rcParams["font.sans-serif"] = [name] + [f for f in rcParams["font.sans-serif"] if f != name]
    rcParams["font.family"] = "sans-serif"
    return path


def register_pdf_cjk(pdf, family="CN"):
    """
    Register a CJK font on an fpdf2 FPDF instance under `family` (regular style only;
    emphasis is done with size). Returns True on success, False if only Helvetica is available.
    """
    path = find_cjk_font()
    if not path:
        print("[警告] 未找到中文字体，PDF 无法渲染中文。可设置 PRIVATE_FINANCE_FONT=/path/to/font.ttf",
              file=sys.stderr)
        return False
    pdf.add_font(family, "", path)  # .ttc uses its first face (collection_font_number=0)
    return True
