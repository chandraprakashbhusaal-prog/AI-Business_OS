from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .layouts import ASPECT_RATIOS


class PosterRenderer:
    def __init__(self, assets_dir: Path | None = None):
        self.assets_dir = assets_dir or Path(__file__).with_name("assets")
        self.assets_dir.mkdir(parents=True, exist_ok=True)
        self.ensure_backgrounds()

    def ensure_backgrounds(self) -> None:
        presets = [
            ("corporate", "#102A43", "#1F4E79"),
            ("ocean", "#0B3C5D", "#328CC1"),
            ("warm", "#5B2C6F", "#E67E22"),
            ("emerald", "#12372A", "#3A9D7A"),
            ("slate", "#1F2937", "#64748B"),
        ]
        for name, start, end in presets:
            path = self.assets_dir / f"{name}.png"
            if path.is_file():
                continue
            image = Image.new("RGB", (1080, 1080), start)
            draw = ImageDraw.Draw(image)
            for y in range(1080):
                ratio = y / 1079
                color = tuple(
                    int(int(start[i:i + 2], 16) * (1 - ratio) + int(end[i:i + 2], 16) * ratio)
                    for i in (1, 3, 5)
                )
                draw.line((0, y, 1080, y), fill=color)
            draw.ellipse((760, -180, 1260, 320), fill=(255, 255, 255, 28))
            draw.ellipse((-250, 820, 250, 1320), fill=(255, 255, 255, 18))
            image.save(path, optimize=True)

    def _font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        candidates = (
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
            if bold else "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        )
        for path in candidates:
            if Path(path).is_file():
                return ImageFont.truetype(path, size=size)
        return ImageFont.load_default()

    def _rgba(self, hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
        value = str(hex_color or "#102A43").strip()
        if not value.startswith("#") or len(value) != 7:
            value = "#102A43"
        return (
            int(value[1:3], 16),
            int(value[3:5], 16),
            int(value[5:7], 16),
            max(0, min(255, alpha)),
        )

    def _fit_font(self, draw: ImageDraw.ImageDraw, text: str, max_width: int,
                  start: int, min_size: int = 26) -> ImageFont.FreeTypeFont:
        size = start
        while size > min_size:
            font = self._font(size, True)
            box = draw.multiline_textbbox((0, 0), text, font=font)
            if box[2] - box[0] <= max_width:
                return font
            size -= 2
        return self._font(min_size, True)

    def _wrap(self, draw: ImageDraw.ImageDraw, text: str, font: Any, max_width: int) -> list[str]:
        words = str(text or "").split()
        lines: list[str] = []
        current = ""
        for word in words:
            trial = f"{current} {word}".strip()
            box = draw.textbbox((0, 0), trial, font=font)
            if box[2] - box[0] <= max_width:
                current = trial
            else:
                if current:
                    lines.append(current)
                current = word
        if current:
            lines.append(current)
        return lines

    def _load_background(self, background_path: Path | None, size: tuple[int, int],
                         fallback: str = "#102A43") -> Image.Image:
        if background_path and background_path.is_file():
            image = Image.open(background_path).convert("RGB")
            image.thumbnail(size, Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", size, fallback)
            x = (size[0] - image.width) // 2
            y = (size[1] - image.height) // 2
            canvas.paste(image, (x, y))
            return canvas
        return Image.new("RGB", size, fallback)

    def render(
        self,
        output_path: Path,
        content: dict[str, Any],
        layout: str = "corporate_split",
        aspect: str = "square",
        background_path: Path | None = None,
        logo_path: Path | None = None,
        export_format: str = "png",
    ) -> Path:
        size = ASPECT_RATIOS.get(aspect, ASPECT_RATIOS["square"])
        colors = content.get("suggested_colors") or ["#102A43", "#2F80ED", "#F5A623"]
        primary = colors[0] if isinstance(colors[0], str) else "#102A43"
        accent = colors[2] if len(colors) > 2 else "#F5A623"
        image = self._load_background(background_path, size, primary)
        draw = ImageDraw.Draw(image, "RGBA")

        overlay = Image.new("RGBA", size, (0, 0, 0, 0))
        overlay_draw = ImageDraw.Draw(overlay)
        if layout == "corporate_split":
            overlay_draw.rectangle((0, 0, int(size[0] * .58), size[1]), fill=(7, 20, 38, 220))
            overlay_draw.polygon([(int(size[0] * .58), 0), (int(size[0] * .68), 0),
                                  (int(size[0] * .48), size[1]), (int(size[0] * .38), size[1])],
                                 fill=self._rgba(accent, 180))
        elif layout == "grand_opening":
            overlay_draw.rectangle((int(size[0] * .08), int(size[1] * .08),
                                    int(size[0] * .92), int(size[1] * .92)),
                                   outline=(255, 255, 255, 230), width=max(3, size[0] // 180))
            overlay_draw.rectangle((0, int(size[1] * .63), size[0], size[1]),
                                   fill=(7, 20, 38, 205))
        else:
            overlay_draw.rectangle((0, int(size[1] * .48), size[0], size[1]),
                                   fill=(7, 20, 38, 215))
        image = Image.alpha_composite(image.convert("RGBA"), overlay)
        draw = ImageDraw.Draw(image, "RGBA")

        margin = max(50, int(size[0] * .08))
        top = max(60, int(size[1] * .08))
        if logo_path and logo_path.is_file():
            logo = Image.open(logo_path).convert("RGBA")
            logo.thumbnail((int(size[0] * .18), int(size[1] * .12)), Image.Resampling.LANCZOS)
            image.alpha_composite(logo, (margin, top))
            top += int(size[1] * .14)

        company = str(content.get("company_name") or "").strip()
        if company:
            company_font = self._font(max(20, int(size[0] * .025)), True)
            draw.text((margin, top), company[:120], font=company_font, fill=(255, 255, 255, 240))
            top += int(size[1] * .06)

        headline = str(content.get("headline") or "Poster").strip()
        headline_font = self._fit_font(draw, headline, int(size[0] - margin * 2),
                                       max(58, int(size[0] * .09)), 34)
        headline_lines = self._wrap(draw, headline, headline_font, int(size[0] - margin * 2))
        headline_line_height = headline_font.size + int(headline_font.size * .12)
        draw.multiline_text((margin, top), "\n".join(headline_lines[:4]),
                            font=headline_font, fill=(255, 255, 255, 255),
                            spacing=max(4, headline_font.size // 8))
        top += headline_line_height * min(len(headline_lines), 4) + int(size[1] * .025)

        subtitle = str(content.get("subtitle") or "").strip()
        if subtitle:
            subtitle_font = self._font(max(22, int(size[0] * .032)), True)
            subtitle_lines = self._wrap(draw, subtitle, subtitle_font, int(size[0] - margin * 2))[:3]
            draw.multiline_text((margin, top), "\n".join(subtitle_lines),
                                font=subtitle_font, fill=(223, 234, 250, 255), spacing=5)
            top += subtitle_font.size * len(subtitle_lines) + int(size[1] * .018)

        description = str(content.get("description") or "").strip()
        if description:
            body_font = self._font(max(18, int(size[0] * .022)), False)
            body_lines = self._wrap(draw, description, body_font, int(size[0] - margin * 2))[:8]
            draw.multiline_text((margin, top), "\n".join(body_lines),
                                font=body_font, fill=(240, 244, 250, 255), spacing=4)
            top += body_font.size * len(body_lines) + int(size[1] * .02)

        highlights = content.get("highlights") or []
        if isinstance(highlights, list) and highlights:
            highlight_font = self._font(max(18, int(size[0] * .021)), True)
            for highlight in highlights[:5]:
                if top > size[1] - int(size[1] * .22):
                    break
                draw.rounded_rectangle((margin, top, margin + int(size[0] * .035),
                                        top + int(size[0] * .035)),
                                       radius=int(size[0] * .008),
                                       fill=(int(accent[1:3], 16) if accent.startswith("#") else 245,
                                             int(accent[3:5], 16) if accent.startswith("#") else 166,
                                             int(accent[5:7], 16) if accent.startswith("#") else 35, 255))
                draw.text((margin + int(size[0] * .055), top), str(highlight)[:120],
                          font=highlight_font, fill=(255, 255, 255, 255))
                top += int(size[1] * .045)

        footer_top = max(top + int(size[1] * .01), int(size[1] * .82))
        footer_height = size[1] - footer_top
        draw.rounded_rectangle((margin, footer_top, size[0] - margin,
                                footer_top + max(90, int(footer_height * .72))),
                               radius=max(12, int(size[0] * .014)),
                               fill=(255, 255, 255, 235))
        footer_font = self._font(max(18, int(size[0] * .022)), True)
        footer_y = footer_top + int(max(90, footer_height * .72) * .18)
        cta = str(content.get("call_to_action") or "").strip()
        if cta:
            draw.text((margin + int(size[0] * .025), footer_y),
                      cta[:180], font=footer_font, fill=(17, 35, 57, 255))
            footer_y += int(size[1] * .045)
        details = "  •  ".join(value for value in [
            str(content.get("location") or "").strip(),
            str(content.get("contact") or "").strip(),
        ] if value)
        if details:
            detail_font = self._font(max(16, int(size[0] * .018)), False)
            draw.text((margin + int(size[0] * .025), footer_y),
                      details[:240], font=detail_font, fill=(68, 82, 104, 255))

        output_path.parent.mkdir(parents=True, exist_ok=True)
        rgb = image.convert("RGB")
        rgb.save(output_path, quality=92 if export_format == "jpg" else None,
                  optimize=True)
        return output_path
