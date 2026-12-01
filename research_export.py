"""Read-only, versioned capital research contract. No network/production changes.

The consumer must freeze the actual ingest time and the checked-out Git SHA.
Date-vintage history is exploratory unless availability was genuinely recorded.
"""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import re
import sys

SCHEMA = "GCR_CAPITAL_EVIDENCE_V1"


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Timezone required")
    return dt


def read(path):
    item = json.loads(path.read_text())
    if not isinstance(item, dict):
        raise ValueError(f"Object required: {path.name}")
    return item


def digest(item):
    return hashlib.sha256(json.dumps(item, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def export(root, source_sha, now=None):
    if not re.fullmatch(r"[a-f0-9]{40}", source_sha):
        raise ValueError("Immutable Git SHA required")
    root = Path(root) / "history"
    now = now or datetime.now(timezone.utc)
    result = {"schema": SCHEMA, "source_sha": source_sha, "exported_at": now.isoformat(),
              "sources": {}, "unavailable": {}}

    def add(name, path, clock):
        try:
            item = read(path)
            seen = clock(item)
            if seen > now:
                raise ValueError("Future source")
            result["sources"][name] = {"observed_at": seen.isoformat(),
                                       "path": str(path.relative_to(root)),
                                       "sha256": digest(item), "data": item}
        except (OSError, ValueError, KeyError, TypeError) as exc:
            result["unavailable"][name] = type(exc).__name__

    add("rotation", root / "rotation/latest.json", lambda x: stamp(x["seen_at"]))
    macro = sorted(p for p in root.glob("*.json") if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", p.name))
    if macro:
        add("macro", macro[-1], lambda x: stamp(x["as_of"]))
    else:
        result["unavailable"]["macro"] = "NO_OBSERVATION"
    # Timestamped immutable native reports, never a reconstructed vintage.
    native = root / "native_research"
    for name, folder in (("native", "native_inputs"), ("adaptive", "observations")):
        files = sorted((native / folder).glob("*.json"))
        if files:
            def clock(item, file=files[-1], name=name):
                if name == "adaptive":
                    return stamp(item["seen_at"])
                return datetime.strptime(file.name.split("-")[0], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            add(name, files[-1], clock)
        else:
            result["unavailable"][name] = "NO_OBSERVATION"
    return result


if __name__ == "__main__":
    print(json.dumps(export(Path(__file__).parent, sys.argv[1]), ensure_ascii=False, allow_nan=False))
