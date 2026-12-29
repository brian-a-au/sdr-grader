"""Every guard by its name. The tests run them all, and so does the backtest."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from guardrails import (
    cli,
    definitions,
    encodings,
    evidence,
    filenames,
    forms,
    hostile,
    packs,
    paths,
    privacy,
    rules,
    stability,
    surfaces,
)

Guard = Callable[[], list[str]]


def guards() -> dict[str, Guard]:
    found: dict[str, Guard] = {}
    for platform in hostile.EXPORTS:
        for kind in hostile.HOSTILE:
            found[f"hostile-{platform}-{kind}"] = partial(hostile.problems, platform, kind)
        found[f"evidence-{platform}"] = partial(evidence.problems, platform)
        found[f"built-ins-{platform}"] = partial(rules.built_ins, platform)
    for family in ("segments", "calculated_metrics"):
        found[f"definitions-{family}"] = partial(definitions.problems, family)
    for mode in cli.MODES:
        found[f"ignored-options-{mode}"] = partial(cli.ignored_options, mode)
        found[f"careless-options-{mode}"] = partial(cli.careless_options, mode)
    for route in encodings.ROUTES:
        found[f"encoding-{route}"] = partial(encodings.problems, route)
    for shape in stability.SHAPES:
        found[f"growth-{shape.replace(' ', '-')}"] = partial(stability.growth, shape)
    for file in packs.files():
        found[f"pack-{file.removesuffix('.yaml').strip('_')}"] = partial(packs.pack_file, file)
    plain: dict[str, Guard] = {
        "absent-fields": forms.absent_fields,
        "bare-records": forms.bare_records,
        "budgets": forms.budgets,
        "charts": surfaces.charts,
        "colliding-ids": rules.colliding_ids,
        "contrast": surfaces.contrast,
        "derived-kinds": rules.derived_kinds,
        "detection": forms.detection,
        "distribution-values": surfaces.distribution_values,
        "documented-models": rules.documented_models,
        "exact-numbers": rules.exact_numbers,
        "exported-names": surfaces.exported_names,
        "extra-inputs": surfaces.extra_inputs,
        "file-names": filenames.problems,
        "foreign-locale": encodings.foreign_locale,
        "foreign-rules": surfaces.foreign_rules,
        "half-published": paths.half_published,
        "hash-seeds": stability.hash_seeds,
        "ids-are-no-names": rules.ids_are_no_names,
        "large-exports": forms.large_exports,
        "live-exports": surfaces.live_exports,
        "marker-words": rules.marker_words,
        "missing-inventories": rules.missing_inventories,
        "numeric-ids": forms.numeric_ids,
        "odd-folders": surfaces.odd_folders,
        "one-word-names": rules.one_word_names,
        "other-files": forms.other_files,
        "overwritten-inputs": cli.overwritten_inputs,
        "pack-order": stability.pack_order,
        "pack-scales": packs.scales,
        "pack-twins": packs.twins,
        "page-markup": surfaces.page_markup,
        "record-order": stability.record_order,
        "references-in-arguments": definitions.references_in_arguments,
        "reported-gaps": forms.reported_gaps,
        "representations": forms.representations,
        "same-name-outputs": cli.same_name_outputs,
        "sanitizer": privacy.sanitizer,
        "sections": forms.sections,
        "separators": rules.separators,
        "short-names": forms.short_names,
        "slow-patterns": stability.slow_patterns,
        "stopped-runs": surfaces.stopped_runs,
        "suppression": packs.suppression,
        "terminal": cli.terminal_controls,
        "textual-booleans": rules.textual_booleans,
        "timestamps": evidence.timestamps,
        "trend-agrees": cli.trend_agrees,
        "trend-shapes": surfaces.trend_shapes,
        "unreachable-links": paths.unreachable_links,
        "unreachable-paths": paths.unreachable_paths,
    }
    return {**found, **plain}
