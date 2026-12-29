"""What no rule may do, whatever it is about."""

from __future__ import annotations

import copy
import importlib
import json
import re
from pathlib import Path
from typing import Any

from guardrails.exports import EXPORTS, as_text, with_plain_tags

# Components that Adobe supplies, with the names that Adobe gave them.
BUILT_IN = {
    "aa": {
        "dimensions": [
            ("variables/page", "Page"),
            ("variables/pageeventvar2", "Exit Link"),
            ("variables/clickmappage", "Activity Map Page"),
            ("variables/daterangeday", "Day"),
            ("variables/browser", "Browser"),
            ("variables/mobilebrowser", "Browser"),
            ("variables/product", "Product"),
            ("variables/marketingchannel", "Marketing Channel"),
        ],
        "metrics": [
            ("metrics/visits", "Visits"),
            ("metrics/pageviews", "Page Views"),
            ("metrics/product", "Product"),
            ("metrics/page", "Page"),
            ("metrics/marketingchannel", "Marketing Channel"),
        ],
    },
    "cja": {
        "dimensions": [
            ("variables/adobe_event_depth", "Event Depth"),
            ("variables/adobe_sessionstarts", "Session Starts"),
            ("variables/daterangeday", "Day"),
            ("variables/daterangeweek", "Week"),
            ("variables/timepartdayofweek", "Day of Week"),
        ],
        "metrics": [
            ("metrics/adobe_sessionends", "Session Ends"),
            ("metrics/adobe_timespent", "Time Spent"),
            # Their IDs do not start with "adobe_", and every data view has them.
            ("metrics/visits", "Sessions"),
            ("metrics/visitors", "People"),
            ("metrics/occurrences", "Events"),
        ],
    },
}
# References to these are right although no export lists them.
UNLISTED = {
    "cja": [
        "metrics/occurrences",
        "metrics/visits",
        "metrics/visitors",
        "metrics/adobe_sessionstarts",
        "dimensions/daterangemonth",
    ],
    "aa": [],
}


# Problems that are known and not yet decided, because a fix changes grades.
_CASING = (
    "the names that Adobe chose count towards the casing share, and the threshold was set with them"
)
UNDECIDED = {
    "aa strict NAME-003 fires because of built-in components": _CASING,
    "cja strict NAME-003 fires because of built-in components": _CASING,
}


def _rubric(pack: str) -> Any:
    rubrics = importlib.import_module("sdr_grader.rules.rubric")
    return rubrics.load_rubric(Path(rubrics.__file__).parent / "packs" / pack)


def _findings(platform: str, export: Any, pack: str) -> dict[str, Any]:
    export = with_plain_tags(copy.deepcopy(export))
    adapter = importlib.import_module(f"sdr_grader.adapters.{platform}")
    grade = importlib.import_module("sdr_grader.core.grader").grade
    report = grade(adapter.adapt(export, source="guard"), _rubric(pack))
    return {finding.id: finding for finding in report.findings}


def _text(finding: Any) -> str:
    to_dict = importlib.import_module("sdr_grader.render.json_output")
    encode = getattr(to_dict, "_encode", None) or getattr(to_dict, "_to_jsonable", None)
    return json.dumps(encode(finding) if encode else str(finding), default=str)


def packs() -> list[str]:
    source = Path(importlib.import_module("sdr_grader.rules.rubric").__file__).parent / "packs"
    return sorted(path.parent.name for path in source.glob("*/_meta.yaml"))


# How a customer may write names. Each has a word for which Adobe says another one,
# e.g., "visit" for "Sessions" and "screen" for "Page".
CUSTOMER_NAMES = {
    "Title Case": ("Team Visit", "Team Screen", "Team Sku", "Team Delta"),
    "snake_case": ("team_visit", "team_screen", "team_sku", "team_delta"),
}


def built_ins(platform: str) -> list[str]:
    """No rule judges a component, or its name, that Adobe chose."""
    found = [one for style in CUSTOMER_NAMES for one in _built_ins(platform, style)]
    settled = [
        f"no longer a problem: {p}" for p in UNDECIDED if p[:3] == platform[:3] and p not in found
    ]
    return [problem for problem in found if problem not in UNDECIDED] + settled


