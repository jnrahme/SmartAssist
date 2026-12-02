#!/usr/bin/env python3
"""
Session End Hook - Captures learnings when ending session.
Called by Claude Code during session end.
"""

import sys
import json
from datetime import datetime

from smartassist.boundary_packs import refresh_boundary_pack
from smartassist.config import get_storage_path
from smartassist.hook_errors import record_hook_error


def capture_session_learning():
    """Capture what was learned during this session"""
    try:
        storage_path = get_storage_path()

        # Load Thompson scores directly (avoid heavy imports)
        from smartassist.thompson_sampling import ThompsonSamplingModel
        thompson = ThompsonSamplingModel(str(storage_path))

        scores = thompson.get_all_reliabilities()
        weak = thompson.get_weak_categories(threshold=0.70)

        print("\n" + "=" * 60)
        print("SESSION LEARNING SUMMARY")
        print("=" * 60)

        print("\nCurrent Reliability by Category:")
        if scores:
            for cat, score in scores.items():
                status = "WEAK" if score < 0.70 else "OK"
                print(f"  {status} {cat}: {score:.1%}")
        else:
            print("  No data yet")

        if weak:
            print(f"\nWeak areas to focus on: {', '.join(weak)}")

        # Read feedback stats
        feedback_log = storage_path / "feedback_log.jsonl"
        total = 0
        if feedback_log.exists():
            with open(feedback_log, encoding="utf-8") as f:
                total = sum(1 for line in f if line.strip())
        print(f"\nTotal feedback events: {total}")

        print("\n" + "=" * 60)
        print("Give feedback during sessions to improve performance!")
        print("   Say: 'thumbs up for X' or 'thumbs down for Y'")
        print("=" * 60 + "\n")

        # Save session metadata
        session_data = {
            'timestamp': datetime.now().isoformat(),
            'scores': scores,
            'weak_categories': weak
        }

        session_log = storage_path / "session_log.jsonl"
        with open(session_log, 'a', encoding='utf-8') as f:
            f.write(json.dumps(session_data) + '\n')

        try:
            pack = refresh_boundary_pack(storage_path)
            promoted = len(pack.get("promoted_boundaries", []))
            recent = len(pack.get("recent_mistakes", []))
            print(
                f"\nUpdated boundary pack: {promoted} promoted rule(s), "
                f"{recent} recent lesson(s) carried forward"
            )
        except Exception as pack_exc:
            record_hook_error("session_end", "boundary_pack", pack_exc)
            print(f"Boundary pack refresh skipped: {pack_exc}")

        # Optional vector cache (ADR 0003); detached so quitting never waits on it
        from smartassist.config import spawn_background_job, vector_cache_enabled

        if vector_cache_enabled():
            print("\nUpdating vector cache with new learnings...")
            if spawn_background_job("smartassist.hooks.vectorize_learnings", lock_name="vectorize") is None:
                print("Vectorization skipped: could not start background job")

    except Exception as e:
        record_hook_error("session_end", "capture_session_learning", e)
        print(f"# RLHF Note: Could not capture session learning ({str(e)})")


def main():
    capture_session_learning()


if __name__ == "__main__":
    main()
    sys.exit(0)
