"""Engineering report (self-contained HTML, printable to PDF from any browser, and Markdown).

The report keeps the evidence classes apart, states what every derived
statement rests on, lists what is unresolved, and ends with an independent
review sign-off block: it is a record of the reconstruction, not a claim that
the board is fully reconstructed or safe to repair.
"""
import html
from . import core, analysis, __version__

DISCLAIMER = ('Reverse-engineered record. Only verified (electrical) connections form nets; visual, inferred and unknown records are '
              'listed separately and were not used. Block descriptions are hypotheses. Hidden layers are not recoverable from photos. '
              'Not a manufacturing package and not a repair-safety statement: validate against the physical board and exact datasheets.')


def _sections(p, a):
    """Report content as (heading, kind, payload) tuples shared by the HTML and Markdown writers."""
    S = []
    S.append(('Scope and basis', 'text', [DISCLAIMER, a.get('basis', '')]))
    imgs = [[side, m.get('original_name') or p['images'].get(side, ''), f"{m.get('width')}×{m.get('height')}", (m.get('sha256') or '')[:16] + '…']
            for side, m in p.get('image_meta', {}).items()]
    S.append(('Source photographs', 'table', (['Side', 'File', 'Pixels', 'SHA-256'], imgs or [['—', 'none recorded', '', '']])))
    if not a['ok']:
        S.append(('Analysis stopped', 'text', [a['error'], 'Resolve the contradiction; nothing is derived from a conflicted graph.']))
    else:
        c = a['coverage']
        S.append(('Coverage', 'table', (['Measure', 'Value'], [
            ['Pins on verified nets', f"{c['resolved']} of {c['endpoints']} ({c['resolved_pct']}%)"],
            *[[f'Records: {core.STATE_LABELS[k]}', v] for k, v in c['records_by_state'].items()],
            ['Records: quarantined (re-verify)', c.get('quarantined', 0)],
            ['Identities confirmed / candidate / unidentified', f"{c['identities']['confirmed']} / {c['identities']['candidate']} / {c['identities']['unidentified']}"],
            ['AI proposals pending review (not used)', c['pending_ai_proposals']]])))
        S.append(('Verified nets', 'table', (['Net', 'Members', 'Class (from pin names)'],
                                             [[n, ', '.join(v), a['rails'][n]['kind'] + ('' if a['rails'][n]['confirmed'] or a['rails'][n]['kind'] == 'signal' else ' (candidate)')]
                                              for n, v in a['nets'].items()] or [['—', 'no verified nets', '']])))
        rr = [[r['net'], r['kind'], '/'.join(r['names']), '' if r['nominal_v'] is None else f"{r['nominal_v']} V (name)",
               ', '.join(f"{m['value']} {m['unit']}" for m in r['measured_v'])] for r in a['rails'].values() if r['kind'] != 'signal']
        S.append(('Rails', 'table', (['Net', 'Kind', 'Names', 'Nominal', 'Measured (powered, to ground)'], rr or [['—', 'none identified', '', '', '']])))
        pt = [[s['part'], s['mpn'] or '', ', '.join(f"{d['name']}={d['net'] or 'UNRESOLVED'}" for d in s['inputs']),
               ', '.join(f"{d['name']}={d['net'] or 'UNRESOLVED'}" for d in s['outputs']), s['status']] for s in a['power_tree']]
        S.append(('Power stages', 'table', (['Part', 'MPN', 'Inputs', 'Outputs', 'Status'], pt or [['—', '', '', '', 'none found']])))
        bl = [[h['type'], ', '.join(h['parts']), h['evidence'], '; '.join(h['assumptions']), '; '.join(h['checks'])] for h in a['blocks']]
        S.append(('Block hypotheses', 'table', (['Hypothesis', 'Parts', 'Evidence', 'Assumptions', 'Confirming check'], bl or [['—', '', 'none', '', '']])))
        S.append(('Engineering rule check', 'table', (['Severity', 'Finding', 'Items'],
                                                      [[i['severity'], i['message'], ', '.join(i['items'])] for i in a['erc']] or [['—', 'no findings (does not prove completeness)', '']])))
    unv = [[e['a'], e['b'], core.state_label(e), e['source'], e['evidence']] for e in p['connections'] if not core.is_verified(e)]
    S.append(('Unverified and rejected records (not used for nets)', 'table', (['A', 'B', 'Class', 'Source', 'Evidence'], unv or [['—', '', 'none', '', '']])))
    ms = [[m['a'], m['b'], m['mode'], f"{m['value']} {m['unit']}", m['power_state'], m['instrument'], m['conditions']] for m in p['measurements']]
    S.append(('Measurements', 'table', (['A', 'B', 'Mode', 'Reading', 'Power', 'Instrument', 'Conditions'], ms or [['—', '', '', '', '', '', '']])))
    dg = [[d['time'][:10], d['hazard'], d['symptom'], '; '.join(d['hypotheses']), d['next_check'], d['status'], d['outcome']] for d in p.get('diagnosis', [])]
    S.append(('Diagnosis log', 'table', (['Date', 'Hazard', 'Symptom', 'Alternative causes', 'Next safe check', 'Status', 'Verified outcome'], dg or [['—', '', 'no entries', '', '', '', '']])))
    if any(d['hazard'] != 'low-voltage' for d in p.get('diagnosis', [])):
        S.append(('Safety', 'text', [core.SAFETY_GATE]))
    props = p.get('proposals', [])
    S.append(('AI assistance', 'table', (['Origin', 'Pending', 'Accepted as candidates', 'Rejected'],
                                         [[o, *(sum(1 for x in props if x['origin'].get('label') == o and x['status'] == s) for s in ('pending', 'accepted', 'rejected'))]
                                          for o in sorted({x['origin'].get('label', '') for x in props})] or [['none', 0, 0, 0]])))
    S.append(('Recent audit trail', 'table', (['Time', 'Action', 'Detail'], [[x['time'], x['action'], x.get('detail', '')[:160]] for x in p['audit'][-40:]])))
    S.append(('Independent review', 'text', ['Reviewed by: ____________________   Date: __________   Signature: __________',
                                             'Scope of review (photos, measurements, datasheets checked): ____________________________________________']))
    return S


