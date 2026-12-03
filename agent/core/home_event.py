"""Read-only Home event banner hint: is a Collabo Fes event running? Never taps; the banner is not paged.

The Home event banner (bottom right) rotates every ~3 s between the running events (native frames
``dev_assets/private/wing_samples/2026-11-18``: ``...104802420915Z-look.png`` shows 「COLLABO FES」 with its PASS gauge,
``...104815742992Z-tap-before.png`` shows MASTERS FES). One frame shows one page, so only a positive read counts:
「COLLABO」 (or the banner's own 「PASS +」 gauge) in the banner box means an event is running; no text means nothing.
Same box and rule as ``collabo_task.CollaboReader.banner`` (live-proven). Display only: the UI offers 「添加任务」.
"""
from __future__ import annotations

BANNER_ROI = (990, 425, 285, 140)     # same box as collabo_task.BANNER (1280x720 canvas)
MIN_OCR = 0.4                          # 「COLLABOFE」 reads at a low score on the native frames


def collabo_banner(rows):
    """True when OCR ``rows`` [(text, score, box)] of the banner box show the COLLABO FES banner."""
    text = "".join(str(t) for t, score, _ in rows if score >= MIN_OCR).replace(" ", "").upper()
    return "COLLABO" in text or "PASS+" in text or "PASS＋" in text


def read(image, ocr):
    """{"collabo": True} on a positive read, else None. Never raises."""
    try:
        rows = ocr(image, BANNER_ROI)
        return {"collabo": True} if collabo_banner(rows) else None
    except Exception:
        return None
