"""CLI entrypoint for end-to-end KPI Anomaly Investigator runs."""
from __future__ import annotations

import argparse
from dataclasses import asdict, is_dataclass
import json
import logging
import math
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Sequence

from .config import config
from .investigation import DrillDownEngine
from .orchestration import IncidentCoordinator
from .reporting import PostMortemGenerator

_SEASONAL_CHOICES = ("add", "mul", "additive", "multiplicative")


def _parse_csv_tokens(values: Optional[Sequence[str]]) -> Optional[List[str]]:
    if not values:
        return None
    tokens: List[str] = []
    for item in values:
        for part in item.split(","):
            cleaned = part.strip()
            if cleaned:
                tokens.append(cleaned)
    return tokens


def _to_json_safe(obj: Any) -> Any:
    if is_dataclass(obj) and not isinstance(obj, type):
        return _to_json_safe(asdict(obj))
    if isinstance(obj, Path):
        return str(obj)
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_json_safe(v) for v in obj]
    return obj


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.main",
        description="Run end-to-end KPI anomaly detection, dimensional drill-down, and post-mortem reporting.",
    )
    parser.add_argument(
        "--metric",
        required=True,
        help="Target metric_id in kpi_stream (e.g., web_request_volume, financial_trade_volume).",
    )
    parser.add_argument(
        "--db-path",
        default=config.db_path,
        help=f"Path to SQLite KPI database (default: {config.db_path}).",
    )
    parser.add_argument(
        "--output-dir",
        default="reports",
        help="Directory where post-mortem reports and charts are written (default: reports).",
    )
    parser.add_argument(
        "--formats",
        action="append",
        default=None,
        help="Report formats as comma-separated values or repeated flags: md, html, pdf (default: md,html,pdf).",
    )
    parser.add_argument(
        "--z-threshold",
        type=float,
        default=config.detection.z_threshold,
        help=f"Z-score anomaly threshold > 0 (default: {config.detection.z_threshold}).",
    )
    parser.add_argument(
        "--seasonal",
        default="add",
        choices=_SEASONAL_CHOICES,
        help="Holt-Winters seasonality mode: add or mul (default: add).",
    )
    parser.add_argument(
        "--dimensions",
        action="append",
        default=None,
        help="Allowlisted drill-down dimensions (comma-separated or repeated). Auto-detected if omitted.",
    )
    parser.add_argument(
        "--min-sample-size",
        type=int,
        default=None,
        help=f"Minimum sample size floor >= 100 (default: {config.detection.min_sample_size}).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=10,
        help="Maximum ranked dimensional slices to include (default: 10).",
    )
    parser.add_argument(
        "--slug",
        default=None,
        help="Optional safe report filename slug.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON summary to stdout.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable structured INFO/DEBUG logging to stderr.",
    )
    return parser


def _validate_cli_args(args: argparse.Namespace) -> Dict[str, Any]:
    metric_id = DrillDownEngine.validate_metric_id(args.metric)

    db_raw = str(args.db_path or "")
    if not db_raw.strip() or "\x00" in db_raw:
        raise ValueError("Invalid --db-path value.")
    if not db_raw.startswith("file:") and not Path(db_raw).is_file():
        raise FileNotFoundError(f"Database file not found: {db_raw}")

    out_raw = str(args.output_dir or "")
    if not out_raw.strip() or "\x00" in out_raw:
        raise ValueError("Invalid --output-dir value.")
    if ".." in Path(out_raw).parts:
        raise ValueError("Path traversal ('..') is not allowed in --output-dir.")
    output_dir = Path(out_raw).resolve()

    if args.slug is not None:
        PostMortemGenerator.sanitize_slug(args.slug)

    if not math.isfinite(args.z_threshold) or args.z_threshold <= 0:
        raise ValueError(f"--z-threshold must be a finite number > 0, got {args.z_threshold!r}.")

    if args.top_k < 1:
        raise ValueError(f"--top-k must be >= 1, got {args.top_k!r}.")

    if args.min_sample_size is not None:
        DrillDownEngine._validate_min_sample_size(args.min_sample_size)

    raw_formats = _parse_csv_tokens(args.formats)
    if args.formats is not None and not raw_formats:
        raise ValueError("--formats cannot be empty.")
    formats = IncidentCoordinator.normalize_formats(raw_formats)

    dimensions = _parse_csv_tokens(args.dimensions)
    if args.dimensions is not None and not dimensions:
        raise ValueError("--dimensions cannot be empty.")
    if dimensions is not None:
        allowlist = frozenset(config.investigation.allowed_dimensions)
        for dim in dimensions:
            if dim not in allowlist:
                raise ValueError(
                    f"Unsupported dimension '{dim}'. Allowed: {sorted(allowlist)}"
                )

    return {
        "metric_id": metric_id,
        "db_path": db_raw,
        "output_dir": output_dir,
        "formats": formats,
        "z_threshold": float(args.z_threshold),
        "seasonal": args.seasonal,
        "dimensions": dimensions,
        "min_sample_size": args.min_sample_size,
        "top_k": int(args.top_k),
        "slug": args.slug,
    }


def _emit_error(message: str, as_json: bool) -> None:
    if as_json:
        print(json.dumps({"status": "ERROR", "error": message}), file=sys.stderr)
    else:
        print(f"Error: {message}", file=sys.stderr)


def _format_human_summary(result: Dict[str, Any]) -> str:
    lines = [
        f"Status: {result['status']}",
        f"Metric: {result['metric_name']} ({result['metric_id']})",
        f"Observations: {result['observations']} | Anomalies: {result['anomaly_count']}",
        f"Duration: {result['duration_seconds']:.3f}s",
    ]
    peak = result.get("peak_event")
    if peak is not None:
        lines.append(
            f"Peak Anomaly: {peak.timestamp} | Severity={peak.severity} | "
            f"Z={peak.z_score:+.2f} | Actual={peak.actual_value:.2f} vs Expected={peak.expected_value:.2f}"
        )
    slices = result.get("slices") or []
    if slices:
        top = slices[0]
        lines.append(
            f"Top Root Cause: {top.dimension_name}={top.dimension_value} "
            f"({top.variance_contribution_score * 100:.1f}% variance share, volume={top.volume})"
        )
    artifacts = result.get("artifacts") or {}
    if artifacts:
        lines.append("Artifacts:")
        for key, path_str in artifacts.items():
            lines.append(f"  - {key}: {path_str}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        stream=sys.stderr,
    )

    try:
        validated = _validate_cli_args(args)
    except (ValueError, FileNotFoundError) as exc:
        _emit_error(str(exc), as_json=bool(args.json))
        return 2

    try:
        coordinator = IncidentCoordinator(
            db_path=validated["db_path"],
            output_dir=validated["output_dir"],
        )
        result = coordinator.investigate_metric(
            metric_id=validated["metric_id"],
            db_path=validated["db_path"],
            output_dir=validated["output_dir"],
            formats=validated["formats"],
            z_threshold=validated["z_threshold"],
            seasonal=validated["seasonal"],
            dimensions=validated["dimensions"],
            top_k=validated["top_k"],
            min_sample_size=validated["min_sample_size"],
            slug=validated["slug"],
        )
    except ValueError as exc:
        _emit_error(str(exc), as_json=bool(args.json))
        return 2
    except Exception as exc:
        _emit_error(f"Investigation failed: {exc}", as_json=bool(args.json))
        return 1

    if args.json:
        print(json.dumps(_to_json_safe(result), indent=2))
    else:
        print(_format_human_summary(result))

    return 0


if __name__ == "__main__":
    sys.exit(main())
