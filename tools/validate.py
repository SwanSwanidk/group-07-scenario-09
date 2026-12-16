"""Validate Scenario 09 YAML and its structural references."""
import argparse
import math
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

import yaml
from jsonschema import Draft202012Validator, FormatChecker


STORIES = {f"US-{number:02d}" for number in range(1, 8)}
COST_REQUIREMENT = "S09-R30"
FAILURES = {"F-01", "F-02", "F-03", "F-04"}
COMPONENTS = {"actuators", "backend-api", "configurations", "database", "devices",
              "environment", "frontend-web", "gateway", "ingestion", "sensors"}
SHARED = ("group-answer", "cost-benefit", "debugging")
INDIVIDUAL = ("ai-use", "individual-reflections")
GENERATED = ("run", "runtime", "tests")


class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError("YAML aliases are unsupported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            value = self.construct_object(key, deep=deep)
            if not isinstance(value, str) or value in keys:
                raise ValueError(f"Duplicate or non-string YAML key: {value!r}")
            keys.add(value)
        return super().construct_mapping(node, deep=deep)


def load(path):
    if path.stat().st_size > 512_000:
        raise ValueError(f"{path}: YAML exceeds 512 kB")
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)
    except (ValueError, yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f"{path}: {exc}") from exc


def require(condition, message):
    if not condition:
        raise ValueError(message)


def relative(root, name):
    path = PurePosixPath(name)
    require(not path.is_absolute() and not PureWindowsPath(name).drive and
            "\\" not in name and all(part not in ("", ".", "..") for part in name.split("/")),
            f"Invalid repository path: {name!r}")
    candidate = root.joinpath(*path.parts)
    require(candidate.resolve().is_relative_to(root) and candidate.exists(),
            f"Missing or escaping repository path: {name}")
    return candidate


def validate_record(stem, path, schema_dir):
    schema = load(schema_dir / f"{stem}.schema.yml")
    Draft202012Validator.check_schema(schema)
    data = load(path)
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for error in validator.iter_errors(data):
        location = ".".join(map(str, error.absolute_path)) or "<root>"
        raise ValueError(f"{path}:{location}: {error.message}")
    return data


def unique(values, label):
    values = list(values)
    require(len(values) == len(set(values)), f"Duplicate {label}")
    return set(values)


def references(root, data):
    if isinstance(data, list):
        for item in data:
            references(root, item)
    if isinstance(data, dict):
        for key, item in data.items():
            if key in ("evidence_refs", "startup_refs"):
                for name in item:
                    require(relative(root, name).is_file(), f"Evidence reference is not a file: {name}")
            else:
                references(root, item)


def validate_group(root, group):
    roster = unique((item["student_id"] for item in group["members"]), "student ID")
    unique((item["github_username"].lower() for item in group["members"]), "GitHub username")
    paths = group["paths"]
    for key in ("compose", "schemas", "fixtures"):
        path = relative(root, paths[key])
        require(path.is_file() if key == "compose" else path.is_dir(), f"Invalid {key} path: {path}")
    for key in ("dependencies", "sources", "tests"):
        for name in paths.get(key, []):
            path = relative(root, name)
            require(key != "dependencies" or path.is_file(), f"Dependency is not a file: {path}")
    for name in COMPONENTS:
        require(relative(root, name).is_dir(), f"Missing component: {name}")
    require(COMPONENTS <= set(paths["sources"]), "paths.sources must list all Lesson 11 components")
    services = unique(group["runtime"]["services"], "runtime service")
    for key in ("broker_service", "database_service", "gateway_service"):
        require(group["runtime"][key] in services, f"{key} must appear in runtime.services")
    fixture = relative(root, group["runtime"]["probe_fixture"])
    require(fixture.is_file(), "Runtime probe fixture must be a file")
    return roster


def validate_cost(cost):
    def close(x, y):
        return math.isclose(x, y, rel_tol=1e-6, abs_tol=1e-6)

    baseline, prototype = cost["baseline"], cost["prototype"]
    monetary_keys = ("annual_benefit", "annual_net_benefit", "simple_payback_years")
    numbers = [baseline["value"], prototype["value"], cost["difference"],
               cost["one_time_cost"]["value"], cost["annual_operating_cost"]["value"],
               *(cost[key] for key in monetary_keys)]
    require(all(value is None or math.isfinite(value) for value in numbers),
            "Cost figures must be finite")
    require(baseline["unit"] == prototype["unit"], "Cost comparison requires identical units")
    require(close(cost["difference"], prototype["value"] - baseline["value"]),
            "difference must equal prototype minus baseline")
    one_time, operating = cost["one_time_cost"], cost["annual_operating_cost"]
    require(one_time["currency"] == operating["currency"], "Use one currency for cost inputs")
    benefit, net, payback = (cost[k] for k in ("annual_benefit", "annual_net_benefit", "simple_payback_years"))
    if benefit is not None and operating["value"] is not None:
        require(net is not None and close(net, benefit - operating["value"]), "Incorrect annual_net_benefit")
    else:
        require(net is None, "Annual benefit and operating cost are required for annual net benefit")
    if net is not None and net > 0 and one_time["value"] is not None:
        require(payback is not None and close(payback, one_time["value"] / net), "Incorrect simple_payback_years")
    else:
        require(payback is None, "Payback requires a positive annual net benefit and one-time cost")
    if any(x is None for x in (one_time["value"], operating["value"], benefit, net, payback)):
        require(cost["missing_inputs"], "Explain unavailable values in missing_inputs")


