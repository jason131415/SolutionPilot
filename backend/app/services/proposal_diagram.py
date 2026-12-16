"""Executive layered technical architecture diagram embedded in proposal Markdown / DOCX / PDF."""
import base64
import hashlib
import hmac
import io
import json
import re
from pathlib import Path

MARK = re.compile(r"<!-- SP_ARCH:([A-Za-z0-9+/=]+) -->")

# Layered visual grouping from top (user-facing) to bottom (platform/security).
_LAYER_BANDS: tuple[tuple[str, tuple[str, ...], str, str, str], ...] = (
    ("用户交互与前端层", ("frontend",), "#0F766E", "#CCFBF1", "#F0FDFA"),
    ("AI 智能引擎与应用服务层", ("ai", "backend", "other"), "#1D4ED8", "#DBEAFE", "#EFF6FF"),
    ("知识处理与数据索引层", ("data",), "#6D28D9", "#EDE9FE", "#F5F3FF"),
    ("集成适配与数据接入层", ("integration",), "#B45309", "#FEF3C7", "#FFFBEB"),
    ("权限安全与基础设施层", ("security", "infrastructure", "org_delivery"), "#BE123C", "#FFE4E6", "#FFF1F2"),
)

_TYPE_LABELS: dict[str, str] = {
    "frontend": "前端交互",
    "backend": "应用服务",
    "ai": "AI 引擎",
    "data": "数据与索引",
    "integration": "集成适配",
    "security": "安全合规",
    "infrastructure": "基础设施",
    "external_system": "外部系统",
    "org_delivery": "交付支撑",
    "other": "核心模块",
}

_SCOPE_LABELS: dict[str, str] = {
    "delivery_scope": "本期对接",
    "existing_context": "既有系统",
    "pending_confirmation": "待确认",
}


def snapshot(components, requirements, integrations, project_id=""):
    from app.core.config import get_settings

    ids = {str(getattr(r, "id", r.code)): r.code for r in requirements}
    data = {
        "components": [
            {
                "name": c.name,
                "type": c.type,
                "technology": c.technology or "推荐技术基线（待确认）",
                "status": c.status,
                "requirements": [
                    ids[i] for i in (c.related_requirement_ids or []) if i in ids
                ],
            }
            for c in components
        ],
        "integrations": integrations,
    }
    data["requirement_codes"] = ids
    data["project_id"] = project_id
    data["signature"] = hmac.new(
        get_settings().secret_key.encode(),
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode(),
        hashlib.sha256,
    ).hexdigest()
    return (
        "<!-- SP_ARCH:"
        + base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
        + " -->"
    )


def _wrap_pixel(draw, text: str, font, max_width: int, max_lines: int = 3) -> list[str]:
    """Pixel-accurate CJK + ASCII word wrapper that never splits tokens like RQ-008."""
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if not raw:
        return []
    # Tokenize into ASCII words/codes (e.g. RQ-008, FastAPI) and single CJK chars.
    tokens = re.findall(r"[A-Za-z0-9_./+-]+|\S", raw)
    lines: list[str] = []
    current = ""
    for tok in tokens:
        sep = " " if (current and current[-1].isascii() and tok[0].isascii() and not tok.startswith((",", ".", "、", "，"))) else ""
        candidate = current + sep + tok
        if draw.textlength(candidate, font=font) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = tok
            if len(lines) >= max_lines:
                break
    if current and len(lines) < max_lines:
        lines.append(current)
    elif current and len(lines) == max_lines:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines


