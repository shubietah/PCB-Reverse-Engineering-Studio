"""Import readings logged by bench instruments (CSV/TSV exports).

Instruments do not know which board points were probed, so imported rows are
staged: the technician assigns endpoints and power state to each reading
before it becomes a measurement record. The raw row and file SHA-256 are kept.
"""
import csv, hashlib, io, math, re

MAX_BYTES = 20 * 1024 * 1024
HEADERS = {
    'value': ('value', 'reading', 'measurement', 'measured', 'primary', 'main', 'val', 'data', 'messwert', 'wert', 'valeur', 'mesure', 'valor', 'lectura', 'medida'),
    'unit': ('unit', 'units', 'einheit', 'unité', 'unite', 'unidad'),
    'mode': ('mode', 'function', 'func', 'type', 'range mode', 'funktion', 'fonction', 'función', 'funcion', 'modo'),
    'time': ('time', 'timestamp', 'date', 'datetime', 'date/time', 'zeit', 'datum', 'heure', 'hora', 'fecha'),
}
UNIT_MODE = {'Ω': 'resistance', 'OHM': 'resistance', 'KΩ': 'resistance', 'MΩ': 'resistance', 'V': 'voltage', 'VDC': 'voltage', 'VAC': 'voltage', 'MV': 'voltage',
             'A': 'current', 'MA': 'current', 'UA': 'current', 'HZ': 'frequency', 'KHZ': 'frequency', 'F': 'capacitance', 'NF': 'capacitance', 'UF': 'capacitance', 'PF': 'capacitance'}
MODE_WORDS = {'res': 'resistance', 'ohm': 'resistance', 'cont': 'continuity', 'diode': 'diode', 'volt': 'voltage', 'dcv': 'voltage', 'acv': 'voltage',
              'curr': 'current', 'amp': 'current', 'freq': 'frequency', 'cap': 'capacitance'}
NUM = re.compile(r'^\s*([-+]?(?:\d+[.,]?\d*|[.,]\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-ZΩµμ/%]*)\s*$')


def _num(text):
    m = NUM.match(str(text).replace(' ', ' '))
    if not m:
        return None, ''
    v = float(m.group(1).replace(',', '.'))
    return (v if math.isfinite(v) else None), m.group(2)


def _col(header, kind):
    h = [x.strip().lower() for x in header]
    for i, name in enumerate(h):
        if name in HEADERS[kind] or any(name.startswith(k) for k in HEADERS[kind]):
            return i
    return None


def _mode(mode_text, unit):
    t = str(mode_text).lower()
    for k, v in MODE_WORDS.items():
        if k in t:
            return v
    return UNIT_MODE.get(unit.upper().replace('µ', 'U').replace('μ', 'U'), 'other')


def parse_csv(data):
    """Parse an instrument export. Returns {'sha256', 'rows': [...], 'skipped': n}.

    Each row: {'index', 'value', 'unit', 'mode', 'time', 'raw'}. Overload markers
    (OL, OVER, ---) and non-numeric rows are skipped, never turned into zero.
    """
    if isinstance(data, str):
        data = data.encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('Instrument file too large')
    text = data.decode('utf-8-sig', errors='replace')
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise ValueError('No rows found')
    has_header = _num(rows[0][0])[0] is None and any(not _num(c)[0] for c in rows[0])
    header = rows[0] if has_header else []
    body = rows[1:] if has_header else rows
    vi = _col(header, 'value') if header else None
    ui, mi, ti = (_col(header, k) if header else None for k in ('unit', 'mode', 'time'))
    out, skipped = [], 0
    for n, r in enumerate(body, 1):
        cells = list(r)
        if vi is not None and vi < len(cells):
            value, unit = _num(cells[vi])
        else:  # first numeric cell
            value, unit = None, ''
            for c in cells:
                value, unit = _num(c)
                if value is not None:
                    break
        if value is None:
            skipped += 1
            continue
        if ui is not None and ui < len(cells) and cells[ui].strip():
            unit = cells[ui].strip()
        mode = _mode(cells[mi] if mi is not None and mi < len(cells) else '', unit)
        out.append({'index': n, 'value': value, 'unit': unit or '', 'mode': mode,
                    'time': cells[ti].strip() if ti is not None and ti < len(cells) else '', 'raw': dialect.delimiter.join(cells)[:500]})
    return {'sha256': hashlib.sha256(data).hexdigest(), 'rows': out, 'skipped': skipped}
