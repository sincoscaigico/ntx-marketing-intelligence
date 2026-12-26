"""CLI script to train, evaluate, and persist production ML v2 models and metadata.

Preserves legacy v1 artifacts and processed CSV untouched.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.ml_service import (  # noqa: E402
    ARTIFACT_DIR,
    compute_file_sha256,
    load_ml_bundle,
    train_and_save_production_models,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ARTIFACT_DIR,
        help="Target directory for v2 artifact and metadata",
    )
    parser.add_argument(
        "--allow-overwrite",
        action="store_true",
        help="Allow overwriting existing v2 artifact files in output-dir (never v1)",
    )
    args = parser.parse_args(argv)

    metadata = train_and_save_production_models(
        artifact_dir=args.output_dir,
        allow_overwrite=args.allow_overwrite,
        persist_pipeline_outputs=False,
    )
    bundle_file = args.output_dir / metadata["artifact_filename"]
    metadata_file = args.output_dir / "model_metadata_v2.json"

    actual_sha256 = compute_file_sha256(bundle_file)
    # Verify round-trip load with strict integrity verification
    load_ml_bundle(bundle_path=bundle_file, metadata_path=metadata_file, use_cache=False)

    print("=" * 80)
    print("PRODUCTION ML v2 TRAINING, INTERNAL VALIDATION & INTEGRITY CHECK COMPLETE")
    print("=" * 80)
    print(f"Model Version:         {metadata['model_version']}")
    print(f"Trained At:            {metadata['trained_at']}")
    print(f"Artifact Filename:     {metadata['artifact_filename']}")
    print(f"Metadata SHA256:       {metadata['artifact_sha256']}")
    print(f"Actual File SHA256:    {actual_sha256}")
    print(f"SHA256 Match Verified: {actual_sha256 == metadata['artifact_sha256']}")
    print(f"Validation Protocol:   {metadata['validation_protocol']['primary_split']}")
    for task_name, info in metadata["selected_models"].items():
        print(
            f"  - {task_name}: selected={info['algorithm']} | "
            f"inner_val={info['internal_validation_metrics']} | "
            f"holdout={info['holdout_metrics']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
