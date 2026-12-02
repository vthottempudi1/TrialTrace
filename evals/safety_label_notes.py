"""Turn the note column of a label CSV into reference fields, mechanically (v13 instructions, section 3).

Only explicit key=value pairs are read; nothing is guessed from free words. A row that breaks the rules gets a
problem message for the labeller to fix. This module never decides what a label should be."""
import re

KEYS = {"population", "cause", "grade", "all_cause", "treatment_related", "measure", "detail", "scope", "family", "evidence", "alias"}
DETAIL = {"total", "component", "unspecified"}
SCOPE = {"serious", "non_serious", "unspecified"}
MEASURE = {"participant_proportion", "time_to_event"}
PAIR = re.compile(r"(?<![a-z_])([a-z_]+)=([^;]*)", re.IGNORECASE)


def parse_note(note):
    """-> (fields, problems). fields use the reference-file names; problems is a list of readable messages."""
    pairs, problems = {}, []
    for key, value in PAIR.findall(note or ""):
        key, value = key.lower(), value.strip()
        if key not in KEYS:
            problems.append(f"unknown note key '{key}'")
            continue
        if key in pairs:
            problems.append(f"note key '{key}' appears twice")
        pairs[key] = value
    fields = {}
    for key in ("population", "cause", "grade"):
        if pairs.get(key):
            fields[key] = pairs[key]
    for key, name in (("all_cause", "all_cause"), ("treatment_related", "treatment_related")):
        if key in pairs:
            if pairs[key].lower() not in ("true", "false"):
                problems.append(f"{key} must be true or false")
            fields[name] = pairs[key].lower() == "true"
    if "measure" in pairs:
        if pairs["measure"] not in MEASURE:
            problems.append("measure must be participant_proportion or time_to_event")
        else:
            fields["measure"] = pairs["measure"]
    if "detail" in pairs:
        if pairs["detail"] not in DETAIL:
            problems.append("detail must be total, component or unspecified")
        else:
            fields["detail_level"] = pairs["detail"]
    if "scope" in pairs:
        if pairs["scope"] not in SCOPE:
            problems.append("scope must be serious, non_serious or unspecified")
        else:
            fields["event_scope"] = pairs["scope"]
    if pairs.get("alias"):                       # Test A (2026-12-02): extra accepted arm wordings from the abstract, separated by |
        fields["arm_alias"] = [part.strip() for part in pairs["alias"].split("|") if part.strip()]
    if pairs.get("family"):
        fields["claim_family"] = pairs["family"]
    if "evidence" in pairs:
        sentences = [part.strip() for part in pairs["evidence"].split(",")]
        if not sentences or not all(re.fullmatch(r"S[1-9]\d*", part) for part in sentences):
            problems.append("evidence must look like S5 or S5,S6")
        else:
            fields["evidence_sentences"] = [int(part[1:]) for part in sentences]
    return fields, problems


def check_row(kind, note):
    """Problems for one label row (kind = death, serious or event) beyond the syntax of the note."""
    fields, problems = parse_note(note)
    if kind == "death" and "cause" in fields and "detail_level" not in fields:
        problems.append("a death with a cause needs detail=total or detail=component (rule 1)")
    if kind != "event" and "event_scope" in fields:
        problems.append("scope= applies to events only")
    if fields.get("all_cause") and kind != "death":
        problems.append("all_cause applies to deaths only")
    return fields, problems
