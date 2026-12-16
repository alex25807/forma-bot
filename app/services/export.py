"""Export user history (Excel) and menus/recipes (PDF with text fallback)."""

from __future__ import annotations

import html
import io
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

from app.services.llm import is_usable_menu_text

logger = logging.getLogger(__name__)

HEADER_FILL = PatternFill(start_color="1a1a2e", end_color="1a1a2e", fill_type="solid")
HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
ALT_FILL = PatternFill(start_color="f0f4f8", end_color="f0f4f8", fill_type="solid")
THIN_BORDER = Border(
    left=Side(style="thin", color="cccccc"),
    right=Side(style="thin", color="cccccc"),
    top=Side(style="thin", color="cccccc"),
    bottom=Side(style="thin", color="cccccc"),
)

USER_MENU_MISSING = "Меню не найдено. Сначала сгенерируйте меню."
USER_MENU_UNUSABLE = "Сохранённое меню нельзя скачать. Сгенерируйте меню заново."
USER_RECIPE_MISSING = "Рецепт не найден. Запросите новый."
USER_DOWNLOAD_FAIL = "Не удалось скачать файл. Попробуйте ещё раз."

_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)


class MenuExportError(ValueError):
    """Expected export rejection; `str(error)` is a Russian user-facing message."""


@dataclass(frozen=True)
class ExportFile:
    content: bytes
    filename: str
    caption: str
    plain_caption: str


def _style_header(ws, columns: list[str]):
    for col_idx, title in enumerate(columns, 1):
        cell = ws.cell(row=1, column=col_idx, value=title)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center")
        cell.border = THIN_BORDER


def _auto_width(ws):
    for col in ws.columns:
        max_len = 0
        col_letter = col[0].column_letter
        for cell in col:
            if cell.value:
                max_len = max(max_len, len(str(cell.value)))
        ws.column_dimensions[col_letter].width = min(max_len + 4, 50)


def generate_history_xlsx(
    daily_history: list[dict],
    weight_history: list[dict],
    profile: dict | None = None,
    first_name: str = "",
) -> bytes:
    """Return .xlsx file as bytes."""
    wb = Workbook()

    # ── Sheet 1: Daily log ────────────────────────────────────────
    ws_daily = wb.active
    ws_daily.title = "Дневник"
    cols_daily = ["Дата", "Утро", "Итог дня", "Отклонение", "Еда", "Обзор GPT"]
    _style_header(ws_daily, cols_daily)

    for i, rec in enumerate(daily_history, 2):
        ws_daily.cell(row=i, column=1, value=rec.get("log_date", ""))
        ws_daily.cell(row=i, column=2, value=rec.get("morning_state", ""))
        ws_daily.cell(row=i, column=3, value=rec.get("evening_result", ""))
        ws_daily.cell(row=i, column=4, value=rec.get("deviation_reason", ""))
        ws_daily.cell(row=i, column=5, value=rec.get("food_text", ""))
        ws_daily.cell(row=i, column=6, value=rec.get("gpt_review", ""))
        for c in range(1, 7):
            cell = ws_daily.cell(row=i, column=c)
            cell.border = THIN_BORDER
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if i % 2 == 0:
                cell.fill = ALT_FILL

    _auto_width(ws_daily)

    # ── Sheet 2: Weight log ───────────────────────────────────────
    ws_weight = wb.create_sheet("Вес")
    cols_weight = ["Дата", "Вес (кг)"]
    _style_header(ws_weight, cols_weight)

    for i, rec in enumerate(weight_history, 2):
        dt_str = rec.get("logged_at", "")[:10]
        ws_weight.cell(row=i, column=1, value=dt_str)
        ws_weight.cell(row=i, column=2, value=rec.get("weight_kg", ""))
        for c in range(1, 3):
            cell = ws_weight.cell(row=i, column=c)
            cell.border = THIN_BORDER
            cell.alignment = Alignment(horizontal="center")
            if i % 2 == 0:
                cell.fill = ALT_FILL

    _auto_width(ws_weight)

    # ── Sheet 3: Profile summary ──────────────────────────────────
    if profile:
        ws_profile = wb.create_sheet("Профиль")
        _style_header(ws_profile, ["Параметр", "Значение"])
        fields = [
            ("Пол", profile.get("gender", "")),
            ("Рост (см)", profile.get("height_cm", "")),
            ("Вес (кг)", profile.get("weight_kg", "")),
            ("Возраст", profile.get("age", "")),
            ("Активность", profile.get("activity", "")),
            ("Цель", profile.get("target", "")),
            ("Ограничения", profile.get("restrictions", "")),
            ("Ккал", profile.get("calories", "")),
            ("Белки (г)", profile.get("protein_g", "")),
            ("Жиры (г)", profile.get("fat_g", "")),
            ("Углеводы (г)", profile.get("carbs_g", "")),
        ]
        for i, (label, val) in enumerate(fields, 2):
            ws_profile.cell(row=i, column=1, value=label).border = THIN_BORDER
            ws_profile.cell(row=i, column=2, value=str(val) if val else "").border = THIN_BORDER
        _auto_width(ws_profile)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read()


