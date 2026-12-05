"""Reporting module for VP-ready incident post-mortems."""
from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union
from xml.sax.saxutils import escape as xml_escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import letter  # noqa: E402
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet  # noqa: E402
from reportlab.lib.units import inch  # noqa: E402
from reportlab.lib.utils import ImageReader  # noqa: E402
from reportlab.platypus import (  # noqa: E402
    HRFlowable,
    Image as RLImage,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from ..config import config
from ..detection.detector import AnomalyEvent
from ..investigation.drill_down import DimensionVarianceSlice, TemporalLocalizationResult

_DEFAULT_TEMPLATE_NAME = "post_mortem.html"
_DEFAULT_BUSINESS_IMPACT_NOTE = "Not quantified (telemetry-only)"
_SAFE_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$")
_SAFE_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,199}$")
_MAX_CHART_LABEL_LEN = 36


@dataclass
class PostMortemArtifacts:
    """File paths and rendered context produced by PostMortemGenerator."""

    slug: str
    output_dir: Path
    markdown_path: Path
    html_path: Path
    pdf_path: Path
    timeseries_chart_path: Path
    pareto_chart_path: Path
    context: Dict[str, Any]


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _to_float_or_none(value: Any) -> Optional[float]:
    if not _is_finite_number(value):
        return None
    return float(value)


def _format_number(value: Any, is_integer: bool = False) -> str:
    num = _to_float_or_none(value)
    if num is None:
        return "N/A"
    if is_integer:
        return f"{int(round(num)):,}"
    abs_val = abs(num)
    if 0.0 < abs_val < 1.0:
        return f"{num:.4f}"
    return f"{num:,.2f}"


def _format_signed_number(value: Any) -> str:
    num = _to_float_or_none(value)
    if num is None:
        return "N/A"
    abs_val = abs(num)
    if 0.0 < abs_val < 1.0:
        return f"{num:+.4f}"
    return f"{num:+,.2f}"


def _format_delta_pct(actual: Optional[float], expected: Optional[float]) -> Tuple[Optional[float], str]:
    if actual is None or expected is None or expected == 0.0:
        return None, "N/A"
    pct = ((actual - expected) / abs(expected)) * 100.0
    return pct, f"{pct:+.2f}%"


def _truncate_label(label: str, max_len: int = _MAX_CHART_LABEL_LEN) -> str:
    if len(label) <= max_len:
        return label
    return label[: max_len - 3] + "..."


def _escape_markdown_cell(value: Any) -> str:
    """Escapes pipes and line breaks so untrusted values cannot break Markdown tables."""
    text = str(value).replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
    return text.replace("|", "\\|")


def _short_timestamp_label(raw: Any) -> str:
    text = str(raw)
    if len(text) >= 16 and text[4:5] == "-" and text[7:8] == "-":
        return text[5:16]
    return text[:16]


def _encode_png_data_uri(png_path: Optional[Union[str, Path]]) -> str:
    if png_path is None:
        return ""
    path = Path(png_path)
    if not path.is_file():
        return ""
    raw_bytes = path.read_bytes()
    if not raw_bytes:
        return ""
    encoded = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