def _customer_names(platform: str, family: str, style: str) -> list[str]:
    names = CUSTOMER_NAMES[style]
    joiner = names[0][len("team")]
    count = max(len(BUILT_IN[platform][family]), len(names))
    return [*names, *(f"{names[-1]}{joiner}{number}" for number in range(count - len(names)))]


def _built_ins(platform: str, style: str) -> list[str]:
    found = []
    # No text and no owner: all that a rule could complain about.
    export = EXPORTS[platform]()
    slots = {
        "aa": {"dimensions": "variables/evar", "metrics": "metrics/event"},
        "cja": {"dimensions": "variables/team_", "metrics": "metrics/team_"},
    }
    for family, prefix in slots[platform].items():
        export[family] = [row for row in export[family] if "df_" in row["id"]] + [
            {**export[family][0], "id": f"{prefix}{number}", "name": name}
            # As many as the built-in ones, so that a share of names cannot hide those.
            for number, name in enumerate(_customer_names(platform, family, style), start=1)
        ]
    crowded = copy.deepcopy(export)
    for family, rows in BUILT_IN[platform].items():
        crowded[family] += [{**export[family][0], "id": id_, "name": name} for id_, name in rows]
    referring = copy.deepcopy(export)
    records = referring["segments"] if platform == "aa" else referring["segments"]["segments"]
    for place in UNLISTED[platform]:
        if platform == "cja":
            kind = "metric_references" if place.startswith("metrics") else "dimension_references"
            records[0][kind] = [*records[0][kind], place]
            referring["derived_fields"]["fields"][0]["component_references"].append(place)
    for pack in packs():
        plain = _findings(platform, export, pack)
        for label, changed in (("components", crowded), ("references", referring)):
            for rule, finding in _findings(platform, changed, pack).items():
                if rule not in plain:
                    found.append(f"{platform} {pack} {rule} fires because of built-in {label}")
                    continue
                names = [id_ for rows in BUILT_IN[platform].values() for id_, _ in rows]
                listed = [n for n in (*names, *UNLISTED[platform]) if f'"{n}"' in _text(finding)]
                if listed and f'"{listed[0]}"' not in _text(plain[rule]):
                    found.append(f"{platform} {pack} {rule} lists the built-in {listed[0]}")
    return found


def separators() -> list[str]:
    """A name means the same with spaces, underscores and hyphens."""
    words = [
        "bounce rate",
        "region old",
        "old region",
        "conversion rate",
        "legacy page",
        "deprecated campaign",
        "exit percent",
        "do not use",
    ]
    found = []
    for platform in EXPORTS:
        for phrase in words:
            fired = {}
            for joiner in (" ", "_", "-"):
                export = EXPORTS[platform]()
                name = phrase.replace(" ", joiner)
                export["metrics"].append(
                    {**export["metrics"][0], "id": "metrics/new", "name": name, "type": "int"}
                )
                fired[joiner] = {
                    rule
                    for rule in _findings(platform, export, "strict")
                    if not rule.startswith("NAME")
                }
            for joiner in ("_", "-"):
                if fired[joiner] != fired[" "]:
                    odd = sorted(fired[joiner] ^ fired[" "])
                    found.append(f"{platform} {phrase!r} with {joiner!r}: {odd} differ")
    return found


# Names that say that a component is no longer for use, and names that do not.
RETIRED = (
    "Account Name (old)",
    "Old Order Status",
    "Region_Old",
    "Legacy Page",
    "page-deprecated",
    "Orders do not use",
    "DO_NOT_USE Orders",
    "deleteme orders",
)
IN_USE = (
    "Order Total",
    "Temperature",
    "Holdovers",
    "Generation",
    "Threshold Met",
    "Bold Header",
    "Gold Member",
    "Household",
    "Templates Viewed",
    "Moderate Users",
    "Unused Credits",
)


