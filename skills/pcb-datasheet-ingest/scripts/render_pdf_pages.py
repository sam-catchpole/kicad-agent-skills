#!/usr/bin/env python3
"""Inspect PDF metadata/gitignore status and render cropped PNG reference images."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_gitignored(path: Path) -> bool:
    if shutil.which("git") is None:
        return False
    res = subprocess.run(
        ["git", "check-ignore", "-q", str(path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return res.returncode == 0


def get_pdf_page_count(path: Path) -> int:
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        with fitz.open(path) as doc:
            return len(doc)
    except ImportError:
        pass

    if shutil.which("pdfinfo"):
        res = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, text=True, check=False
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if line.startswith("Pages:"):
                    return int(line.split(":", 1)[1].strip())

    raise RuntimeError(
        "No PDF backend available. Install PyMuPDF (`pip install pymupdf`) or poppler (`pdfinfo` / `pdftoppm`)."
    )


def render_page(
    pdf_path: Path, page_num: int, out_path: Path, dpi: int, crop: tuple[float, float, float, float] | None
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        try:
            import pymupdf as fitz  # type: ignore
        except ImportError:
            import fitz  # type: ignore

        with fitz.open(pdf_path) as doc:
            if page_num < 1 or page_num > len(doc):
                raise ValueError(f"Page {page_num} out of range (1..{len(doc)})")
            page = doc[page_num - 1]
            clip = None
            if crop is not None:
                x0, y0, x1, y1 = crop
                rect = page.rect
                clip = fitz.Rect(
                    rect.x0 + rect.width * x0,
                    rect.y0 + rect.height * y0,
                    rect.x0 + rect.width * x1,
                    rect.y0 + rect.height * y1,
                )
            pix = page.get_pixmap(dpi=dpi, clip=clip)
            pix.save(out_path)
        return
    except ImportError:
        pass

    if shutil.which("pdftoppm"):
        prefix = out_path.with_suffix("")
        res = subprocess.run(
            [
                "pdftoppm",
                "-png",
                "-r",
                str(dpi),
                "-f",
                str(page_num),
                "-l",
                str(page_num),
                "-singlefile",
                str(pdf_path),
                str(prefix),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            raise RuntimeError(f"pdftoppm failed: {res.stderr.strip()}")
        if crop is not None:
            from PIL import Image  # type: ignore

            with Image.open(out_path) as img:
                w, h = img.size
                x0, y0, x1, y1 = crop
                cropped = img.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
                cropped.save(out_path)
        return

    raise RuntimeError(
        "No PDF renderer available. Install PyMuPDF (`pip install pymupdf`) or poppler (`pdftoppm`) + Pillow."
    )


def parse_crop(raw: str) -> tuple[float, float, float, float]:
    parts = [float(p.strip()) for p in raw.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Crop must be x0,y0,x1,y1 in normalized 0..1 coordinates")
    x0, y0, x1, y1 = parts
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise argparse.ArgumentTypeError("Crop values must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")
    return (x0, y0, x1, y1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect PDFs and render cropped PNGs")
    parser.add_argument("--inspect", help="Inspect PDF size, SHA-256, page count, and gitignore status")
    parser.add_argument("--max-mb", type=float, default=20.0, help="Size threshold in MB for gitignore prompt")
    parser.add_argument("--pdf", help="PDF path to render")
    parser.add_argument("--page", type=int, help="1-indexed page number to render")
    parser.add_argument("--out", help="Output PNG path")
    parser.add_argument("--dpi", type=int, default=200, help="Render DPI (default: 200)")
    parser.add_argument("--crop", type=parse_crop, help="Normalized crop box: x0,y0,x1,y1")
    args = parser.parse_args()

    try:
        if args.inspect:
            pdf_path = Path(args.inspect)
            if not pdf_path.exists():
                print(json.dumps({"error": f"File not found: {pdf_path}"}))
                return 1
            size_mb = round(pdf_path.stat().st_size / (1024 * 1024), 3)
            result = {
                "file": str(pdf_path).replace("\\", "/"),
                "size_mb": size_mb,
                "max_commit_mb": args.max_mb,
                "exceeds_limit": size_mb > args.max_mb,
                "gitignored": check_gitignored(pdf_path),
                "sha256": sha256_file(pdf_path),
                "total_pages": get_pdf_page_count(pdf_path),
            }
            print(json.dumps(result, indent=2))
            return 0

        if args.pdf and args.page and args.out:
            render_page(Path(args.pdf), args.page, Path(args.out), args.dpi, args.crop)
            print(json.dumps({"rendered": args.out, "page": args.page, "dpi": args.dpi}))
            return 0

        parser.error("Provide either --inspect <pdf> or all of --pdf, --page, --out")
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