class PostMortemGenerator:
    """Renders grounded executive post-mortem reports in Markdown, HTML, and PDF."""

    def __init__(
        self,
        template_dir: str = "templates",
        default_output_dir: Optional[Union[str, Path]] = None,
        top_pareto_slices: int = 8,
    ) -> None:
        if top_pareto_slices < 1:
            raise ValueError("top_pareto_slices must be >= 1.")
        self.template_dir: str = str(template_dir)
        self._template_path: Path = self._resolve_template_dir(template_dir)
        self.default_output_dir: Path = (
            Path(default_output_dir) if default_output_dir is not None else Path("reports")
        )
        self.top_pareto_slices: int = int(top_pareto_slices)

    @staticmethod
    def _resolve_template_dir(template_dir: str) -> Path:
        if not isinstance(template_dir, str) or not template_dir.strip() or "\x00" in template_dir:
            raise ValueError(f"Invalid template_dir: {template_dir!r}")
        candidate = Path(template_dir)
        if candidate.is_absolute() or candidate.is_dir():
            return candidate.resolve()
        module_relative = (Path(__file__).resolve().parent / candidate).resolve()
        if module_relative.is_dir():
            return module_relative
        return candidate.resolve()

    @staticmethod
    def sanitize_slug(slug: str) -> str:
        """Validates a report slug against path traversal, null bytes, and unsafe characters."""
        if not isinstance(slug, str):
            raise ValueError("slug must be a non-empty string.")
        if "\x00" in slug:
            raise ValueError("slug must not contain null bytes.")
        cleaned = slug.strip()
        if not cleaned:
            raise ValueError("slug must not be empty.")
        if ".." in cleaned or "/" in cleaned or "\\" in cleaned or ":" in cleaned:
            raise ValueError(f"Unsafe path traversal or separator sequence in slug: {slug!r}")
        if not _SAFE_SLUG_RE.match(cleaned):
            raise ValueError(
                f"Invalid slug {slug!r}; must start with alphanumeric and contain only [a-zA-Z0-9._-]."
            )
        return cleaned

    @staticmethod
    def validate_filename(filename: str) -> str:
        """Validates a single filename (no directory components or traversal)."""
        if not isinstance(filename, str):
            raise ValueError("filename must be a non-empty string.")
        if "\x00" in filename:
            raise ValueError("filename must not contain null bytes.")
        cleaned = filename.strip()
        if not cleaned:
            raise ValueError("filename must not be empty.")
        if ".." in cleaned or "/" in cleaned or "\\" in cleaned or ":" in cleaned:
            raise ValueError(f"Unsafe path traversal or separator sequence in filename: {filename!r}")
        if not _SAFE_FILENAME_RE.match(cleaned):
            raise ValueError(
                f"Invalid filename {filename!r}; must start with alphanumeric and contain only [a-zA-Z0-9._-]."
            )
        return cleaned

    @classmethod
    def resolve_output_path(cls, output_dir: Union[str, Path], filename: str) -> Path:
        """Resolves filename strictly within output_dir, rejecting any traversal attempts."""
        if isinstance(output_dir, str) and "\x00" in output_dir:
            raise ValueError("output_dir must not contain null bytes.")
        raw_dir_str = str(output_dir)
        if not raw_dir_str.strip() or "\x00" in raw_dir_str:
            raise ValueError("output_dir must be a valid non-empty path.")
        safe_name = cls.validate_filename(filename)
        base_dir = Path(output_dir).resolve()
        candidate = (base_dir / safe_name).resolve()
        if not candidate.is_relative_to(base_dir) or candidate == base_dir:
            raise ValueError(f"Resolved output path escapes output_dir: {candidate}")
        return candidate

    @staticmethod
    def _validate_direct_output_path(output_path: Union[str, Path]) -> Path:
        raw = str(output_path)
        if not raw.strip() or "\x00" in raw:
            raise ValueError(f"Invalid output path: {output_path!r}")
        path_obj = Path(output_path)
        if ".." in path_obj.parts:
            raise ValueError(f"Path traversal ('..') is not allowed in output_path: {output_path!r}")
        cls_name = path_obj.name
        if not cls_name or ":" in cls_name:
            raise ValueError(f"Invalid output filename in path: {output_path!r}")
        return path_obj.resolve()

    @classmethod
    def make_safe_slug(cls, metric_id: str, timestamp: Optional[str] = None) -> str:
        """Builds a deterministic filesystem-safe slug from untrusted metric_id and timestamp."""
        raw = f"{metric_id}_{timestamp}" if timestamp else str(metric_id)
        normalized = re.sub(r"[^a-zA-Z0-9_-]+", "_", raw).strip("_.-")
        if not normalized:
            normalized = "kpi_incident"
        if not normalized[0].isalnum():
            normalized = f"kpi_{normalized}"
        normalized = normalized[:120]
        return cls.sanitize_slug(normalized)

    def _create_jinja_env(self) -> Environment:
        return Environment(
            loader=FileSystemLoader(str(self._template_path)),
            autoescape=select_autoescape(
                enabled_extensions=("html", "xml"),
                default_for_string=True,
                default=True,
            ),
            undefined=StrictUndefined,
        )

    @staticmethod
    def _normalize_slice(item: Union[DimensionVarianceSlice, Dict[str, Any]]) -> Dict[str, Any]:
        if isinstance(item, DimensionVarianceSlice):
            return {
                "dimension_name": str(item.dimension_name),
                "dimension_value": str(item.dimension_value),
                "expected_kpi": _to_float_or_none(item.expected_kpi),
                "actual_kpi": _to_float_or_none(item.actual_kpi),
                "delta": _to_float_or_none(item.delta),
                "volume": int(item.volume),
                "variance_contribution_score": float(item.variance_contribution_score)
                if _is_finite_number(item.variance_contribution_score)
                else 0.0,
            }
        if isinstance(item, dict):
            expected_val = _to_float_or_none(item.get("expected_kpi", item.get("expected_value")))
            actual_val = _to_float_or_none(item.get("actual_kpi", item.get("actual_value")))
            delta_val = _to_float_or_none(item.get("delta"))
            if delta_val is None and expected_val is not None and actual_val is not None:
                delta_val = actual_val - expected_val
            vol_raw = item.get("volume", 0)
            volume = int(vol_raw) if _is_finite_number(vol_raw) else 0
            score_raw = item.get("variance_contribution_score", item.get("variance_share", 0.0))
            score = float(score_raw) if _is_finite_number(score_raw) else 0.0
            return {
                "dimension_name": str(item.get("dimension_name", "unknown")),
                "dimension_value": str(item.get("dimension_value", "unknown")),
                "expected_kpi": expected_val,
                "actual_kpi": actual_val,
                "delta": delta_val,
                "volume": volume,
                "variance_contribution_score": score,
            }
        raise TypeError(f"Unsupported slice object type: {type(item).__name__}")

    @classmethod
    def _sort_slices(
        cls, slices: Optional[Sequence[Union[DimensionVarianceSlice, Dict[str, Any]]]]
    ) -> List[Dict[str, Any]]:
        if not slices:
            return []
        normalized = [cls._normalize_slice(s) for s in slices]
        normalized.sort(
            key=lambda s: (
                -s["variance_contribution_score"],
                -(abs(s["delta"]) * s["volume"]) if s["delta"] is not None else 0.0,
                -s["volume"],
                s["dimension_name"],
                s["dimension_value"],
            )
        )
        return normalized

    @staticmethod
    def _extract_chart_series(
        detection_df: pd.DataFrame,
        z_threshold: float,
        timestamps: Optional[Sequence[Any]] = None,
    ) -> Dict[str, Any]:
        if detection_df is None or detection_df.empty:
            return {"empty": True}

        n = len(detection_df)
        if timestamps is not None:
            if len(timestamps) != n:
                raise ValueError(
                    f"timestamps length ({len(timestamps)}) must match detection_df length ({n})."
                )
            raw_ts = list(timestamps)
        elif "timestamp" in detection_df.columns:
            raw_ts = list(detection_df["timestamp"])
        else:
            raw_ts = list(detection_df.index)

        labels = [_short_timestamp_label(ts) for ts in raw_ts]
        actual = pd.to_numeric(detection_df["actual"], errors="coerce").to_numpy(dtype=np.float64)
        expected = (
            pd.to_numeric(detection_df["expected"], errors="coerce").to_numpy(dtype=np.float64)
            if "expected" in detection_df.columns
            else actual.copy()
        )
        if "rolling_std" in detection_df.columns:
            rolling_std = pd.to_numeric(detection_df["rolling_std"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            rolling_std = np.ones(n, dtype=np.float64)

        if "upper_bound" in detection_df.columns:
            upper = pd.to_numeric(detection_df["upper_bound"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            upper = expected + z_threshold * rolling_std

        if "lower_bound" in detection_df.columns:
            lower = pd.to_numeric(detection_df["lower_bound"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            lower = expected - z_threshold * rolling_std

        if "z_score" in detection_df.columns:
            z_score = pd.to_numeric(detection_df["z_score"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            safe_std = np.where(np.isfinite(rolling_std) & (rolling_std > 0), rolling_std, 1.0)
            z_score = (actual - expected) / safe_std

        if "is_anomaly" in detection_df.columns:
            is_anomaly = detection_df["is_anomaly"].fillna(False).to_numpy(dtype=bool)
        else:
            is_anomaly = np.isfinite(z_score) & (np.abs(z_score) > z_threshold)

        return {
            "empty": False,
            "raw_ts": raw_ts,
            "labels": labels,
            "actual": actual,
            "expected": expected,
            "upper": upper,
            "lower": lower,
            "z_score": z_score,
            "is_anomaly": is_anomaly,
        }

    def plot_timeseries(
        self,
        detection_df: pd.DataFrame,
        output_dir: Union[str, Path],
        slug: str,
        z_threshold: float = config.detection.z_threshold,
        metric_name: str = "KPI",
        timestamps: Optional[Sequence[Any]] = None,
    ) -> Path:
        """Generates the 2-panel time-series baseline, +/-Z corridor, and Z-score PNG."""
        safe_slug = self.sanitize_slug(slug)
        out_path = self.resolve_output_path(output_dir, f"{safe_slug}_timeseries.png")
        return self.generate_timeseries_chart(
            detection_df=detection_df,
            output_path=out_path,
            z_threshold=z_threshold,
            metric_name=metric_name,
            timestamps=timestamps,
        )

    def generate_timeseries_chart(
        self,
        detection_df: pd.DataFrame,
        output_path: Union[str, Path],
        z_threshold: float = config.detection.z_threshold,
        metric_name: str = "KPI",
        timestamps: Optional[Sequence[Any]] = None,
    ) -> Path:
        """Renders time-series actual vs expected + corridor + Z-score subplot to output_path."""
        if not _is_finite_number(z_threshold) or float(z_threshold) <= 0:
            raise ValueError(f"z_threshold must be > 0, got {z_threshold!r}")
        z_thresh = float(z_threshold)
        target_path = self._validate_direct_output_path(output_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        extracted = self._extract_chart_series(detection_df, z_thresh, timestamps=timestamps)

        fig = None
        try:
            with matplotlib.rc_context({"text.parse_math": False}):
                fig, (ax_top, ax_bot) = plt.subplots(
                    2,
                    1,
                    sharex=True,
                    figsize=(10, 5.2),
                    dpi=150,
                    gridspec_kw={"height_ratios": [3, 1], "hspace": 0.14},
                )

                if extracted["empty"]:
                    ax_top.text(
                        0.5,
                        0.5,
                        "No time-series telemetry available",
                        ha="center",
                        va="center",
                        fontsize=11,
                        color="#475569",
                        transform=ax_top.transAxes,
                    )
                    ax_top.set_title(
                        f"{_truncate_label(metric_name, 56)} — Time-Series Baseline & Corridor",
                        fontsize=11,
                        fontweight="bold",
                        color="#0f172a",
                    )
                    ax_top.set_ylabel("KPI Value", fontsize=9.5)
                    ax_bot.axhline(z_thresh, color="#dc2626", linestyle="--", linewidth=1.0)
                    ax_bot.axhline(-z_thresh, color="#dc2626", linestyle="--", linewidth=1.0)
                    ax_bot.set_ylabel("Z-Score", fontsize=9.5)
                    ax_bot.set_xlabel("Observation", fontsize=9.5)
                else:
                    n = len(extracted["labels"])
                    x = np.arange(n, dtype=np.float64)
                    actual = extracted["actual"]
                    expected = extracted["expected"]
                    upper = extracted["upper"]
                    lower = extracted["lower"]
                    z_score = extracted["z_score"]
                    is_anomaly = extracted["is_anomaly"]
                    labels = extracted["labels"]

                    valid_corridor = np.isfinite(upper) & np.isfinite(lower)
                    if np.any(valid_corridor):
                        ax_top.fill_between(
                            x,
                            lower,
                            upper,
                            where=valid_corridor,
                            color="#93c5fd",
                            alpha=0.28,
                            label=f"±{z_thresh:.1f}σ Corridor",
                        )

                    ax_top.plot(
                        x,
                        expected,
                        color="#0284c7",
                        linestyle="--",
                        linewidth=1.5,
                        label="Expected Baseline",
                    )
                    ax_top.plot(
                        x,
                        actual,
                        color="#1e3a8a",
                        linewidth=1.8,
                        label="Actual",
                    )

                    anom_indices = np.where(is_anomaly & np.isfinite(actual))[0]
                    if len(anom_indices) > 0:
                        ax_top.scatter(
                            x[anom_indices],
                            actual[anom_indices],
                            color="#dc2626",
                            s=44,
                            zorder=5,
                            label="Flagged Anomaly",
                        )

                    # Annotate peak |Z| observation
                    abs_z = np.where(np.isfinite(z_score), np.abs(z_score), -1.0)
                    candidate_mask = (
                        (is_anomaly & np.isfinite(actual) & (abs_z >= 0))
                        if len(anom_indices) > 0
                        else (np.isfinite(actual) & (abs_z >= 0))
                    )
                    if np.any(candidate_mask):
                        masked_z = np.where(candidate_mask, abs_z, -1.0)
                        peak_idx = int(np.argmax(masked_z))
                        peak_val = float(actual[peak_idx])
                        peak_z_val = float(z_score[peak_idx]) if np.isfinite(z_score[peak_idx]) else 0.0
                        peak_lbl = labels[peak_idx]
                        x_offset = -55 if peak_idx > (n * 0.72) else 14
                        y_offset = -28 if peak_val >= np.nanmedian(actual) else 18
                        ax_top.annotate(
                            f"Peak Z={peak_z_val:+.2f}\n({peak_lbl})",
                            xy=(x[peak_idx], peak_val),
                            xytext=(x_offset, y_offset),
                            textcoords="offset points",
                            fontsize=8,
                            fontweight="bold",
                            color="#991b1b",
                            bbox={
                                "boxstyle": "round,pad=0.25",
                                "facecolor": "#fef2f2",
                                "edgecolor": "#fca5a5",
                                "linewidth": 0.8,
                            },
                            arrowprops={
                                "arrowstyle": "->",
                                "color": "#dc2626",
                                "linewidth": 1.0,
                            },
                            zorder=6,
                        )

                    ax_top.set_title(
                        f"{_truncate_label(metric_name, 56)} — Telemetry vs. Expected (±{z_thresh:.1f}σ Corridor)",
                        fontsize=11,
                        fontweight="bold",
                        color="#0f172a",
                        pad=8,
                    )
                    ax_top.set_ylabel("KPI Value", fontsize=9.5, color="#334155")
                    ax_top.grid(True, linestyle=":", linewidth=0.6, alpha=0.6)
                    ax_top.legend(loc="upper left", fontsize=8, framealpha=0.9)

                    # Bottom Z-score panel
                    ax_bot.axhline(0.0, color="#94a3b8", linewidth=0.8)
                    ax_bot.axhline(
                        z_thresh,
                        color="#dc2626",
                        linestyle="--",
                        linewidth=1.1,
                        label=f"±{z_thresh:.1f}σ",
                    )
                    ax_bot.axhline(-z_thresh, color="#dc2626", linestyle="--", linewidth=1.1)
                    ax_bot.plot(x, z_score, color="#334155", linewidth=1.35, label="Z-Score (Z_t)")
                    if len(anom_indices) > 0:
                        valid_z_anom = anom_indices[np.isfinite(z_score[anom_indices])]
                        if len(valid_z_anom) > 0:
                            ax_bot.scatter(
                                x[valid_z_anom],
                                z_score[valid_z_anom],
                                color="#dc2626",
                                s=28,
                                zorder=5,
                            )

                    ax_bot.set_ylabel("Z-Score", fontsize=9.5, color="#334155")
                    ax_bot.set_xlabel("Timestamp / Observation", fontsize=9.5, color="#334155")
                    ax_bot.grid(True, linestyle=":", linewidth=0.6, alpha=0.6)
                    ax_bot.legend(loc="upper left", fontsize=8, framealpha=0.9)

                    tick_count = min(8, n)
                    if tick_count >= 1:
                        tick_positions = np.unique(np.linspace(0, n - 1, num=tick_count, dtype=int))
                        ax_bot.set_xticks(tick_positions)
                        ax_bot.set_xticklabels(
                            [labels[i] for i in tick_positions],
                            rotation=18,
                            ha="right",
                            fontsize=8,
                        )

                fig.subplots_adjust(left=0.09, right=0.97, top=0.91, bottom=0.16)
                fig.savefig(target_path, dpi=150)
        finally:
            if fig is not None:
                plt.close(fig)

        return target_path

    def plot_pareto(
        self,
        slices: Optional[Sequence[Union[DimensionVarianceSlice, Dict[str, Any]]]],
        output_dir: Union[str, Path],
        slug: str,
        top_n: Optional[int] = None,
        metric_name: str = "KPI",
    ) -> Path:
        """Generates the dimensional Pareto bar + cumulative % line PNG inside output_dir."""
        safe_slug = self.sanitize_slug(slug)
        out_path = self.resolve_output_path(output_dir, f"{safe_slug}_pareto.png")
        return self.generate_pareto_chart(
            slices=slices,
            output_path=out_path,
            top_n=top_n,
            metric_name=metric_name,
        )

    def generate_pareto_chart(
        self,
        slices: Optional[Sequence[Union[DimensionVarianceSlice, Dict[str, Any]]]],
        output_path: Union[str, Path],
        top_n: Optional[int] = None,
        metric_name: str = "KPI",
    ) -> Path:
        """Renders sorted dimensional variance Pareto chart with Other (Tail) grouping and 80% line."""
        limit_n = self.top_pareto_slices if top_n is None else int(top_n)
        if limit_n < 1:
            raise ValueError("top_n must be >= 1.")
        target_path = self._validate_direct_output_path(output_path)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        sorted_slices = self._sort_slices(slices)

        fig = None
        try:
            with matplotlib.rc_context({"text.parse_math": False}):
                fig, ax1 = plt.subplots(figsize=(10, 4.8), dpi=150)

                if not sorted_slices:
                    ax1.text(
                        0.5,
                        0.5,
                        "No dimensional slices met min_sample_size or variance criteria",
                        ha="center",
                        va="center",
                        fontsize=11,
                        color="#475569",
                        transform=ax1.transAxes,
                    )
                    ax1.set_xticks([])
                    ax1.set_yticks([])
                    for spine in ax1.spines.values():
                        spine.set_color("#cbd5e1")
                    ax1.set_title(
                        f"{_truncate_label(metric_name, 56)} — Dimensional Variance Pareto",
                        fontsize=11,
                        fontweight="bold",
                        color="#0f172a",
                    )
                    fig.subplots_adjust(left=0.08, right=0.95, top=0.88, bottom=0.12)
                    fig.savefig(target_path, dpi=150)
                    return target_path

                raw_scores = [max(0.0, float(s["variance_contribution_score"])) for s in sorted_slices]
                total_score = sum(raw_scores)
                # Preserve exact percentages when scores are already normalized (sum <= 1.0);
                # normalize only if caller supplied unnormalized >1.0 scores.
                scale = (100.0 / total_score) if total_score > 1.0001 else 100.0

                display_items: List[Tuple[str, float]] = []
                head = sorted_slices[:limit_n]
                tail = sorted_slices[limit_n:]
                for s in head:
                    lbl = _truncate_label(f"{s['dimension_name']}={s['dimension_value']}", 28)
                    pct = max(0.0, float(s["variance_contribution_score"])) * scale
                    display_items.append((lbl, pct))

                if tail:
                    tail_pct = sum(
                        max(0.0, float(s["variance_contribution_score"])) * scale for s in tail
                    )
                    display_items.append(("Other (Tail)", tail_pct))

                bar_labels = [item[0] for item in display_items]
                bar_pcts = [item[1] for item in display_items]
                cum_pcts = list(np.cumsum(bar_pcts))

                x = np.arange(len(bar_labels), dtype=np.float64)
                bar_colors = [
                    "#94a3b8" if lbl == "Other (Tail)" else "#2563eb"
                    for lbl in bar_labels
                ]
                bars = ax1.bar(x, bar_pcts, width=0.62, color=bar_colors, alpha=0.9, label="Variance Share (%)")
                ax1.set_ylabel("Variance Share (%)", fontsize=9.5, color="#1e3a8a")
                ax1.set_ylim(0, max(105.0, max(bar_pcts, default=0.0) * 1.15))
                ax1.grid(True, axis="y", linestyle=":", linewidth=0.6, alpha=0.6)
                ax1.set_xticks(x)
                ax1.set_xticklabels(bar_labels, rotation=24, ha="right", fontsize=8.5)

                for bar, val in zip(bars, bar_pcts):
                    ax1.text(
                        bar.get_x() + bar.get_width() / 2.0,
                        bar.get_height() + 1.2,
                        f"{val:.1f}%",
                        ha="center",
                        va="bottom",
                        fontsize=7.5,
                        color="#1e293b",
                    )

                ax2 = ax1.twinx()
                ax2.plot(
                    x,
                    cum_pcts,
                    color="#0f172a",
                    marker="o",
                    markersize=4.5,
                    linewidth=1.8,
                    label="Cumulative Share (%)",
                )
                ax2.axhline(
                    80.0,
                    color="#dc2626",
                    linestyle="--",
                    linewidth=1.2,
                    label="80% Pareto Threshold",
                )
                ax2.set_ylabel("Cumulative Share (%)", fontsize=9.5, color="#0f172a")
                ax2.set_ylim(0, max(108.0, max(cum_pcts, default=100.0) * 1.05))

                ax1.set_title(
                    f"{_truncate_label(metric_name, 56)} — Root-Cause Dimensional Pareto",
                    fontsize=11,
                    fontweight="bold",
                    color="#0f172a",
                    pad=10,
                )

                h1, l1 = ax1.get_legend_handles_labels()
                h2, l2 = ax2.get_legend_handles_labels()
                ax1.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=8, framealpha=0.92)

                fig.subplots_adjust(left=0.08, right=0.91, top=0.89, bottom=0.26)
                fig.savefig(target_path, dpi=150)
        finally:
            if fig is not None:
                plt.close(fig)

        return target_path

    def build_report_context(
        self,
        incident_data: Union[Dict[str, Any], AnomalyEvent],
        detection_df: Optional[pd.DataFrame] = None,
        slices: Optional[Sequence[Union[DimensionVarianceSlice, Dict[str, Any]]]] = None,
        localization: Optional[TemporalLocalizationResult] = None,
        provenance: Optional[Dict[str, Any]] = None,
        action_items: Optional[Sequence[Dict[str, Any]]] = None,
        executive_summary: Optional[Sequence[str]] = None,
        business_impact_note: Optional[str] = None,
        timeseries_chart_path: Optional[Union[str, Path]] = None,
        pareto_chart_path: Optional[Union[str, Path]] = None,
        z_threshold: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Builds a strict, grounded template context matching post_mortem.html."""
        raw_incident: Dict[str, Any]
        if isinstance(incident_data, AnomalyEvent):
            raw_incident = {
                "timestamp": incident_data.timestamp,
                "metric_id": incident_data.metric_name,
                "metric_name": incident_data.metric_name,
                "actual_value": incident_data.actual_value,
                "expected_value": incident_data.expected_value,
                "residual": incident_data.residual,
                "z_score": incident_data.z_score,
                "peak_z_score": abs(incident_data.z_score),
                "severity": incident_data.severity,
            }
        elif isinstance(incident_data, dict):
            raw_incident = dict(incident_data)
        else:
            raise TypeError(f"Unsupported incident_data type: {type(incident_data).__name__}")

        resolved_z_thresh = (
            float(z_threshold)
            if _is_finite_number(z_threshold)
            else (
                float(raw_incident["z_threshold"])
                if _is_finite_number(raw_incident.get("z_threshold"))
                else float(config.detection.z_threshold)
            )
        )

        metric_id = str(
            raw_incident.get("metric_id")
            or (localization.metric_id if localization else None)
            or raw_incident.get("metric_name")
            or "unknown_metric"
        )
        metric_name = str(raw_incident.get("metric_name") or metric_id)
        domain = str(raw_incident.get("domain") or "N/A")
        severity = str(raw_incident.get("severity") or "CRITICAL").upper()

        timestamp = str(
            raw_incident.get("timestamp")
            or (localization.incident_timestamp if localization else None)
            or "N/A"
        )
        incident_start = str(
            raw_incident.get("incident_start")
            or (localization.window_start if localization else None)
            or timestamp
        )
        incident_end = str(
            raw_incident.get("incident_end")
            or (localization.window_end if localization else None)
            or timestamp
        )

        actual_val = _to_float_or_none(
            raw_incident.get("actual_value", raw_incident.get("actual"))
        )
        if actual_val is None and localization is not None:
            actual_val = _to_float_or_none(localization.incident_kpi)

        expected_val = _to_float_or_none(
            raw_incident.get("expected_value", raw_incident.get("expected"))
        )
        if expected_val is None and localization is not None:
            expected_val = _to_float_or_none(localization.baseline_mean)

        total_volume = _to_float_or_none(raw_incident.get("total_volume"))
        if total_volume is None and localization is not None:
            total_volume = _to_float_or_none(localization.incident_volume)

        peak_z_val = _to_float_or_none(
            raw_incident.get("peak_z_score", raw_incident.get("z_score"))
        )
        if peak_z_val is None and detection_df is not None and not detection_df.empty and "z_score" in detection_df.columns:
            z_series = pd.to_numeric(detection_df["z_score"], errors="coerce")
            finite_z = z_series[np.isfinite(z_series)]
            if not finite_z.empty:
                peak_z_val = float(np.abs(finite_z).max())
        if peak_z_val is None and localization is not None:
            peak_z_val = _to_float_or_none(localization.peak_z_score)
        if peak_z_val is None:
            peak_z_val = 0.0

        # If detection_df is available and actual/expected were omitted, take values from peak |Z| row
        if detection_df is not None and not detection_df.empty:
            z_col = (
                pd.to_numeric(detection_df["z_score"], errors="coerce")
                if "z_score" in detection_df.columns
                else pd.Series(0.0, index=detection_df.index)
            )
            finite_mask = np.isfinite(z_col.to_numpy(dtype=np.float64))
            if np.any(finite_mask):
                peak_pos = int(np.argmax(np.where(finite_mask, np.abs(z_col.to_numpy(dtype=np.float64)), -1.0)))
                peak_row = detection_df.iloc[peak_pos]
                if actual_val is None:
                    actual_val = _to_float_or_none(peak_row.get("actual"))
                if expected_val is None:
                    expected_val = _to_float_or_none(peak_row.get("expected"))

        delta_pct_val = _to_float_or_none(raw_incident.get("delta_pct"))
        if delta_pct_val is None:
            delta_pct_val, delta_pct_formatted = _format_delta_pct(actual_val, expected_val)
        else:
            delta_pct_formatted = str(
                raw_incident.get("delta_pct_formatted") or f"{delta_pct_val:+.2f}%"
            )

        actual_formatted = str(raw_incident.get("actual_formatted") or _format_number(actual_val))
        expected_formatted = str(
            raw_incident.get("expected_formatted") or _format_number(expected_val)
        )
        total_volume_formatted = str(
            raw_incident.get("total_volume_formatted")
            or (_format_number(total_volume, is_integer=True) if total_volume is not None else "N/A")
        )
        peak_z_formatted = f"{abs(peak_z_val):.2f}" if _is_finite_number(peak_z_val) else "0.00"

        incident_ctx: Dict[str, Any] = {
            "severity": severity,
            "metric_name": metric_name,
            "metric_id": metric_id,
            "domain": domain,
            "timestamp": timestamp,
            "incident_start": incident_start,
            "incident_end": incident_end,
            "z_threshold": round(resolved_z_thresh, 4),
            "total_volume": int(round(total_volume)) if total_volume is not None else None,
            "total_volume_formatted": total_volume_formatted,
            "actual_value": actual_val,
            "actual_formatted": actual_formatted,
            "expected_value": expected_val,
            "expected_formatted": expected_formatted,
            "delta_pct": round(delta_pct_val, 4) if delta_pct_val is not None else None,
            "delta_pct_formatted": delta_pct_formatted,
            "peak_z_score": peak_z_formatted,
        }

        impact_note = (
            str(business_impact_note).strip()
            if business_impact_note
            else str(raw_incident.get("business_impact_note") or _DEFAULT_BUSINESS_IMPACT_NOTE)
        )
        if not impact_note:
            impact_note = _DEFAULT_BUSINESS_IMPACT_NOTE

        # Normalize and format dimensional slices
        sorted_slices = self._sort_slices(slices)
        raw_score_sum = sum(max(0.0, s["variance_contribution_score"]) for s in sorted_slices)
        score_scale = (100.0 / raw_score_sum) if raw_score_sum > 1.0001 else 100.0

        formatted_slices: List[Dict[str, Any]] = []
        running_cum = 0.0
        for s in sorted_slices:
            share_pct = max(0.0, float(s["variance_contribution_score"])) * score_scale
            running_cum += share_pct
            formatted_slices.append(
                {
                    "dimension_name": s["dimension_name"],
                    "dimension_value": s["dimension_value"],
                    "expected_formatted": _format_number(s["expected_kpi"]),
                    "actual_formatted": _format_number(s["actual_kpi"]),
                    "delta_formatted": _format_signed_number(s["delta"]),
                    "volume_formatted": _format_number(s["volume"], is_integer=True),
                    "variance_share_pct": f"{share_pct:.1f}%",
                    "cumulative_share_pct": f"{min(100.0, running_cum):.1f}%",
                }
            )

        # Provenance context
        prov_in = dict(provenance or {})
        min_sample_size = prov_in.get("min_sample_size", config.detection.min_sample_size)
        generated_at_utc = str(
            prov_in.get("generated_at_utc")
            or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        )
        data_source = str(prov_in.get("data_source") or config.db_path)
        raw_queries = prov_in.get("executed_queries") or []
        executed_queries = [
            {
                "label": str(q.get("label", "Query")),
                "sql": str(q.get("sql", "")),
                "params": str(q.get("params", "()")),
            }
            for q in raw_queries
            if isinstance(q, dict)
        ]
        provenance_ctx: Dict[str, Any] = {
            "data_source": data_source,
            "min_sample_size": min_sample_size,
            "generated_at_utc": generated_at_utc,
            "executed_queries": executed_queries,
        }

        # Statistical summary rows
        statistical_summary = self._build_statistical_summary(
            incident_ctx=incident_ctx,
            detection_df=detection_df,
            localization=localization,
            z_threshold=resolved_z_thresh,
        )

        # Grounded 3-sentence Executive Summary
        if executive_summary is not None:
            exec_summary_list = [str(line) for line in executive_summary if str(line).strip()]
        elif isinstance(raw_incident.get("executive_summary"), list):
            exec_summary_list = [
                str(line) for line in raw_incident["executive_summary"] if str(line).strip()
            ]
        elif raw_incident.get("summary"):
            exec_summary_list = [str(raw_incident["summary"])]
        else:
            exec_summary_list = self._build_executive_summary(
                incident_ctx=incident_ctx,
                formatted_slices=formatted_slices,
                min_sample_size=min_sample_size,
                business_impact_note=impact_note,
            )

        # Action items
        if action_items is not None:
            action_list = [
                {
                    "priority": str(item.get("priority", "P1")),
                    "owner": str(item.get("owner", "On-Call SRE")),
                    "action": str(item.get("action", "")),
                    "evidence": str(item.get("evidence", "")),
                }
                for item in action_items
            ]
        else:
            action_list = self._build_action_items(
                incident_ctx=incident_ctx,
                formatted_slices=formatted_slices,
                min_sample_size=min_sample_size,
            )

        return {
            "incident": incident_ctx,
            "business_impact_note": impact_note,
            "executive_summary": exec_summary_list,
            "timeseries_chart_data_uri": _encode_png_data_uri(timeseries_chart_path),
            "statistical_summary": statistical_summary,
            "pareto_chart_data_uri": _encode_png_data_uri(pareto_chart_path),
            "slices": formatted_slices,
            "action_items": action_list,
            "provenance": provenance_ctx,
        }

    @staticmethod
    def _build_statistical_summary(
        incident_ctx: Dict[str, Any],
        detection_df: Optional[pd.DataFrame],
        localization: Optional[TemporalLocalizationResult],
        z_threshold: float,
    ) -> List[Dict[str, str]]:
        rows: List[Dict[str, str]] = [
            {"label": "Peak |Z-Score|", "value": str(incident_ctx["peak_z_score"])},
            {"label": "Detection Threshold", "value": f"±{z_threshold:.2f}σ"},
            {"label": "Actual KPI (Incident)", "value": str(incident_ctx["actual_formatted"])},
            {"label": "Expected Baseline", "value": str(incident_ctx["expected_formatted"])},
            {"label": "Relative Delta (%)", "value": str(incident_ctx["delta_pct_formatted"])},
        ]

        if detection_df is not None and not detection_df.empty:
            rows.append({"label": "Telemetry Observations", "value": f"{len(detection_df):,}"})
            if "is_anomaly" in detection_df.columns:
                anom_count = int(detection_df["is_anomaly"].fillna(False).sum())
                rows.append({"label": "Flagged Anomaly Points", "value": f"{anom_count:,}"})
            if "rolling_std" in detection_df.columns:
                rstd = pd.to_numeric(detection_df["rolling_std"], errors="coerce")
                finite_rstd = rstd[np.isfinite(rstd)]
                if not finite_rstd.empty:
                    rows.append(
                        {
                            "label": "Mean Rolling Residual Std (σ_t)",
                            "value": _format_number(float(finite_rstd.mean())),
                        }
                    )
            if "upper_bound" in detection_df.columns and "lower_bound" in detection_df.columns:
                ub = pd.to_numeric(detection_df["upper_bound"], errors="coerce")
                lb = pd.to_numeric(detection_df["lower_bound"], errors="coerce")
                if "z_score" in detection_df.columns:
                    zc = pd.to_numeric(detection_df["z_score"], errors="coerce").to_numpy(dtype=np.float64)
                    fmask = np.isfinite(zc)
                    if np.any(fmask):
                        idx = int(np.argmax(np.where(fmask, np.abs(zc), -1.0)))
                        u_val = _to_float_or_none(ub.iloc[idx])
                        l_val = _to_float_or_none(lb.iloc[idx])
                        if u_val is not None and l_val is not None:
                            rows.append(
                                {
                                    "label": "Peak Confidence Corridor",
                                    "value": f"[{_format_number(l_val)}, {_format_number(u_val)}]",
                                }
                            )
        elif localization is not None:
            rows.append(
                {"label": "Localized Hourly Buckets", "value": f"{len(localization.buckets):,}"}
            )
            rows.append(
                {
                    "label": "Window Baseline Std Dev",
                    "value": _format_number(localization.baseline_stddev),
                }
            )

        return rows

    @staticmethod
    def _build_executive_summary(
        incident_ctx: Dict[str, Any],
        formatted_slices: List[Dict[str, Any]],
        min_sample_size: Any,
        business_impact_note: str,
    ) -> List[str]:
        s1 = (
            f"A {incident_ctx['severity']} anomaly was detected for {incident_ctx['metric_name']} "
            f"({incident_ctx['metric_id']}) at {incident_ctx['timestamp']} "
            f"(window {incident_ctx['incident_start']} to {incident_ctx['incident_end']}), "
            f"with actual KPI {incident_ctx['actual_formatted']} versus expected "
            f"{incident_ctx['expected_formatted']} ({incident_ctx['delta_pct_formatted']}, "
            f"peak |Z| = {incident_ctx['peak_z_score']} vs ±{incident_ctx['z_threshold']}σ threshold)."
        )

        if formatted_slices:
            top = formatted_slices[0]
            if len(formatted_slices) > 1:
                second = formatted_slices[1]
                s2 = (
                    f"Dimensional drill-down attributes the largest variance share to "
                    f"{top['dimension_name']}={top['dimension_value']} ({top['variance_share_pct']} share, "
                    f"delta {top['delta_formatted']}, volume {top['volume_formatted']}), followed by "
                    f"{second['dimension_name']}={second['dimension_value']} ({second['variance_share_pct']} share, "
                    f"cumulative {second['cumulative_share_pct']})."
                )
            else:
                s2 = (
                    f"Dimensional drill-down isolated {top['dimension_name']}={top['dimension_value']} "
                    f"as the primary contributor ({top['variance_share_pct']} variance share, "
                    f"delta {top['delta_formatted']}, volume {top['volume_formatted']})."
                )
        else:
            s2 = (
                f"Dimensional drill-down did not identify any segment meeting the minimum sample-size "
                f"guard (N >= {min_sample_size}) and positive variance attribution criteria."
            )

        if formatted_slices:
            top = formatted_slices[0]
            s3 = (
                f"Observed incident volume was {incident_ctx['total_volume_formatted']} with business impact "
                f"status '{business_impact_note}'; immediate triage should focus on "
                f"{top['dimension_name']}={top['dimension_value']} and verify Z-score return within "
                f"±{incident_ctx['z_threshold']}σ."
            )
        else:
            s3 = (
                f"Observed incident volume was {incident_ctx['total_volume_formatted']} with business impact "
                f"status '{business_impact_note}'; triage should audit global ingestion and dimensional "
                f"coverage while monitoring Z-score recovery."
            )
        return [s1, s2, s3]

    @staticmethod
    def _build_action_items(
        incident_ctx: Dict[str, Any],
        formatted_slices: List[Dict[str, Any]],
        min_sample_size: Any,
    ) -> List[Dict[str, str]]:
        if formatted_slices:
            top = formatted_slices[0]
            items: List[Dict[str, str]] = [
                {
                    "priority": "P0",
                    "owner": "On-Call SRE / Service Owner",
                    "action": (
                        f"Investigate primary variance driver "
                        f"{top['dimension_name']}={top['dimension_value']} for {incident_ctx['metric_id']}."
                    ),
                    "evidence": (
                        f"{top['variance_share_pct']} variance share; actual {top['actual_formatted']} vs "
                        f"expected {top['expected_formatted']} (delta {top['delta_formatted']}, "
                        f"volume {top['volume_formatted']})."
                    ),
                }
            ]
            if len(formatted_slices) > 1:
                second = formatted_slices[1]
                items.append(
                    {
                        "priority": "P1",
                        "owner": "Data / Platform Engineering",
                        "action": (
                            f"Inspect secondary contributor "
                            f"{second['dimension_name']}={second['dimension_value']} and upstream dependencies."
                        ),
                        "evidence": (
                            f"{second['variance_share_pct']} variance share (cumulative "
                            f"{second['cumulative_share_pct']}; delta {second['delta_formatted']}, "
                            f"volume {second['volume_formatted']})."
                        ),
                    }
                )
            items.append(
                {
                    "priority": "P2",
                    "owner": "Analytics / BI Lead",
                    "action": (
                        f"Verify {incident_ctx['metric_id']} Z-score stabilization within "
                        f"±{incident_ctx['z_threshold']}σ corridor."
                    ),
                    "evidence": (
                        f"Peak |Z|={incident_ctx['peak_z_score']} at {incident_ctx['timestamp']} "
                        f"with support floor N >= {min_sample_size}."
                    ),
                }
            )
            return items

        return [
            {
                "priority": "P0",
                "owner": "On-Call SRE / Data Engineering",
                "action": f"Investigate unlocalized KPI deviation for {incident_ctx['metric_id']}.",
                "evidence": (
                    f"Peak |Z|={incident_ctx['peak_z_score']} exceeded ±{incident_ctx['z_threshold']}σ, "
                    f"with 0 dimensional slices meeting N >= {min_sample_size}."
                ),
            },
            {
                "priority": "P1",
                "owner": "Analytics / BI Lead",
                "action": "Audit dimensional attribute coverage and volume thresholds in kpi_raw_events.",
                "evidence": (
                    f"Incident window {incident_ctx['incident_start']} to {incident_ctx['incident_end']} "
                    f"returned no qualifying attribution slices."
                ),
            },
        ]

    def generate_markdown_summary(self, incident_data: Dict[str, Any]) -> str:
        """Backward-compatible Markdown summary renderer; supports minimal and full contexts."""
        if not isinstance(incident_data, dict):
            raise TypeError("incident_data must be a dictionary.")
        if {"incident", "provenance", "slices", "action_items"}.issubset(incident_data.keys()):
            return self.render_markdown(incident_data)
        ctx = self.build_report_context(incident_data)
        return self.render_markdown(ctx)

    def render_markdown(
        self,
        context: Dict[str, Any],
        output_path: Optional[Union[str, Path]] = None,
        timeseries_chart_relpath: Optional[str] = None,
        pareto_chart_relpath: Optional[str] = None,
    ) -> str:
        """Renders the shared 6-section grounded post-mortem in Markdown."""
        inc = context["incident"]
        prov = context["provenance"]
        lines: List[str] = [
            f"# Incident Post-Mortem: {inc['metric_name']} (`{inc['metric_id']}`)",
            "",
            "## 1. Incident Header",
            f"- **Severity:** {inc['severity']}",
            f"- **Domain:** {inc['domain']}",
            f"- **Detection Time (UTC):** {inc['timestamp']}",
            f"- **Incident Window:** {inc['incident_start']} -> {inc['incident_end']}",
            f"- **Actual:** {inc['actual_formatted']}",
            f"- **Expected:** {inc['expected_formatted']}",
            f"- **Delta %:** {inc['delta_pct_formatted']}",
            f"- **Peak |Z-Score|:** {inc['peak_z_score']} (Threshold: ±{inc['z_threshold']}σ)",
            f"- **Volume:** {inc['total_volume_formatted']}",
            f"- **Business Impact:** {context['business_impact_note']}",
            "",
            "## 2. Executive Summary",
        ]

        if context.get("executive_summary"):
            for sentence in context["executive_summary"]:
                lines.append(f"- {sentence}")
        else:
            lines.append("- No executive summary statements were generated.")

        lines.extend(["", "## 3. Statistical Proof & Baselines"])
        if timeseries_chart_relpath:
            lines.append(f"![Time-Series Baseline and Anomaly Corridor]({timeseries_chart_relpath})")
            lines.append("")
        elif context.get("timeseries_chart_data_uri"):
            lines.append("- Time-series baseline chart embedded in HTML/PDF report.")
            lines.append("")

        if context.get("statistical_summary"):
            lines.append("| Statistical Metric | Value |")
            lines.append("| :--- | ---: |")
            for row in context["statistical_summary"]:
                lines.append(
                    f"| {_escape_markdown_cell(row['label'])} | {_escape_markdown_cell(row['value'])} |"
                )
        else:
            lines.append("No statistical baseline summary rows available.")

        lines.extend(["", "## 4. Root Cause Analysis"])
        if pareto_chart_relpath:
            lines.append(f"![Dimensional Variance Pareto Chart]({pareto_chart_relpath})")
            lines.append("")
        elif context.get("pareto_chart_data_uri"):
            lines.append("- Dimensional Pareto chart embedded in HTML/PDF report.")
            lines.append("")

        if context.get("slices"):
            lines.append(
                "| Dimension | Segment Value | Expected | Actual | Delta | Volume | Variance Share | Cumulative Share |"
            )
            lines.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |")
            for s in context["slices"]:
                lines.append(
                    f"| {_escape_markdown_cell(s['dimension_name'])} | {_escape_markdown_cell(s['dimension_value'])} | "
                    f"{_escape_markdown_cell(s['expected_formatted'])} | {_escape_markdown_cell(s['actual_formatted'])} | "
                    f"{_escape_markdown_cell(s['delta_formatted'])} | {_escape_markdown_cell(s['volume_formatted'])} | "
                    f"{_escape_markdown_cell(s['variance_share_pct'])} | {_escape_markdown_cell(s['cumulative_share_pct'])} |"
                )
        else:
            lines.append(
                "No dimensional slices met the minimum sample-size or variance attribution criteria."
            )

        lines.extend(["", "## 5. Causal Attribution & Prioritized Action Items"])
        if context.get("action_items"):
            lines.append("| Priority | Owner | Recommended Action | Grounded Evidence |")
            lines.append("| :--- | :--- | :--- | :--- |")
            for item in context["action_items"]:
                lines.append(
                    f"| {_escape_markdown_cell(item['priority'])} | {_escape_markdown_cell(item['owner'])} | "
                    f"{_escape_markdown_cell(item['action'])} | {_escape_markdown_cell(item['evidence'])} |"
                )
        else:
            lines.append("No prioritized remediation actions were recorded.")

        lines.extend(
            [
                "",
                "## 6. Query & Data Provenance Appendix",
                f"- **Data Source:** `{prov['data_source']}`",
                f"- **Minimum Sample Size:** {prov['min_sample_size']}",
                f"- **Generated At (UTC):** {prov['generated_at_utc']}",
                "",
            ]
        )
        if prov.get("executed_queries"):
            for q in prov["executed_queries"]:
                lines.append(f"### {q['label']}")
                lines.append("```sql")
                lines.append(str(q["sql"]))
                lines.append("```")
                lines.append(f"**Bound Parameters:** `{q['params']}`")
                lines.append("")
        else:
            lines.append("No executed SQL queries were logged in the provenance appendix.")

        markdown_text = "\n".join(lines).rstrip() + "\n"
        if output_path is not None:
            target = self._validate_direct_output_path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(markdown_text, encoding="utf-8")
        return markdown_text

    def render_html(
        self,
        context: Dict[str, Any],
        output_path: Optional[Union[str, Path]] = None,
        template_name: str = _DEFAULT_TEMPLATE_NAME,
    ) -> str:
        """Renders standalone HTML via Jinja2 autoescaping and StrictUndefined."""
        safe_tpl = self.validate_filename(template_name)
        env = self._create_jinja_env()
        template = env.get_template(safe_tpl)
        html_text = template.render(**context)
        if output_path is not None:
            target = self._validate_direct_output_path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(html_text, encoding="utf-8")
        return html_text

    @staticmethod
    def _build_scaled_rl_image(image_path: Optional[Union[str, Path]], max_width: float, max_height: float) -> Optional[RLImage]:
        if image_path is None:
            return None
        path = Path(image_path)
        if not path.is_file() or path.stat().st_size == 0:
            return None
        reader = ImageReader(str(path))
        img_w, img_h = reader.getSize()
        if img_w <= 0 or img_h <= 0:
            return None
        scale = min(max_width / float(img_w), max_height / float(img_h))
        return RLImage(str(path), width=float(img_w) * scale, height=float(img_h) * scale)

    def render_pdf(
        self,
        context: Dict[str, Any],
        output_path: Union[str, Path],
        timeseries_chart_path: Optional[Union[str, Path]] = None,
        pareto_chart_path: Optional[Union[str, Path]] = None,
    ) -> Path:
        """Builds an executive PDF report using ReportLab Platypus with XML-escaped Paragraphs."""
        target = self._validate_direct_output_path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)

        doc = SimpleDocTemplate(
            str(target),
            pagesize=letter,
            leftMargin=0.55 * inch,
            rightMargin=0.55 * inch,
            topMargin=0.55 * inch,
            bottomMargin=0.55 * inch,
            title=f"Incident Post-Mortem - {context['incident']['metric_id']}",
        )

        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "PMTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=16,
            leading=20,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=4,
        )
        section_style = ParagraphStyle(
            "PMSection",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=12,
            leading=15,
            textColor=colors.HexColor("#1e3a8a"),
            spaceBefore=12,
            spaceAfter=6,
        )
        body_style = ParagraphStyle(
            "PMBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9.2,
            leading=13,
            textColor=colors.HexColor("#334155"),
            spaceAfter=4,
        )
        cell_style = ParagraphStyle(
            "PMCell",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=10.5,
            textColor=colors.HexColor("#1e293b"),
        )
        header_cell_style = ParagraphStyle(
            "PMHeaderCell",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10.5,
            textColor=colors.HexColor("#0f172a"),
        )
        code_style = ParagraphStyle(
            "PMCode",
            parent=styles["Code"],
            fontName="Courier",
            fontSize=7.5,
            leading=9.5,
            textColor=colors.HexColor("#0f172a"),
            backColor=colors.HexColor("#f8fafc"),
            leftIndent=6,
            rightIndent=6,
            spaceBefore=3,
            spaceAfter=6,
        )

        inc = context["incident"]
        prov = context["provenance"]
        usable_w = doc.width

        story: List[Any] = []

        # Section 1: Incident Header
        story.append(
            Paragraph(
                xml_escape(f"Executive Incident Post-Mortem: {inc['metric_name']} ({inc['metric_id']})"),
                title_style,
            )
        )
        story.append(
            Paragraph(
                xml_escape(
                    f"Severity: {inc['severity']}  |  Domain: {inc['domain']}  |  "
                    f"Detected (UTC): {inc['timestamp']}  |  Window: {inc['incident_start']} -> {inc['incident_end']}"
                ),
                body_style,
            )
        )
        story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#cbd5e1"), spaceAfter=8))

        kpi_headers = [
            Paragraph(xml_escape(h), header_cell_style)
            for h in ["Actual", "Expected", "Delta %", "Peak |Z-Score|", "Volume"]
        ]
        kpi_values = [
            Paragraph(xml_escape(str(inc["actual_formatted"])), cell_style),
            Paragraph(xml_escape(str(inc["expected_formatted"])), cell_style),
            Paragraph(xml_escape(str(inc["delta_pct_formatted"])), cell_style),
            Paragraph(xml_escape(f"{inc['peak_z_score']} (±{inc['z_threshold']}σ)"), cell_style),
            Paragraph(xml_escape(str(inc["total_volume_formatted"])), cell_style),
        ]
        kpi_table = Table([kpi_headers, kpi_values], colWidths=[usable_w / 5.0] * 5, repeatRows=1)
        kpi_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eff6ff")),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.append(kpi_table)
        story.append(Spacer(1, 6))
        story.append(
            Paragraph(
                f"<b>Business Impact Note:</b> {xml_escape(str(context['business_impact_note']))}",
                body_style,
            )
        )

        # Section 2: Executive Summary
        story.append(Paragraph("2. Executive Summary", section_style))
        if context.get("executive_summary"):
            for sentence in context["executive_summary"]:
                story.append(Paragraph(f"&bull; {xml_escape(str(sentence))}", body_style))
        else:
            story.append(Paragraph("No executive summary statements were generated.", body_style))

        # Section 3: Statistical Proof & Baselines
        story.append(Paragraph("3. Statistical Proof & Baselines", section_style))
        ts_img = self._build_scaled_rl_image(timeseries_chart_path, usable_w, 3.6 * inch)
        if ts_img is not None:
            story.append(ts_img)
            story.append(Spacer(1, 6))

        if context.get("statistical_summary"):
            stat_rows = [
                [
                    Paragraph("Statistical Metric", header_cell_style),
                    Paragraph("Value", header_cell_style),
                ]
            ]
            for row in context["statistical_summary"]:
                stat_rows.append(
                    [
                        Paragraph(xml_escape(str(row["label"])), cell_style),
                        Paragraph(xml_escape(str(row["value"])), cell_style),
                    ]
                )
            stat_table = Table(
                stat_rows,
                colWidths=[usable_w * 0.62, usable_w * 0.38],
                repeatRows=1,
            )
            stat_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 6),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                    ]
                )
            )
            story.append(stat_table)

        # Section 4: Root Cause Analysis
        story.append(Paragraph("4. Root Cause Analysis", section_style))
        pareto_img = self._build_scaled_rl_image(pareto_chart_path, usable_w, 3.3 * inch)
        if pareto_img is not None:
            story.append(pareto_img)
            story.append(Spacer(1, 6))

        if context.get("slices"):
            slice_headers = [
                "Dimension",
                "Segment",
                "Expected",
                "Actual",
                "Delta",
                "Volume",
                "Share",
                "Cumul.",
            ]
            slice_rows = [[Paragraph(xml_escape(h), header_cell_style) for h in slice_headers]]
            for s in context["slices"]:
                slice_rows.append(
                    [
                        Paragraph(xml_escape(str(s["dimension_name"])), cell_style),
                        Paragraph(xml_escape(str(s["dimension_value"])), cell_style),
                        Paragraph(xml_escape(str(s["expected_formatted"])), cell_style),
                        Paragraph(xml_escape(str(s["actual_formatted"])), cell_style),
                        Paragraph(xml_escape(str(s["delta_formatted"])), cell_style),
                        Paragraph(xml_escape(str(s["volume_formatted"])), cell_style),
                        Paragraph(xml_escape(str(s["variance_share_pct"])), cell_style),
                        Paragraph(xml_escape(str(s["cumulative_share_pct"])), cell_style),
                    ]
                )
            col_fractions = [0.14, 0.19, 0.11, 0.11, 0.12, 0.11, 0.11, 0.11]
            slice_table = Table(
                slice_rows,
                colWidths=[usable_w * f for f in col_fractions],
                repeatRows=1,
            )
            slice_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 4),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            story.append(slice_table)
        else:
            story.append(
                Paragraph(
                    "No dimensional slices met the minimum sample-size or variance attribution criteria.",
                    body_style,
                )
            )

        # Section 5: Causal Attribution & Prioritized Action Items
        story.append(Paragraph("5. Causal Attribution & Prioritized Action Items", section_style))
        if context.get("action_items"):
            action_rows = [
                [
                    Paragraph(xml_escape(h), header_cell_style)
                    for h in ["Priority", "Owner", "Recommended Action", "Grounded Evidence"]
                ]
            ]
            for item in context["action_items"]:
                action_rows.append(
                    [
                        Paragraph(xml_escape(str(item["priority"])), cell_style),
                        Paragraph(xml_escape(str(item["owner"])), cell_style),
                        Paragraph(xml_escape(str(item["action"])), cell_style),
                        Paragraph(xml_escape(str(item["evidence"])), cell_style),
                    ]
                )
            action_table = Table(
                action_rows,
                colWidths=[usable_w * 0.09, usable_w * 0.21, usable_w * 0.35, usable_w * 0.35],
                repeatRows=1,
            )
            action_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f1f5f9")),
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ("LEFTPADDING", (0, 0), (-1, -1), 5),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.append(action_table)
        else:
            story.append(Paragraph("No prioritized remediation actions were recorded.", body_style))

        # Section 6: Query & Data Provenance Appendix
        story.append(Paragraph("6. Query & Data Provenance Appendix", section_style))
        story.append(
            Paragraph(
                xml_escape(
                    f"Data Source: {prov['data_source']}  |  "
                    f"Min Sample Size: {prov['min_sample_size']}  |  "
                    f"Generated At (UTC): {prov['generated_at_utc']}"
                ),
                body_style,
            )
        )
        if prov.get("executed_queries"):
            for q in prov["executed_queries"]:
                story.append(Paragraph(f"<b>{xml_escape(str(q['label']))}</b>", body_style))
                story.append(Paragraph(xml_escape(str(q["sql"])), code_style))
                story.append(
                    Paragraph(f"<b>Params:</b> {xml_escape(str(q['params']))}", cell_style)
                )
                story.append(Spacer(1, 4))
        else:
            story.append(
                Paragraph("No executed SQL queries were logged in the provenance appendix.", body_style)
            )

        doc.build(story)
        return target

    def generate_post_mortem(
        self,
        incident_data: Union[Dict[str, Any], AnomalyEvent],
        detection_df: Optional[pd.DataFrame] = None,
        slices: Optional[Sequence[Union[DimensionVarianceSlice, Dict[str, Any]]]] = None,
        localization: Optional[TemporalLocalizationResult] = None,
        output_dir: Optional[Union[str, Path]] = None,
        slug: Optional[str] = None,
        provenance: Optional[Dict[str, Any]] = None,
        action_items: Optional[Sequence[Dict[str, Any]]] = None,
        executive_summary: Optional[Sequence[str]] = None,
        business_impact_note: Optional[str] = None,
        z_threshold: Optional[float] = None,
        top_pareto_slices: Optional[int] = None,
    ) -> PostMortemArtifacts:
        """Generates charts, context, and Markdown/HTML/PDF reports in output_dir."""
        target_dir_input = output_dir if output_dir is not None else self.default_output_dir
        if isinstance(target_dir_input, str) and (not target_dir_input.strip() or "\x00" in target_dir_input):
            raise ValueError("output_dir must be a valid non-empty path.")
        resolved_dir = Path(target_dir_input).resolve()

        # Derive or strictly validate slug before creating directories/files
        if slug is not None:
            safe_slug = self.sanitize_slug(slug)
        else:
            if isinstance(incident_data, AnomalyEvent):
                m_id = incident_data.metric_name
                ts = incident_data.timestamp
            elif isinstance(incident_data, dict):
                m_id = str(incident_data.get("metric_id") or incident_data.get("metric_name") or "kpi")
                ts = str(incident_data.get("timestamp") or "") or None
            else:
                raise TypeError(f"Unsupported incident_data type: {type(incident_data).__name__}")
            safe_slug = self.make_safe_slug(m_id, ts)

        resolved_dir.mkdir(parents=True, exist_ok=True)

        ts_chart_path = self.resolve_output_path(resolved_dir, f"{safe_slug}_timeseries.png")
        pareto_chart_path = self.resolve_output_path(resolved_dir, f"{safe_slug}_pareto.png")
        md_path = self.resolve_output_path(resolved_dir, f"{safe_slug}.md")
        html_path = self.resolve_output_path(resolved_dir, f"{safe_slug}.html")
        pdf_path = self.resolve_output_path(resolved_dir, f"{safe_slug}.pdf")

        # Determine metric_name & z_threshold for chart titles/bands
        if isinstance(incident_data, AnomalyEvent):
            chart_metric_name = incident_data.metric_name
            chart_z = float(z_threshold) if _is_finite_number(z_threshold) else float(config.detection.z_threshold)
        elif isinstance(incident_data, dict):
            chart_metric_name = str(
                incident_data.get("metric_name") or incident_data.get("metric_id") or "KPI"
            )
            chart_z = (
                float(z_threshold)
                if _is_finite_number(z_threshold)
                else (
                    float(incident_data["z_threshold"])
                    if _is_finite_number(incident_data.get("z_threshold"))
                    else float(config.detection.z_threshold)
                )
            )
        else:
            raise TypeError(f"Unsupported incident_data type: {type(incident_data).__name__}")

        ts_df = detection_df if detection_df is not None else pd.DataFrame()
        self.generate_timeseries_chart(
            detection_df=ts_df,
            output_path=ts_chart_path,
            z_threshold=chart_z,
            metric_name=chart_metric_name,
        )
        self.generate_pareto_chart(
            slices=slices,
            output_path=pareto_chart_path,
            top_n=top_pareto_slices,
            metric_name=chart_metric_name,
        )

        context = self.build_report_context(
            incident_data=incident_data,
            detection_df=detection_df,
            slices=slices,
            localization=localization,
            provenance=provenance,
            action_items=action_items,
            executive_summary=executive_summary,
            business_impact_note=business_impact_note,
            timeseries_chart_path=ts_chart_path,
            pareto_chart_path=pareto_chart_path,
            z_threshold=chart_z,
        )

        self.render_markdown(
            context=context,
            output_path=md_path,
            timeseries_chart_relpath=ts_chart_path.name,
            pareto_chart_relpath=pareto_chart_path.name,
        )
        self.render_html(context=context, output_path=html_path)
        self.render_pdf(
            context=context,
            output_path=pdf_path,
            timeseries_chart_path=ts_chart_path,
            pareto_chart_path=pareto_chart_path,
        )

        return PostMortemArtifacts(
            slug=safe_slug,
            output_dir=resolved_dir,
            markdown_path=md_path,
            html_path=html_path,
            pdf_path=pdf_path,
            timeseries_chart_path=ts_chart_path,
            pareto_chart_path=pareto_chart_path,
            context=context,
        )