def marker_words() -> list[str]:
    """A marker counts as a whole word, wherever it stands in a name."""
    found = []
    for platform in EXPORTS:
        for name in (*RETIRED, *IN_USE):
            export = EXPORTS[platform]()
            # The formula of the export reads its first metric, so that one is in use.
            export["metrics"][0].update(name=name, type="int")
            if platform == "cja":
                records = export["calculated_metrics"]["metrics"]
                records[0]["metric_references"] = [export["metrics"][0]["id"]]
            fired = "SCH-005" in _findings(platform, export, "strict")
            if fired != (name in RETIRED):
                verb = "is" if fired else "is not"
                found.append(f"{platform} the name {name!r} {verb} taken for a retired one")
    return found


def ids_are_no_names() -> list[str]:
    """A rule about words in names does not read the ID, which a customer cannot change."""
    found = []
    for platform in EXPORTS:
        prefix = "metrics/event" if platform == "aa" else "metrics/"
        fired = {}
        for word in ("plain", "session", "visit", "user", "visitor", "revenue", "sales", "order"):
            export = EXPORTS[platform]()
            for number, name in enumerate(("Visit Count", "User Count", "Revenue Total"), start=1):
                id_ = f"{prefix}{number}" if platform == "aa" else f"{prefix}{word}.{number}"
                export["metrics"].append({**export["metrics"][0], "id": id_, "name": name})
            for rule in _findings(platform, export, "strict"):
                fired.setdefault(rule, set()).add(word)
        for rule, words in fired.items():
            if rule == "NAME-004" and "plain" not in words:
                found.append(f"{platform} {rule} fires because of an ID with {sorted(words)}")
    return found


def derived_kinds() -> list[str]:
    """A derived field shares a name only with components of its own kind."""
    found = []
    for derived in ("Metric", "Dimension"):
        for family, kind in (("metrics", "Metric"), ("dimensions", "Dimension")):
            export = EXPORTS["cja"]()
            prefix = "metrics" if derived == "Metric" else "variables"
            row = export["derived_fields"]["fields"][0]
            row.update(
                component_id=f"{prefix}/df_9", component_name="Shared Name", component_type=derived
            )
            export[family][0]["name"] = "Shared Name"
            fired = "SCH-001" in _findings("cja", export, "strict")
            if fired != (derived == kind):
                verb = "is" if fired else "is not"
                found.append(f"a derived {derived} {verb} compared with the {family}")
    return found


def one_word_names() -> list[str]:
    """A name of one word shows no separator, so it breaks no style that it fits."""
    found = []
    styles = {
        "Title Case": (["Page Name", "Order Total", "Cart Value", "User Type"], ["Page", "Sku"]),
        "snake_case": (["page_name", "order_total", "cart_value", "user_type"], ["page", "sku"]),
        "PascalCase": (["PageName", "OrderTotal", "CartValue", "UserType"], ["Page", "Sku"]),
        "camelCase": (["pageName", "orderTotal", "cartValue", "userType"], ["page", "sku"]),
    }
    for platform in EXPORTS:
        for style, (names, words) in styles.items():
            fired = []
            for chosen in (names, names + words * 3):
                export = EXPORTS[platform]()
                for family, prefix in (
                    ("dimensions", "variables/evar"),
                    ("metrics", "metrics/event"),
                ):
                    export[family] = [
                        {**export[family][0], "id": f"{prefix}{number}", "name": name}
                        for number, name in enumerate(chosen, start=1)
                    ]
                rules = _findings(platform, export, "strict")
                fired.append({rule for rule in rules if rule == "NAME-003"})
            if fired[1] - fired[0]:
                found.append(f"{platform}: one word breaks {style}: {sorted(fired[1] - fired[0])}")
    return found


def documented_models() -> list[str]:
    """A description that names the attribution model documents it, in plain words."""
    found = []
    for model in ("lastTouch", "firstTouch", "linear", "participation", "timeDecay", "instance"):
        words = re.sub(r"([A-Z])", r" \1", model).lower()
        for text in (words, words.replace(" ", "-"), words.title()):
            export = EXPORTS["cja"]()
            setting = {"enabled": True, "attributionModel": {"func": f"allocation-{model}"}}
            export["metrics"][0].update(
                attributionSetting=json.dumps(setting), description=f"Orders, {text}."
            )
            if "ATTR-004" in _findings("cja", export, "strict"):
                found.append(f"the description {text!r} does not document {model}")
    return found