def build(p, fmt='html'):
    p = core.validate(p)
    a = analysis.analyse(p)
    S = _sections(p, a)
    meta = f"PCB Reverse Engineering Studio {__version__} • project schema {core.SCHEMA_VERSION} • generated {core.now()}"
    if fmt == 'md':
        out = [f"# {p['name']} — reverse-engineering report", '', f'_{meta}_', '']
        cell = lambda v: str(v).replace('|', '\\|').replace('\n', ' ')
        for head, kind, body in S:
            out += [f'## {head}', '']
            if kind == 'text':
                out += [x for x in body if x] + ['']
            else:
                cols, rows = body
                out += ['| ' + ' | '.join(cols) + ' |', '|' + '---|' * len(cols)] + ['| ' + ' | '.join(cell(v) for v in r) + ' |' for r in rows] + ['']
        return '\n'.join(out), a
    e = lambda v: html.escape(str(v))
    parts = []
    for head, kind, body in S:
        parts.append(f'<h2>{e(head)}</h2>')
        if kind == 'text':
            parts += [f'<p>{e(x)}</p>' for x in body if x]
        else:
            cols, rows = body
            parts.append('<table><thead><tr>' + ''.join(f'<th>{e(c)}</th>' for c in cols) + '</tr></thead><tbody>'
                         + ''.join('<tr>' + ''.join(f'<td>{e(v)}</td>' for v in r) + '</tr>' for r in rows) + '</tbody></table>')
    css = ('body{font-family:system-ui,Segoe UI,sans-serif;color:#182c25;max-width:1100px;margin:24px auto;padding:0 16px;line-height:1.4}'
           'h1{font-size:22px;margin-bottom:2px}h2{font-size:16px;border-bottom:1px solid #c9dcd2;padding-bottom:3px;margin-top:22px}'
           'table{border-collapse:collapse;width:100%;font-size:12.5px}th,td{border:1px solid #d6e3dc;padding:4px 6px;text-align:left;vertical-align:top}'
           'th{background:#eef5f1}.meta{color:#55756a;font-size:12px}@media print{body{margin:0}h2{break-after:avoid}tr{break-inside:avoid}}')
    doc = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{e(p["name"])} — report</title><style>{css}</style></head><body>'
           f'<h1>{e(p["name"])} — reverse-engineering report</h1><p class="meta">{e(meta)}</p>' + ''.join(parts) + '</body></html>')
    return doc, a
