"""五轴 1–5 分雷达图，只绘制有依据的分值。"""
from __future__ import annotations

from math import cos, pi, sin
from xml.sax.saxutils import escape

LABELS = {
    "audience": "受众契合度",
    "engagement": "点赞 / 收藏",
    "comments": "评论",
    "reach": "播放 / 触达",
    "execution": "执行可行性",
}


def render_radar(axes: dict[str, int | None], title: str) -> str:
    if set(axes) != set(LABELS) or any(
        n is not None and (type(n) is not int or not 1 <= n <= 5)
        for n in axes.values()
    ):
        raise ValueError("雷达图须提供五个轴，每轴为 1–5 整数或缺失")
    # XML 1.0 禁止部分控制码；escape 负责其余结构字符。
    title = escape("".join(c for c in title if (
        c in "\t\n\r" or "\x20" <= c <= "\ud7ff" or "\ue000" <= c <= "\ufffd"
        or "\U00010000" <= c <= "\U0010ffff"
    ))[:70])
    values = list(axes[key] for key in LABELS)

    def point(i: int, radius: float) -> tuple[float, float]:
        theta = -pi / 2 + i * 2 * pi / 5
        return 320 + radius * cos(theta), 263 + radius * sin(theta)

    def pair(i: int, radius: float) -> str:
        x, y = point(i, radius)
        return f"{x:.1f},{y:.1f}"

    desc = "；".join(
        f"{label}：{value if value is not None else '缺失'}"
        for label, value in zip(LABELS.values(), values)
    )
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="520" '
        'viewBox="0 0 640 520" role="img" aria-labelledby="radar-title radar-desc">',
        f'<title id="radar-title">{title} | 五维选题雷达</title>',
        f'<desc id="radar-desc">每轴 1–5 分，非占比。{desc}。</desc>',
        '<rect x="1" y="1" width="638" height="518" rx="20" fill="#f8fafc" stroke="#cbd5e1"/>',
        '<g font-family="system-ui, sans-serif" text-anchor="middle" fill="#17253b">',
        '<text x="320" y="38" font-size="21" font-weight="bold">五维选题雷达 · 1–5 分</text>',
        '</g><g fill="none" stroke="#bfccda" stroke-width="1">',
    ]
    for level in range(1, 6):
        points = " ".join(pair(i, 28 * level) for i in range(5))
        parts.append(f'<polygon class="grid" points="{points}"/>')
    for i in range(5):
        x, y = point(i, 140)
        parts.append(f'<line x1="320" y1="263" x2="{x:.1f}" y2="{y:.1f}"/>')
    parts.append("</g>")
    if all(value is not None for value in values):
        points = " ".join(pair(i, 28 * value) for i, value in enumerate(values) if value is not None)
        parts.append(
            f'<polygon class="scores" points="{points}" fill="#d6eee8" fill-opacity="0.75" '
            'stroke="#087f6b" stroke-width="2.5"/>'
        )
    for i, value in enumerate(values):
        if value is not None:
            x, y = point(i, 28 * value)
            parts.append(f'<circle class="score-point" cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="#087f6b"/>')
    parts.append('<g font-family="system-ui, sans-serif" text-anchor="middle" fill="#17253b">')
    for level in range(1, 6):
        # 标尺置于上方放射线左侧，避免覆盖轴上的评分点。
        parts.append(f'<text x="307" y="{267 - 28 * level}" font-size="10" fill="#475569">{level}</text>')
    for i, (label, value) in enumerate(zip(LABELS.values(), values)):
        x, y = point(i, 188)
        parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="15">{label}</text>')
        color = "#08705e" if value is not None else "#7c3611"
        score = f"{value} / 5" if value is not None else "缺失 · 未评分"
        parts.append(f'<text x="{x:.1f}" y="{y + 20:.1f}" font-size="13" fill="{color}">{score}</text>')
    parts.append('<text x="320" y="479" font-size="13" fill="#475569">轴长是分数，不代表占比；缺失不计零。</text>')
    if None in values:
        parts.append('<text x="320" y="499" font-size="13" fill="#475569">仅标记有证据的分数，不闭合评分多边形。</text>')
    parts.append("</g></svg>")
    return "\n".join(parts) + "\n"