def images(content, project_id=""):
    from app.core.config import get_settings
    from PIL import Image, ImageDraw, ImageFont

    match = MARK.search(content or "")
    if not match:
        return []
    data = json.loads(base64.b64decode(match[1]))
    signature = data.pop("signature", "")
    expected = hmac.new(
        get_settings().secret_key.encode(),
        json.dumps(data, ensure_ascii=False, sort_keys=True).encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected) or data.get("project_id") != project_id:
        raise ValueError("架构图快照签名或项目归属无效，请从当前结构化方案重新生成")
    if not isinstance(data, dict) or len(data.get("components", [])) > 200:
        raise ValueError("架构图快照无效或组件过多")
    comps = data.get("components") or []
    if not comps:
        return []

    fonts = [
        Path("/fonts/msyh.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("C:/Windows/Fonts/msyh.ttc"),
    ]
    font_path = next((str(p) for p in fonts if p.is_file()), None)
    if not font_path:
        raise ValueError("架构图需要中文字体 NotoSansCJK 或 Microsoft YaHei")

    f_title = ImageFont.truetype(font_path, 38)
    f_sub = ImageFont.truetype(font_path, 22)
    f_layer = ImageFont.truetype(font_path, 24)
    f_card_title = ImageFont.truetype(font_path, 24)
    f_card_body = ImageFont.truetype(font_path, 19)
    f_badge = ImageFont.truetype(font_path, 17)

    # Group components into executive architectural layers.
    used_indices: set[int] = set()
    active_bands: list[tuple[str, str, str, str, list[dict]]] = []
    for label, types, accent, badge_bg, band_bg in _LAYER_BANDS:
        band_comps = []
        for idx, c in enumerate(comps):
            if idx not in used_indices and str(c.get("type") or "other").lower() in types:
                band_comps.append(c)
                used_indices.add(idx)
        if band_comps:
            active_bands.append((label, accent, badge_bg, band_bg, band_comps))

    leftover = [c for idx, c in enumerate(comps) if idx not in used_indices]
    if leftover:
        active_bands.append(("扩展与支撑模块", "#475569", "#E2E8F0", "#F8FAFC", leftover))

    # Filter integrations: never render excluded systems as active architecture boxes.
    visible_integrations = [
        item
        for item in (data.get("integrations") or [])
        if isinstance(item, dict)
        and str(item.get("name") or "").strip()
        and item.get("scope") != "excluded"
    ]

    canvas_w = 1800
    margin_x = 48
    inner_w = canvas_w - margin_x * 2
    layer_label_w = 250
    cards_area_x = margin_x + layer_label_w + 24
    cards_area_w = inner_w - layer_label_w - 40
    card_gap = 20

    # Measure dynamic height on a scratch draw surface.
    scratch = Image.new("RGB", (canvas_w, 100), "white")
    sdraw = ImageDraw.Draw(scratch)

    band_layouts: list[dict] = []
    for label, accent, badge_bg, band_bg, band_comps in active_bands:
        cols = min(3, max(1, len(band_comps)))
        card_w = (cards_area_w - card_gap * (cols - 1)) // cols
        card_text_w = card_w - 36
        rows_meta: list[list[dict]] = []
        for start in range(0, len(band_comps), cols):
            row_items = band_comps[start : start + cols]
            row_cards = []
            max_h = 132
            for comp in row_items:
                ctype = _TYPE_LABELS.get(str(comp.get("type") or "").lower(), "核心模块")
                title_lines = _wrap_pixel(sdraw, comp.get("name", ""), f_card_title, card_text_w - 90, max_lines=2)
                tech_lines = _wrap_pixel(sdraw, comp.get("technology", ""), f_card_body, card_text_w, max_lines=2)
                reqs = comp.get("requirements") or []
                req_text = "关联需求：" + "、".join(reqs) if reqs else ""
                req_lines = _wrap_pixel(sdraw, req_text, f_badge, card_text_w, max_lines=2) if req_text else []
                h = 26 + len(title_lines) * 32 + 10 + len(tech_lines) * 26 + (12 + len(req_lines) * 24 if req_lines else 0) + 18
                max_h = max(max_h, h)
                row_cards.append(
                    {
                        "ctype": ctype,
                        "title_lines": title_lines,
                        "tech_lines": tech_lines,
                        "req_lines": req_lines,
                    }
                )
            rows_meta.append([{"height": max_h, "cards": row_cards, "card_w": card_w}])
        band_h = 24 + sum(r[0]["height"] + 16 for r in rows_meta) + 10
        band_layouts.append(
            {
                "label": label,
                "accent": accent,
                "badge_bg": badge_bg,
                "band_bg": band_bg,
                "rows": rows_meta,
                "height": max(140, band_h),
            }
        )

    integ_h = 0
    if visible_integrations:
        integ_h = 128

    header_h = 126
    band_gap = 26
    footer_h = 56
    total_h = (
        header_h
        + sum(b["height"] for b in band_layouts)
        + band_gap * max(0, len(band_layouts) - 1)
        + (band_gap + integ_h if integ_h else 0)
        + footer_h
    )

    im = Image.new("RGB", (canvas_w, total_h), "#FFFFFF")
    draw = ImageDraw.Draw(im)

    # Top executive header
    draw.rectangle((0, 0, canvas_w, 10), fill="#1F4E79")
    draw.text((margin_x, 28), "总体分层技术架构图", fill="#0F172A", font=f_title)
    draw.text(
        (margin_x, 80),
        "按「用户交互 → AI与应用服务 → 知识与数据 → 集成适配 → 权限安全」分层展示核心组件与需求承接关系",
        fill="#475569",
        font=f_sub,
    )

    y = header_h
    for b_idx, b in enumerate(band_layouts):
        bh = b["height"]
        # Layer container
        draw.rounded_rectangle(
            (margin_x, y, canvas_w - margin_x, y + bh),
            radius=16,
            fill=b["band_bg"],
            outline=b["accent"],
            width=2,
        )
        # Left colored stripe + layer title
        draw.rounded_rectangle(
            (margin_x, y, margin_x + 12, y + bh),
            radius=6,
            fill=b["accent"],
        )
        label_lines = _wrap_pixel(draw, b["label"], f_layer, layer_label_w - 30, max_lines=3)
        ly = y + max(24, (bh - len(label_lines) * 32) // 2)
        for line in label_lines:
            draw.text((margin_x + 28, ly), line, fill=b["accent"], font=f_layer)
            ly += 32

        # Draw component cards inside band
        cy = y + 20
        for row_wrap in b["rows"]:
            row_info = row_wrap[0]
            rh = row_info["height"]
            cw = row_info["card_w"]
            for c_idx, card in enumerate(row_info["cards"]):
                cx = cards_area_x + c_idx * (cw + card_gap)
                draw.rounded_rectangle(
                    (cx, cy, cx + cw, cy + rh),
                    radius=12,
                    fill="#FFFFFF",
                    outline="#CBD5E1",
                    width=2,
                )
                # Type pill on top-right
                badge_w = int(draw.textlength(card["ctype"], font=f_badge)) + 18
                draw.rounded_rectangle(
                    (cx + cw - badge_w - 14, cy + 14, cx + cw - 14, cy + 40),
                    radius=8,
                    fill=b["badge_bg"],
                )
                draw.text(
                    (cx + cw - badge_w - 5, cy + 16),
                    card["ctype"],
                    fill=b["accent"],
                    font=f_badge,
                )
                ty = cy + 16
                for tl in card["title_lines"]:
                    draw.text((cx + 18, ty), tl, fill="#0F172A", font=f_card_title)
                    ty += 32
                ty += 6
                for bl in card["tech_lines"]:
                    draw.text((cx + 18, ty), bl, fill="#475569", font=f_card_body)
                    ty += 26
                if card["req_lines"]:
                    ty += 8
                    for rl in card["req_lines"]:
                        draw.text((cx + 18, ty), rl, fill=b["accent"], font=f_badge)
                        ty += 24
            cy += rh + 16

        # Downward connector chevron between layers
        if b_idx < len(band_layouts) - 1 or integ_h:
            mid_x = cards_area_x + cards_area_w // 2
            arrow_top = y + bh + 4
            arrow_bot = y + bh + band_gap - 4
            draw.line((mid_x, arrow_top, mid_x, arrow_bot), fill="#94A3B8", width=3)
            draw.polygon(
                [(mid_x, arrow_bot + 2), (mid_x - 8, arrow_bot - 8), (mid_x + 8, arrow_bot - 8)],
                fill="#94A3B8",
            )
        y += bh + band_gap

    # Bottom external integration strip (only active/existing/pending — never excluded)
    if visible_integrations:
        draw.rounded_rectangle(
            (margin_x, y, canvas_w - margin_x, y + integ_h),
            radius=14,
            fill="#F8FAFC",
            outline="#94A3B8",
            width=2,
        )
        draw.text((margin_x + 28, y + 48), "外部系统对接边界", fill="#334155", font=f_layer)
        shown = visible_integrations[:4]
        iw = (cards_area_w - card_gap * (len(shown) - 1)) // len(shown)
        for idx, item in enumerate(shown):
            ix = cards_area_x + idx * (iw + card_gap)
            draw.rounded_rectangle(
                (ix, y + 18, ix + iw, y + integ_h - 18),
                radius=10,
                fill="#FFFFFF",
                outline="#CBD5E1",
                width=2,
            )
            scope_cn = _SCOPE_LABELS.get(str(item.get("scope") or ""), "待确认")
            name_lines = _wrap_pixel(draw, str(item.get("name") or ""), f_card_body, iw - 28, max_lines=2)
            ny = y + 26
            for nl in name_lines:
                draw.text((ix + 14, ny), nl, fill="#0F172A", font=f_card_body)
                ny += 25
            draw.text((ix + 14, y + integ_h - 46), f"范围：{scope_cn}", fill="#64748B", font=f_badge)
        y += integ_h + 14

    draw.text(
        (margin_x, total_h - 38),
        "注：本架构图依据已确认需求与方案蓝图自动生成，具体部署拓扑与外部接口协议以双方确认为准。",
        fill="#64748B",
        font=f_badge,
    )

    buffer = io.BytesIO()
    im.save(buffer, format="PNG")
    return [buffer.getvalue()]
