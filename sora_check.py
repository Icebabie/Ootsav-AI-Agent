# check_sora2_model.py
"""
Standalone check: is "sora2-video" a real, usable model on Higgsfield's
MCP server?

Doesn't touch your app's config, doesn't generate anything for real.
Just asks the server:
  1. does this model id exist at all (models_explore action="get")
  2. if not, is something "sora"-ish there under a different name
     (models_explore action="search")
  3. if it exists, would a generate_video call with this model actually
     be ACCEPTED — via get_cost=True, which validates + prices a job
     without starting generation

Run with:
    python check_sora2_model.py
"""

import asyncio
import json

from utils.higgsfield_mcp_client import _extract_result_data, higgsfield_mcp

MODEL_ID_TO_CHECK = "veo3_1"


async def main():
    print(f"Checking model id: {MODEL_ID_TO_CHECK!r}\n")

    # ---- Step 1: does this exact model id exist? ----
    print("=" * 60)
    print(f"Step 1: models_explore(action='get', model_id='{MODEL_ID_TO_CHECK}')")
    print("=" * 60)

    get_result = await higgsfield_mcp.call_tool(
        "models_explore", {"action": "get", "model_id": MODEL_ID_TO_CHECK}
    )
    get_data = _extract_result_data(get_result)
    print(json.dumps(get_data, indent=2)[:3000])
    print()

    model_exists = bool(get_data) and "raw_text" not in get_data and not get_data.get("error")

    if model_exists:
        print(f"✅ '{MODEL_ID_TO_CHECK}' appears to exist. Schema printed above.\n")
    else:
        print(f"❌ '{MODEL_ID_TO_CHECK}' was not found (or returned an error/empty response).\n")

    # ---- Step 2: search the catalog for anything "sora"-related ----
    print("=" * 60)
    print("Step 2: models_explore(action='search', query='veo', type='video')")
    print("=" * 60)

    search_result = await higgsfield_mcp.call_tool(
        "models_explore", {"action": "search", "query": "veo", "type": "video"}
    )
    search_data = _extract_result_data(search_result)
    print(json.dumps(search_data, indent=2)[:3000])
    print()

    if not search_data or "raw_text" in search_data:
        print("No structured search results — see raw output above.\n")

    # ---- Step 3: if it exists, try a dry-run (get_cost=True) ----
    if model_exists:
        print("=" * 60)
        print("Step 3: dry-run generate_video with get_cost=True")
        print("=" * 60)
        print("This validates + prices the request WITHOUT starting a real")
        print("generation job (no video will actually be produced).\n")

        params = {
            "model": MODEL_ID_TO_CHECK,
            "prompt": "test prompt, just checking model acceptance",
            "duration": 8,
            "get_cost": True,
        }

        try:
            dry_run_result = await higgsfield_mcp.call_tool(
                "generate_video", {"params": params}
            )
            dry_run_data = _extract_result_data(dry_run_result)
            print(json.dumps(dry_run_data, indent=2)[:3000])
            print()

            if dry_run_data.get("error") or "raw_text" in dry_run_data:
                print(f"❌ Request was REJECTED. See details above.")
            else:
                print(f"✅ Request was ACCEPTED (validated + priced, nothing generated).")

        except Exception as e:
            print(f"❌ Request was REJECTED — call raised an exception:\n{e}")
    else:
        print("Skipping Step 3 (dry-run) since the model wasn't found in Step 1.")

    print("\nDone.")


if __name__ == "__main__":
    asyncio.run(main())