# ── Menu / recipe file export ─────────────────────────────────────

def strip_html(text: str) -> str:
    """Remove HTML tags and decode entities for plain-text / PDF export."""
    text = _BR_RE.sub("\n", text or "")
    text = _TAG_RE.sub("", text)
    return html.unescape(text)


def make_html_doc(title: str, header_info: str, body_html: str) -> str:
    """Wrap content in a styled HTML document (not sent to Telegram — HTML clients error)."""
    safe_title = html.escape(strip_html(title))
    return (
        "<!DOCTYPE html>\n<html><head>\n"
        '<meta charset="utf-8">\n'
        f"<title>{safe_title}</title>\n"
        "<style>\n"
        "  body { font-family: 'Segoe UI', Arial, sans-serif; max-width: 700px;\n"
        "         margin: 30px auto; padding: 0 20px; line-height: 1.6;\n"
        "         color: #333; background: #fafafa; }\n"
        "  h1 { color: #2d6a4f; border-bottom: 2px solid #2d6a4f; padding-bottom: 8px; }\n"
        "  .info { background: #e8f5e9; padding: 12px 16px; border-radius: 8px;\n"
        "          margin-bottom: 20px; font-size: 14px; }\n"
        "  .content { background: #fff; padding: 20px; border-radius: 8px;\n"
        "             box-shadow: 0 1px 3px rgba(0,0,0,0.1); white-space: pre-wrap; }\n"
        "</style>\n</head><body>\n"
        f"<h1>{safe_title}</h1>\n"
        f'<div class="info">{header_info}</div>\n'
        f'<div class="content">{body_html}</div>\n'
        "</body></html>"
    )


def menu_date_stamp(created_at) -> str:
    """Best-effort YYYY-MM-DD from SQLite TEXT, datetime, or garbage."""
    if created_at is None:
        return datetime.now().strftime("%Y-%m-%d")
    if hasattr(created_at, "strftime"):
        try:
            return created_at.strftime("%Y-%m-%d")
        except Exception:
            logger.exception("menu_date_stamp: strftime failed for %r", created_at)
    text = str(created_at).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    logger.warning("menu_date_stamp: unexpected created_at=%r", created_at)
    return datetime.now().strftime("%Y-%m-%d")


def ascii_filename(stem: str, suffix: str, default: str = "forma_file") -> str:
    """Telegram-safe ASCII filename. Drops Cyrillic and punctuation that break clients."""
    cleaned: list[str] = []
    for ch in stem or "":
        if ch.isalnum() and ord(ch) < 128:
            cleaned.append(ch)
        elif ch in "-_.":
            cleaned.append(ch)
        elif ch in " \t":
            cleaned.append("_")
    name = re.sub(r"_+", "_", "".join(cleaned)).strip("._")[:50] or default
    if not suffix.startswith("."):
        suffix = "." + suffix
    return name + suffix


def cyrillic_font_paths() -> tuple[Path | None, Path | None]:
    """Regular + bold TTFs that cover Cyrillic. Linux/Railway first, then matplotlib, then Windows."""
    pairs: list[tuple[Path, Path]] = []

    try:
        import matplotlib

        ttf = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
        pairs.append((ttf / "DejaVuSans.ttf", ttf / "DejaVuSans-Bold.ttf"))
    except Exception:
        logger.exception("cyrillic_font_paths: matplotlib font lookup failed")

    pairs.extend(
        [
            (
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            ),
            (
                Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
                Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
            ),
            (
                Path("/usr/share/fonts/truetype/freefont/FreeSans.ttf"),
                Path("/usr/share/fonts/truetype/freefont/FreeSansBold.ttf"),
            ),
            (
                Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
                Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
            ),
            (Path("C:/Windows/Fonts/arial.ttf"), Path("C:/Windows/Fonts/arialbd.ttf")),
            (Path("C:/Windows/Fonts/tahoma.ttf"), Path("C:/Windows/Fonts/tahomabd.ttf")),
        ]
    )

    for regular, bold in pairs:
        if regular.is_file():
            return regular, bold if bold.is_file() else None
    logger.warning("cyrillic_font_paths: no TTF with Cyrillic found")
    return None, None


