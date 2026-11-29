"""Re-run pinned development evaluator recipes with no shell or provider calls."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re

from evaluation import brief_reviews, compare, evaluate, terminal
from evaluation.paired_validation import child, digest, json_file, pinned

ENGINES = {
    "ml": (evaluate.main, ("cohort", "truth", "observations")),
    "compare": (compare.main, ("baseline", "candidate")),
    "terminal": (terminal.main, ("manifest", "observations")),
    "brief_reviews": (brief_reviews.main, ("cases", "reviews")),
}
SOURCES = ("rerun.py", "evaluate.py", "cohorts.py", "compare.py", "terminal.py", "brief_reviews.py", "paired_validation.py")
NAME = re.compile(r"[a-zA-Z0-9_-]{1,60}\Z")


def source_pins():
    return {n: digest(Path(__file__).with_name(n)) for n in SOURCES}


def preflight(recipe, root):
    if (not isinstance(recipe, dict) or recipe.get("protocol_version") != "soc-evaluator-rerun-dev-v1"
            or recipe.get("scope") != "development_only" or recipe.get("release_acceptance") is not False):
        raise ValueError("Only explicitly development recipes are supported")
    if recipe.get("source_sha256") != source_pins():
        raise ValueError("Evaluator source pins differ from recipe")
    inputs, steps = recipe.get("inputs"), recipe.get("steps")
    if (not isinstance(inputs, dict) or not inputs or not isinstance(steps, list) or not 1 <= len(steps) <= 50
            or any(not isinstance(k, str) or not NAME.fullmatch(k) for k in inputs)):
        raise ValueError("Expected named inputs and 1..50 evaluator steps")
    used, previous = set(), set()
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"id", "engine", "inputs"}:
            raise ValueError("Unexpected step fields; shell/commands are unsupported")
        name, engine, refs = step["id"], step["engine"], step["inputs"]
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in previous or name == "rerun-receipt":
            raise ValueError("Step IDs must be unique safe names")
        if not isinstance(engine, str) or engine not in ENGINES or not isinstance(refs, dict) or set(refs) != set(ENGINES[engine][1]):
            raise ValueError("Unsupported engine or input roles")
        for ref in refs.values():
            if not isinstance(ref, str):
                raise ValueError("Expected an input name or prior step reference")
            if ref.startswith("step:"):
                if engine != "compare" or ref[5:] not in previous:
                    raise ValueError("Only comparisons may reference existing earlier steps")
            elif ref not in inputs:
                raise ValueError("Undeclared input reference")
            else:
                used.add(ref)
        previous.add(name)
    if used != set(inputs):
        raise ValueError("Unused input would cause an unnecessary file read")
    files = {}
    for name, ref in inputs.items():
        if not isinstance(ref, dict) or set(ref) != {"path", "sha256"}:
            raise ValueError("Every input needs an exact path and SHA256")
        path = child(root, ref["path"])
        pinned(path, ref["sha256"])
        files[name] = path
    return files


def run(recipe_path, root, output):
    recipe_path, root, output = Path(recipe_path), Path(root), Path(output)
    if output.exists():
        raise FileExistsError("Use a fresh output directory")
    recipe_hash = digest(recipe_path)
    recipe = json_file(recipe_path)
    files = preflight(recipe, root)
    output.mkdir(parents=True, exist_ok=False)
    results, reports = [], {}
    for step in recipe["steps"]:
        target = output / (step["id"] + ".json")
        args, blocked = [], []
        for role, ref in step["inputs"].items():
            if ref.startswith("step:"):
                path = reports.get(ref[5:])
                if path is None:
                    blocked.append(ref)
                    continue
            else:
                path = files[ref]
            args.extend(["--" + role, str(path)])
        result = {"id": step["id"], "engine": step["engine"], "exit_code": None,
                  "status": "blocked" if blocked else "pending", "blocked_by": blocked}
        if not blocked:
            try:
                # Existing CLIs print only summaries; keep output deterministic
                # and avoid mixing their stdout with the top-level run receipt.
                with redirect_stdout(io.StringIO()):
                    code = ENGINES[step["engine"]][0](args + ["--output", str(target)])
                report = json_file(target)
                if not isinstance(report, dict) or report.get("release_acceptance") is not False:
                    raise ValueError("Evaluator did not produce a development report")
                result.update(exit_code=code, status="complete" if code == 0 else "incomplete")
            except (Exception, SystemExit) as exc:
                result.update(status="error", error_type=type(exc).__name__)
            if target.is_file():
                result["output_sha256"] = digest(target)
                if result["status"] in {"complete", "incomplete"}:
                    reports[step["id"]] = target
        results.append(result)
    def matches(path, expected):
        try:
            return digest(path) == expected
        except OSError:
            return False
    changed = [name for name, path in files.items() if not matches(path, recipe["inputs"][name]["sha256"])]
    if not matches(recipe_path, recipe_hash):
        changed.append("recipe")
    if any(not matches(Path(__file__).with_name(name), expected) for name, expected in recipe["source_sha256"].items()):
        changed.append("evaluator_sources")
    complete = all(r["status"] == "complete" for r in results) and not changed
    receipt = {"protocol_version": recipe["protocol_version"], "scope": "development_only",
               "status": "complete" if complete else "incomplete", "release_acceptance": False,
               "recipe_sha256": recipe_hash, "source_sha256": recipe["source_sha256"],
               "inputs": recipe["inputs"], "changed_inputs_during_run": changed, "steps": results,
               "independent_rerun": "not_attested", "target_verdict": "not_assessed",
               "limitations": ["Development scope is a recipe assertion, not independent validation of dataset provenance.",
                               "Complete means the declared evaluator commands completed, not a quality target or release pass.",
                               "No model training, HTTP ingestion, provider execution, human scoring or semantic adjudication."]}
    with (output / "rerun-receipt.json").open("x", encoding="utf-8") as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("recipe", "root", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args(argv)
    receipt = run(args.recipe, args.root, args.output)
    print(json.dumps({"status": receipt["status"], "steps": len(receipt["steps"]), "release_acceptance": False}))
    return 0 if receipt["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
