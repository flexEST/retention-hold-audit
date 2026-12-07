"""Offline review of a synthetic archive inventory; never deletes data."""
import argparse
from datetime import date, timedelta
from fnmatch import fnmatchcase
import json
from pathlib import Path
import re
import sys


def iso(value, context):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError(f"{context}: expected YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as err:
        raise ValueError(f"{context}: invalid calendar date {value}") from err


def keys(obj, required, optional, context):
    if not isinstance(obj, dict):
        raise ValueError(f"{context}: expected an object")
    missing, extra = set(required) - obj.keys(), obj.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(f"{context}: missing {sorted(missing)}, unexpected {sorted(extra)}")


def nonempty(value, context):
    if not isinstance(value, str) or not value.strip() or len(value) > 1024:
        raise ValueError(f"{context}: expected non-empty text of at most 1024 characters")
    return value


def records(value, field):
    if not isinstance(value, list):
        raise ValueError(f"{field}: expected an array")
    seen = set()
    for i, obj in enumerate(value):
        ctx = f"{field}[{i}]"
        if not isinstance(obj, dict):
            raise ValueError(f"{ctx}: expected an object")
        identifier = nonempty(obj.get("id"), f"{ctx}.id")
        if identifier in seen:
            raise ValueError(f"{ctx}: duplicate id {identifier}")
        seen.add(identifier)
        yield obj, ctx


def scope(obj, ctx):
    return (nonempty(obj["bucket"], f"{ctx}.bucket"), nonempty(obj["key"], f"{ctx}.key"))


def matches(patterns, pair):
    return all(fnmatchcase(text, pattern) for pattern, text in zip(patterns, pair))


def audit(config, as_of):
    """Return a stable JSON-serializable audit for the specified date."""
    keys(config, ("rules", "holds", "objects"), (), "inventory")
    rules = []
    for obj, ctx in records(config["rules"], "rules"):
        keys(obj, ("id", "bucket", "key", "days"), (), ctx)
        days = obj["days"]
        if type(days) is not int or not 0 <= days <= 365250:
            raise ValueError(f"{ctx}.days: expected integer 0 through 365250")
        rules.append((obj["id"], scope(obj, ctx), days))
    holds = []
    for obj, ctx in records(config["holds"], "holds"):
        keys(obj, ("id", "bucket", "key", "start"), ("released",), ctx)
        start = iso(obj["start"], f"{ctx}.start")
        released = iso(obj["released"], f"{ctx}.released") if "released" in obj else None
        if released is not None and released <= start:
            raise ValueError(f"{ctx}.released: must be later than start")
        if start <= as_of and (released is None or as_of < released):
            holds.append((obj["id"], scope(obj, ctx)))
        else:
            scope(obj, ctx)  # Validate inactive rules too.
    counts = {status: 0 for status in ("future", "held", "uncovered", "retain", "eligible_for_review")}
    output = []
    for obj, ctx in records(config["objects"], "objects"):
        keys(obj, ("id", "bucket", "key", "created"), (), ctx)
        pair = scope(obj, ctx)
        created = iso(obj["created"], f"{ctx}.created")
        deadlines = []
        active_ids = []
        if created <= as_of:
            for rule_id, pattern, days in rules:
                if matches(pattern, pair):
                    try:
                        deadlines.append((rule_id, created + timedelta(days=days)))
                    except OverflowError as err:
                        raise ValueError(f"{ctx}: date overflow from rule {rule_id}") from err
            active_ids = sorted(hold_id for hold_id, pattern in holds if matches(pattern, pair))
        final = max((deadline for _, deadline in deadlines), default=None)
        if created > as_of:
            status = "future"
        elif active_ids:
            status = "held"
        elif final is None:
            status = "uncovered"
        elif as_of < final:
            status = "retain"
        else:
            status = "eligible_for_review"
        counts[status] += 1
        output.append({
            "id": obj["id"], "bucket": pair[0], "key": pair[1], "status": status,
            "policy_review_date": final.isoformat() if final else None,
            "matched_rules": [{"id": key, "review_date": val.isoformat()}
                              for key, val in sorted(deadlines)],
            "active_holds": active_ids,
        })
    return {"as_of": as_of.isoformat(), "counts": counts,
            "objects": sorted(output, key=lambda item: item["id"])}


def unique_json_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON property {key}")
        out[key] = value
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path, help="local JSON inventory and policies")
    parser.add_argument("--as-of", required=True, metavar="YYYY-MM-DD")
    parser.add_argument("--fail-uncovered", action="store_true",
                        help="exit 1 if any existing, non-held objects have no matching rule")
    args = parser.parse_args(argv)
    try:
        as_of = iso(args.as_of, "--as-of")
        config = json.loads(args.inventory.read_text(encoding="utf-8"),
                            object_pairs_hook=unique_json_keys)
        report = audit(config, as_of)
    except (OSError, ValueError, RecursionError) as err:
        parser.exit(2, f"error: {err}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if args.fail_uncovered and report["counts"]["uncovered"] else 0


if __name__ == "__main__":
    sys.exit(main())