def _pdf_safe_text(text: str) -> str:
    """Drop supplementary-plane emoji that DejaVu cannot render (zero-width → FPDFException)."""
    return "".join(ch for ch in text if ord(ch) <= 0xFFFF)


def generate_text_document(title: str, header: str, body: str) -> bytes:
    plain = strip_html(body)
    blob = f"{title}\n{header}\n{'=' * 40}\n\n{plain}\n"
    return blob.encode("utf-8")


def generate_pdf_document(title: str, header: str, body: str) -> bytes:
    """Render a simple Cyrillic PDF. Raises if no font or fpdf2 fails."""
    regular, bold = cyrillic_font_paths()
    if regular is None:
        raise RuntimeError("No Cyrillic TTF font available for PDF export")

    from fpdf import FPDF

    title_s = _pdf_safe_text(strip_html(title))
    header_s = _pdf_safe_text(strip_html(header))
    body_s = _pdf_safe_text(strip_html(body))

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.add_font("FormaSans", "", str(regular))
    if bold is not None:
        pdf.add_font("FormaSans", "B", str(bold))
        pdf.set_font("FormaSans", "B", 16)
    else:
        pdf.set_font("FormaSans", "", 16)
    pdf.multi_cell(0, 8, title_s)
    pdf.ln(2)
    pdf.set_font("FormaSans", "", 11)
    pdf.multi_cell(0, 6, header_s)
    pdf.ln(3)
    pdf.multi_cell(0, 6, body_s)
    return bytes(pdf.output())


def _macro_line(record: dict) -> str:
    calories = record.get("calories")
    protein = record.get("protein_g")
    fat = record.get("fat_g")
    carbs = record.get("carbs_g")
    cal = calories if calories not in (None, "") else "—"
    return f"Ориентир: {cal} ккал (Б {protein or '—'} / Ж {fat or '—'} / У {carbs or '—'})"


def _build_export(title: str, header: str, body: str, stem: str) -> ExportFile:
    caption = f"📥 {title}\n<i>Откройте файл</i>"
    plain_caption = f"📥 {title}"
    try:
        content = generate_pdf_document(title, header, body)
        filename = ascii_filename(stem, ".pdf", default="forma_file")
        return ExportFile(content, filename, caption, plain_caption)
    except Exception:
        logger.exception("PDF export failed, falling back to UTF-8 text (stem=%s)", stem)
        content = generate_text_document(title, header, body)
        filename = ascii_filename(stem, ".txt", default="forma_file")
        return ExportFile(content, filename, caption, plain_caption)


def build_menu_export(record: dict | None) -> ExportFile:
    """Turn a menu_log row into a Telegram document. Raises MenuExportError on empty/stub menus."""
    if not record:
        raise MenuExportError(USER_MENU_MISSING)
    menu_text = record.get("menu_text")
    if not is_usable_menu_text(menu_text):
        if not (menu_text or "").strip():
            raise MenuExportError(USER_MENU_MISSING)
        raise MenuExportError(USER_MENU_UNUSABLE)

    date_str = menu_date_stamp(record.get("created_at"))
    header = f"{_macro_line(record)}\nДата: {date_str}"
    return _build_export(
        title="FORMA — Меню на 3 дня",
        header=header,
        body=str(menu_text),
        stem=f"forma_menu_{date_str}",
    )


def build_recipe_export(recipe_text: str | None, dish_name: str | None = None) -> ExportFile:
    if not is_usable_menu_text(recipe_text):
        raise MenuExportError(USER_RECIPE_MISSING)
    dish = (dish_name or "рецепт").strip() or "рецепт"
    stem = ascii_filename(
        f"forma_recipe_{dish}",
        "",
        default="forma_recipe",
    ).rstrip(".")
    return _build_export(
        title=f"FORMA — Рецепт: {dish}",
        header=f"Блюдо: {dish}",
        body=str(recipe_text),
        stem=stem,
    )