def missing_inventories() -> list[str]:
    """What an export lacks is no fault of the implementation, and no merit either."""
    adapter = importlib.import_module("sdr_grader.adapters.cja")
    grade = importlib.import_module("sdr_grader.core.grader").grade
    found = []
    keys = {"derived_fields": "fields", "calculated_metrics": "metrics", "segments": "segments"}
    gone = {
        "failed": lambda key: {
            key: [{"Status": "Inventory unavailable", "Data View ID": "dv_1", "Note": "HTTP 500"}]
        },
        "not requested": lambda key: {},
    }
    for pack in ("strict", "ai-readiness"):
        if pack not in packs():
            continue
        full = _findings("cja", EXPORTS["cja"](), pack)
        for family, key in keys.items():
            for label, section in gone.items():
                export = EXPORTS["cja"]()
                export[family] = section(key)
                where = f"{pack} without {family} ({label})"
                try:
                    report = grade(adapter.adapt(export, source="guard"), _rubric(pack))
                except Exception as exc:
                    found.append(f"{where}: {type(exc).__name__}")
                    continue
                extra = sorted({f.id for f in report.findings} - set(full))
                if extra:
                    found.append(f"{where}: {extra} fire")
                skipped = " ".join(str(entry) for entry in report.methodology.skipped)
                if pack == "strict" and family.replace("_", " ").removesuffix("s") not in skipped:
                    found.append(f"{where}: the report does not say so")
    return found


def exact_numbers() -> list[str]:
    """A share in a finding is the share, and not a rounded one."""
    found = []
    for platform in EXPORTS:
        export = EXPORTS[platform]()
        row = export["dimensions"][0]
        # 5 of 8 is 62.5%, which a whole percentage cannot show.
        for family, kind in (("dimensions", "variables"), ("metrics", "metrics")):
            export[family] = [
                {
                    **row,
                    "id": f"{kind}/evar{i}",
                    "name": f"Name {i}",
                    "description": "-" if i < 5 else "Text that says something.",
                }
                for i in range(8)
            ]
        if platform == "cja":
            export["derived_fields"] = {"fields": []}
        for rule, finding in _findings(platform, export, "strict").items():
            text = _text(finding)
            if re.search(r"\b6[23]%", text):
                found.append(f"{platform} {rule} rounds 62.5%")
    return found


def textual_booleans() -> list[str]:
    """`"false"` is false, wherever a flag is read."""
    found = []
    flags = {"persistenceSetting": "dimensions", "attributionSetting": "metrics"}
    for key, family in flags.items():
        seen = {}
        for name, value in (("bool", False), ("text", "false"), ("Text", "False")):
            export = EXPORTS["cja"]()
            for row in export[family]:
                row["description"] = "-"
                if key in row:
                    row[key] = json.dumps(
                        {
                            "enabled": value,
                            "func": "allocation-lastTouch",
                            "expiration": {
                                "func": "inactivity",
                                "numPeriods": 900,
                                "granularity": "day",
                            },
                        }
                    )
            seen[name] = set(_findings("cja", export, "strict"))
        if len({frozenset(v) for v in seen.values()}) != 1:
            found.append(f"{key}: a textual false is read as true")
    for flag in ("history_present", "sdr_doc_present"):
        seen = {}
        for name, value in (("bool", False), ("text", "false")):
            export = EXPORTS["cja"]()
            export["metadata"][flag] = value
            seen[name] = set(_findings("cja", export, "strict"))
        if seen["bool"] != seen["text"]:
            found.append(f"{flag}: a textual false is read as true")
    return found


def colliding_ids() -> list[str]:
    """Two segments with one ID are an error, in whatever way the ID is written."""
    found = []
    error = importlib.import_module("sdr_grader.core.exceptions").InvalidSnapshotError
    for platform in EXPORTS:
        export = EXPORTS[platform]()
        rows = export["segments"] if platform == "aa" else export["segments"]["segments"]
        other = json.loads(as_text(rows[0]).replace("App Hits", "Another").replace("home", "away"))
        key = "id" if platform == "aa" else "segment_id"
        rows[0][key] = 5
        rows.append({**other, key: "5"})
        try:
            _findings(platform, export, "strict")
        except error:
            continue
        found.append(f"{platform}: two segments share an ID and are both graded")
    return found