def validate_generated(generated, group):
    run, runtime, tests = (generated[k] for k in GENERATED)
    require(run["group_id"] == group["group_id"] and run["scenario_id"] == group["scenario_id"],
            "Generated run identity differs from group.yml")
    require(run["commit_sha"] == runtime["commit_sha"] == tests["commit_sha"], "Generated SHAs differ")
    unique((item["name"] for item in runtime["services"]), "runtime service result")
    for record in [runtime["compose_config"], runtime["compose_up"], *tests["runs"]]:
        status = "blocked" if record["exit_code"] is None else ("pass" if record["exit_code"] == 0 else "fail")
        require(record["status"] == status, "Command exit code and status differ")


def validate(root, schema_override=None, examples=False, generated=False):
    root = root.resolve()
    schema_dir = schema_override or root / "template"
    settings = schema_dir / "group.example.yml" if examples else root / "group.yml"
    group = validate_record("group", settings, schema_dir)
    roster = validate_group(root, group)
    if schema_override is None and not examples:
        schema_dir = relative(root, group["paths"]["schemas"])
        group = validate_record("group", settings, schema_dir)
    for name in ("README.md", "SCENARIO.md", "RUBRIC.md", "STUDENT-GUIDE.md", "AI-EVIDENCE.md", "GITHUB-ACTIONS.md"):
        require(relative(root, name).is_file(), f"Missing {name}")
    require("S09" in (root / "SCENARIO.md").read_text(encoding="utf-8"), "SCENARIO.md must identify S09")

    def record(stem, student=None):
        if examples:
            path = schema_dir / f"{stem}.example.yml"
        elif student is None:
            path = relative(root, f"evidence/{stem}.yml")
        else:
            path = relative(root, f"evidence/{stem}/{student}.yml")
        data = validate_record(stem, path, schema_dir)
        references(root, data)
        return data

    shared = {stem: record(stem) for stem in SHARED}
    ids = unique((item["id"] for item in shared["group-answer"]["requirements"]), "requirement ID")
    require(ids == STORIES, "Group answers must address every S09 story")
    cost = shared["cost-benefit"]
    require(cost["requirement_id"] == COST_REQUIREMENT, "Unknown cost-benefit requirement ID")
    validate_cost(cost)
    cases = shared["debugging"]["cases"]
    require(unique((case["id"] for case in cases), "failure case") == FAILURES, "Document all four failure cases")
    require(all(case["student_id"] in roster for case in cases), "Failure case references a non-member")
    for stem in INDIVIDUAL:
        if not examples:
            directory = relative(root, f"evidence/{stem}")
            require({p.name for p in directory.iterdir()} == {f"{student}.yml" for student in roster},
                    f"{directory}: expected one YAML per roster member")
    any_ai = False
    for student in sorted(roster):
        ai, reflection = (record(stem, student) for stem in INDIVIDUAL)
        require(ai["student_id"] == reflection["student_id"] == student, "Individual evidence does not match roster")
        entries = ai["entries"]
        require(entries or ai.get("no_individual_use_reason"), "An empty AI record requires a group-use-only explanation")
        entry_ids = unique((entry["id"] for entry in entries), "AI entry ID")
        require(entry_ids == unique(reflection["ai_entry_ids"], "reflection AI entry ID"),
                "Reflection must link this student's AI entries")
        any_ai |= bool(entries)
    require(any_ai, "The group needs preparation-stage AI evidence")
    if generated or examples:
        validate_generated({stem: record(stem) for stem in GENERATED}, group)
    return group


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--schemas", type=Path)
    parser.add_argument("--examples", action="store_true")
    parser.add_argument("--generated", action="store_true")
    args = parser.parse_args()
    try:
        validate(args.root, args.schemas, args.examples, args.generated)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
    print("Scenario 09 YAML and repository references validated.")


if __name__ == "__main__":
    main()
