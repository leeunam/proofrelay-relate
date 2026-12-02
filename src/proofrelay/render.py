"""Render snapshots from ProofRelay's JSON report as a portable evidence review."""

from collections import Counter
from html import escape


STATUS = {
    'passed_on_target': 'Passed on snapshot',
    'failed_on_target': 'Failed on snapshot',
    'reusable': 'Reusable evidence',
    'stale': 'Needs revalidation',
    'unknown': 'Evidence incomplete',
}

STAGES = {
    'baseline': ('Before the change', 'Review the checks run against the original snapshot.'),
    'target': ('After the change', 'Compare historical evidence against the target’s declared inputs.'),
    'revalidated': ('After revalidation', 'Read the new check results alongside evidence that remained reusable.'),
}

STYLES = """
:root { color-scheme: light; font: 16px/1.5 system-ui, sans-serif; background: #f3f1eb; color: #1d2925; }
* { box-sizing: border-box; }
body { margin: 0; }
header { background: #182e26; color: #fbfaf4; }
.frame { width: min(100% - 2.5rem, 69rem); margin-inline: auto; }
.hero { padding-block: 2.4rem 2.7rem; }
.wordmark { margin: 0 0 2.6rem; color: #cce3a4; font-size: 1.05rem; font-weight: 800; }
h1, h2, h3, p { margin-block: 0; }
h1 { max-width: 18ch; font-size: clamp(2.4rem, 7vw, 4.6rem); line-height: 1.02; letter-spacing: -.065em; }
.hero p:last-child { margin-top: 1.3rem; max-width: 48ch; color: #d1ded1; }
main { padding-block: 1.5rem 4rem; }
nav { display: flex; flex-wrap: wrap; gap: .65rem; margin-block: 1rem 3rem; }
nav a { border: 1px solid #9ba69c; border-radius: .35rem; color: #243e34; padding: .45rem .65rem; }
nav a:hover, nav a:focus-visible { border-color: #163e30; background: #ddecce; }
.preview { background: #fff1cd; padding: .7rem 1rem; border-left: 3px solid #866016; }
section { margin-block: 2.6rem; }
.stage-heading { display: flex; justify-content: space-between; flex-wrap: wrap; gap: .5rem 1rem; }
h2 { font-size: clamp(1.6rem, 4vw, 2.35rem); line-height: 1.12; letter-spacing: -.04em; }
.stage-heading p { margin-top: .45rem; color: #44554b; }
.summary { margin-block: .8rem 1.3rem; font-weight: 650; }
.summary span { display: inline-block; margin: 0 1rem .25rem 0; }
.checks { display: grid; gap: .65rem; }
article { background: #fffcf6; border: 1px solid #d5dbd0; border-left: 4px solid var(--accent, #5e7265); border-radius: .4rem; padding: .85rem 1rem; }
article[data-status="stale"] { --accent: #966112; --pill: #fff0c5; }
article[data-status="failed_on_target"] { --accent: #9a3328; --pill: #ffe0d8; }
article[data-status="passed_on_target"], article[data-status="reusable"] { --accent: #396048; --pill: #ddedd4; }
.claim-head { display: flex; gap: .4rem 1rem; justify-content: space-between; align-items: start; flex-wrap: wrap; }
h3 { font-size: 1rem; overflow-wrap: anywhere; }
.status { font-size: .83rem; font-weight: 700; background: var(--pill, #e5eae4); border-radius: .26rem; padding: .16rem .43rem; }
.run { color: #47584d; font-size: .88rem; overflow-wrap: anywhere; margin-top: .2rem; }
.paths { list-style: none; margin: .6rem 0 0; padding: 0; }
.paths li + li { border-top: 1px solid #d5dbd0; margin-top: .5rem; padding-top: .5rem; }
.trail { display: flex; align-items: baseline; flex-wrap: wrap; gap: .2rem .5rem; }
.trail code { background: #e9ece4; padding: .12rem .3rem; border-radius: .2rem; overflow-wrap: anywhere; }
.trail .edge { font-size: .69rem; font-weight: 750; color: #4b6154; }
details { margin-top: .25rem; color: #47584d; font-size: .82rem; }
summary { cursor: pointer; width: fit-content; }
.digest { display: block; overflow-wrap: anywhere; }
.rerun { margin-block: .85rem; padding: .65rem .85rem; background: #e8eee2; overflow-wrap: anywhere; }
@media print { nav { display: none; } article { break-inside: avoid; } }
"""


