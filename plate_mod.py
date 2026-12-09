
"""Inject plates.json into CPM1 account (sync, uses cpm1_core.nuker)."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent
DEFAULT_PLATES = ROOT / "plates.json"


def normalize_plate(p: dict) -> dict:
    if not isinstance(p, dict):
        return {"plateId": 0, "frontCarId": 0, "rearCarId": 0, "vinyls": []}
    vinyls = []
    for v in p.get("vinyls") or []:
        if not isinstance(v, dict):
            continue
        vinyls.append({
            "vectors": v.get("vectors") or [],
            "v": v.get("v") or [],
            "floats": v.get("floats") or [],
            "text": str(v.get("text") or ""),
        })
    return {
        "plateId": int(p.get("plateId") or 0),
        "frontCarId": int(p.get("frontCarId") or 0),
        "rearCarId": int(p.get("rearCarId") or 0),
        "vinyls": vinyls,
    }


def load_plates(path: Path = None) -> Dict[str, Any]:
    path = path or DEFAULT_PLATES
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"allPlates": [normalize_plate(p) for p in data]}
    if isinstance(data, dict) and "allPlates" in data:
        return {"allPlates": [normalize_plate(p) for p in data["allPlates"]]}
    return {"allPlates": []}


def _plate_ids(data: Any) -> set[int]:
    """Return valid plate IDs from a decoded platesData value."""
    if isinstance(data, dict):
        rows = data.get("allPlates") or []
    elif isinstance(data, list):
        rows = data
    else:
        rows = []
    result: set[int] = set()
    for row in rows:
        if isinstance(row, dict):
            try:
                plate_id = int(row.get("plateId"))
                if plate_id > 0:
                    result.add(plate_id)
            except (TypeError, ValueError):
                continue
    return result


def inject_plates(email: str, password: str, merge: bool = True, plates_path: Path = None) -> Dict[str, Any]:
    """Inject plates and only report success after a fresh server read-back.

    ``submitted`` is the number of plates read from plates.json; ``saved`` is
    the number in the payload accepted by the save endpoint; ``verified`` is
    the number of expected IDs present after a forced account reload.
    """
    from cpm1_core import nuker

    try:
        plates_data = load_plates(plates_path)
    except Exception as exc:
        return {"ok": False, "stage": "load", "message": f"Could not load plates.json: {exc}"}

    incoming = plates_data.get("allPlates") or []
    submitted_ids = _plate_ids(incoming)
    if not incoming or not submitted_ids:
        return {"ok": False, "stage": "load", "submitted": len(incoming), "saved": 0, "verified": 0,
                "message": "No valid plates were found in plates.json."}

    try:
        lr = nuker.login(email, password)
    except Exception as exc:
        return {"ok": False, "stage": "login", "submitted": len(incoming), "saved": 0, "verified": 0,
                "message": f"CPM1 login failed or timed out: {exc}"}
    if not lr or not lr.get("ok"):
        return {"ok": False, "stage": "login", "submitted": len(incoming), "saved": 0, "verified": 0,
                "message": (lr or {}).get("message", "CPM1 login failed.")}

    # Use a stable per-account cache key so forced reloads read the same token
    # and record namespace without disturbing any Telegram user's live session.
    import hashlib
    uid = int(hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:12], 16)
    try:
        nuker.save_token(uid, lr["auth"], email, password, lr.get("refresh_token", ""), lr.get("firebase_uid", ""))
        if not nuker.load(uid, force=True):
            return {"ok": False, "stage": "initial_read", "submitted": len(incoming), "saved": 0, "verified": 0,
                    "message": "Could not load the CPM1 account before injection."}
        record = nuker.get_record(uid, email) or {}
        current = record.get("platesData") if isinstance(record.get("platesData"), dict) else {"allPlates": []}
        if merge:
            by_id = {}
            for plate in current.get("allPlates") or []:
                if isinstance(plate, dict):
                    try:
                        by_id[int(plate.get("plateId") or 0)] = normalize_plate(plate)
                    except (TypeError, ValueError):
                        continue
            for plate in incoming:
                by_id[int(plate["plateId"])] = plate
            final = {"allPlates": list(by_id.values())}
        else:
            final = {"allPlates": incoming}

        expected_ids = _plate_ids(final)
        if not expected_ids:
            return {"ok": False, "stage": "prepare", "submitted": len(incoming), "saved": 0, "verified": 0,
                    "message": "No valid plate IDs were available to save."}

        try:
            save_result = nuker._modify(uid, {"platesData": final}, force_fields={"platesData"})
        except Exception as exc:
            return {"ok": False, "stage": "save", "submitted": len(incoming), "saved": 0, "verified": 0,
                    "expected": len(expected_ids), "message": f"Plate save failed or timed out: {exc}"}

        if not save_result or not save_result.get("ok"):
            return {"ok": False, "stage": "save", "submitted": len(incoming), "saved": 0, "verified": 0,
                    "expected": len(expected_ids), "message": (save_result or {}).get("message", "Server rejected the plate save."),
                    "save_response": save_result}

        # Do not trust the locally cached record updated by _save. Force a fresh
        # fetch from the CPM1 server, then inspect the decoded response.
        try:
            if not nuker.load(uid, force=True):
                return {"ok": False, "stage": "verification", "submitted": len(incoming),
                        "saved": len(expected_ids), "verified": 0, "expected": len(expected_ids),
                        "message": "The save endpoint accepted the request, but the account could not be reloaded. Verification failed."}
            reloaded = nuker.get_record(uid, email) or {}
            readback_ids = _plate_ids(reloaded.get("platesData"))
        except Exception as exc:
            return {"ok": False, "stage": "verification", "submitted": len(incoming),
                    "saved": len(expected_ids), "verified": 0, "expected": len(expected_ids),
                    "message": f"The save endpoint accepted the request, but read-back verification failed: {exc}"}

        verified_ids = expected_ids.intersection(readback_ids)
        missing_ids = sorted(expected_ids - readback_ids)
        verified = len(verified_ids)
        result = {
            "ok": not missing_ids,
            "stage": "verified" if not missing_ids else "verification",
            "submitted": len(incoming),
            "saved": len(expected_ids),
            "verified": verified,
            "expected": len(expected_ids),
            "missing_plate_ids": missing_ids[:100],
            "total_on_account": len(readback_ids),
            "message": (f"Verified {verified}/{len(expected_ids)} expected plates after reloading the account."
                        if not missing_ids else
                        f"Verification incomplete: {verified}/{len(expected_ids)} expected plates were found after reloading."),
        }
        if not missing_ids:
            result["message"] = (f"VERIFIED — {verified}/{len(expected_ids)} expected plates confirmed after server read-back. "
                                 f"Submitted: {len(incoming)} · Saved payload: {len(expected_ids)}.")
        return result
    except Exception as exc:
        return {"ok": False, "stage": "error", "submitted": len(incoming), "saved": 0, "verified": 0,
                "message": f"Plate injection failed: {exc}"}