def text(value):
    return escape(str(value)) if value is not None else 'Unavailable'


def render_path(item):
    nodes, edges = item['path'], item['relationship_types']
    if not nodes or len(nodes) != len(edges) + 1:
        raise ValueError('Each evidence path needs an edge type between adjacent nodes.')
    trail = [f'<code>{text(nodes[0])}</code>']
    for kind, node in zip(edges, nodes[1:]):
        trail.extend((f'<span class="edge">{text(kind)} →</span>', f'<code>{text(node)}</code>'))
    before, after = item['verified_digest'], item['target_digest']
    if not before or not after:
        comparison = 'Digest unavailable'
    else:
        comparison = 'Unchanged digest' if before == after else 'Changed digest'
    return (
        '<li><div class="trail">' + ''.join(trail) + '</div>'
        f'<details><summary>{comparison}</summary>'
        f'<span class="digest">Verified <code>{text(before)}</code></span>'
        f'<span class="digest">Target <code>{text(after)}</code></span></details></li>'
    )


def render_claim(claim):
    status = claim['status']
    if status not in STATUS:
        raise ValueError(f'Unrecognized evidence status: {status!r}.')
    paths = ''.join(render_path(path) for path in claim['paths'])
    diagnostics = ''.join(f'<li>{text(message)}</li>' for message in claim.get('diagnostics', []))
    issues = f'<ul aria-label="Evidence diagnostics">{diagnostics}</ul>' if diagnostics else ''
    return (
        f'<article data-status="{status}"><div class="claim-head">'
        f'<h3>{text(claim["claim"])}</h3><span class="status">{STATUS[status]}</span></div>'
        f'<p class="run"><code>{text(claim["check"])}</code> · Run <code>{text(claim["run"])}</code></p>'
        f'{issues}<ul class="paths" aria-label="Evidence paths">{paths}</ul></article>'
    )


def render_stage(stage, report):
    title, description = STAGES[stage]
    expected_snapshot = 'baseline' if stage == 'baseline' else 'target'
    if report['target'] != expected_snapshot or not report['claims']:
        raise ValueError(f'{stage} must contain an evidence report for {expected_snapshot}.')
    cards = ''.join(render_claim(claim) for claim in report['claims'])
    counts = Counter(claim['status'] for claim in report['claims'])
    summary = ''.join(f'<span>{counts[key]} {label.lower()}</span>' for key, label in STATUS.items() if counts[key])
    rerun = ', '.join(f'<code>{text(check)}</code>' for check in report['checks_to_rerun'])
    next_step = f'<p class="rerun"><strong>Checks to rerun</strong> {rerun}</p>' if rerun else ''
    return (
        f'<section id="{stage}" aria-labelledby="{stage}-title">'
        f'<div class="stage-heading"><div><h2 id="{stage}-title">{title}</h2><p>{description}</p></div>'
        f'<code>Snapshot {text(report["target"])}</code></div><p class="summary">{summary}</p>'
        f'{next_step}<div class="checks">{cards}</div></section>'
    )


def render_report(baseline, target, revalidated, *, preview=False):
    """Render three evidence reports in order without calculating new statuses."""
    stages = dict(zip(STAGES, (baseline, target, revalidated)))
    sections = ''.join(render_stage(stage, report) for stage, report in stages.items())
    navigation = ''.join(f'<a href="#{stage}">{label}</a>' for stage, (label, _) in STAGES.items())
    notice = (
        '<p class="preview">Preview fixture · This page uses bundled sample reports. '
        'Run the Relate demo to generate reports from a local store.</p>' if preview else ''
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ProofRelay · Release evidence</title>
<style>{STYLES}</style>
</head>
<body>
<header><div class="frame hero">
<p class="wordmark">ProofRelay</p>
<h1>Which green checks still hold?</h1>
<p>Follow each change from a declared input to the release checks it affects.</p>
</div></header>
<main class="frame">
{notice}
<nav aria-label="Demo stages">{navigation}</nav>
{sections}
</main>
</body>
</html>"""
