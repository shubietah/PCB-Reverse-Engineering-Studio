"""Local engineering knowledgebase (SQLite, offline).

Holds component markings, pinouts and datasheet text from *authorized* sources
that the user imports as knowledge packs. Every fact carries a citation
(source title, revision, page, licence, reviewer). Lookups return ranked
candidates with citations, never a single "answer"; conflicting sources are
reported, not merged. Nothing here modifies a project's connectivity.

Ranking follows docs/AI_TRAINING_PLAN.md level 2: exact marking + package
filters first, OCR-confusable variants second, free-text search last.
"""
import json, os, re, sqlite3, hashlib, datetime, itertools
from pathlib import Path

PACK_FORMAT = 'pcb-studio-knowledge-pack'
PACK_VERSION = 1
MAX_PACK_BYTES = 200 * 1024 * 1024
# Characters OCR commonly confuses on component markings.
CONFUSABLE = {'0': 'OD', 'O': '0D', 'D': '0O', '1': 'IL', 'I': '1L', 'L': '1I', '5': 'S', 'S': '5', '8': 'B', 'B': '8', '2': 'Z', 'Z': '2', '6': 'G', 'G': '6'}

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs(id TEXT PRIMARY KEY, name TEXT, file_sha256 TEXT, imported TEXT, version INTEGER);
CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, pack TEXT, title TEXT, publisher TEXT, url TEXT, licence TEXT,
    revision TEXT, doc_sha256 TEXT, reviewer TEXT, reviewed TEXT);
CREATE TABLE IF NOT EXISTS parts(id INTEGER PRIMARY KEY, pack TEXT, mpn TEXT, mpn_norm TEXT, manufacturer TEXT, category TEXT, description TEXT);
CREATE TABLE IF NOT EXISTS pinouts(id INTEGER PRIMARY KEY, part_id INTEGER, package TEXT, package_norm TEXT, pin_count INTEGER, source_id TEXT, page TEXT);
CREATE TABLE IF NOT EXISTS pins(pinout_id INTEGER, pin TEXT, name TEXT, function TEXT);
CREATE TABLE IF NOT EXISTS markings(id INTEGER PRIMARY KEY, pack TEXT, code TEXT, code_norm TEXT, package TEXT, package_norm TEXT,
    mpn TEXT, manufacturer TEXT, source_id TEXT, page TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS markings_code ON markings(code_norm);
CREATE INDEX IF NOT EXISTS parts_mpn ON parts(mpn_norm);
"""


def default_path():
    if os.environ.get('PCB_STUDIO_KB'):
        return Path(os.environ['PCB_STUDIO_KB'])
    if os.name == 'nt':
        base = Path(os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming') / 'PCBStudio'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share') / 'pcb-studio'
    return base / 'knowledge.sqlite'


def norm_code(code):
    return re.sub(r'[\s\-_.]', '', str(code)).upper()


def norm_package(pkg):
    return re.sub(r'[\s\-_]', '', str(pkg or '')).upper()


def ocr_variants(code, limit=64):
    """Alternative readings of a marking under common OCR confusions (excluding the input)."""
    code = norm_code(code)
    spots = [i for i, c in enumerate(code) if c in CONFUSABLE]
    out = []
    for n in (1, 2):  # fewest substitutions first
        for idx in itertools.combinations(spots, n):
            for repl in itertools.product(*(CONFUSABLE[code[i]] for i in idx)):
                v = list(code)
                for i, r in zip(idx, repl):
                    v[i] = r
                out.append(''.join(v))
                if len(out) >= limit:
                    return out
    return out


class KnowledgeBase:
    def __init__(self, path=None):
        self.path = Path(path) if path else default_path()
        if str(self.path) != ':memory:':
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        try:
            self.db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS documents USING fts5(pack UNINDEXED, source_id UNINDEXED, page UNINDEXED, text)')
            self.fts = True
        except sqlite3.OperationalError:  # SQLite built without FTS5
            self.db.execute('CREATE TABLE IF NOT EXISTS documents(pack TEXT, source_id TEXT, page TEXT, text TEXT)')
            self.fts = False
        self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # --- import -----------------------------------------------------------
    @staticmethod
    def validate_pack(pack):
        if pack.get('format') != PACK_FORMAT or pack.get('version') != PACK_VERSION:
            raise ValueError('Not a PCB Studio knowledge pack (format/version)')
        pid = str(pack.get('id', '')).strip()
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', pid):
            raise ValueError('Pack id required (letters, digits, . _ -)')
        sources = {}
        for s in pack.get('sources', []):
            sid = str(s.get('id', '')).strip()
            if not sid or sid in sources or not str(s.get('title', '')).strip() or not str(s.get('licence', '')).strip():
                raise ValueError('Every source needs a unique id, a title and a licence statement')
            sources[sid] = s
        def cite(rec, what):
            if rec.get('source') not in sources:
                raise ValueError(f'{what} cites unknown source {rec.get("source")!r}; every fact needs a source')
        for part in pack.get('parts', []):
            if not str(part.get('mpn', '')).strip():
                raise ValueError('Part without MPN')
            for po in part.get('pinouts', []):
                cite(po, f'Pinout of {part["mpn"]}')
                pins = [str(x.get('pin', '')).strip() for x in po.get('pins', [])]
                if not po.get('package') or not pins or len(set(pins)) != len(pins) or any(not x for x in pins):
                    raise ValueError(f'Pinout of {part["mpn"]} needs a package and unique pin numbers')
                if po.get('pin_count') is not None and int(po['pin_count']) != len(pins):
                    raise ValueError(f'Pinout of {part["mpn"]} {po["package"]}: pin_count does not match the pin table')
        for m in pack.get('markings', []):
            cite(m, f'Marking {m.get("code")!r}')
            if not norm_code(m.get('code', '')) or not str(m.get('mpn', '')).strip():
                raise ValueError('Marking needs a code and the MPN it maps to')
        for d in pack.get('documents', []):
            cite(d, 'Document excerpt')
        return pid

    def import_pack(self, pack_or_path, replace=False):
        raw = None
        if isinstance(pack_or_path, (str, Path)):
            path = Path(pack_or_path)
            if path.stat().st_size > MAX_PACK_BYTES:
                raise ValueError('Knowledge pack is too large')
            raw = path.read_bytes(); pack = json.loads(raw.decode('utf-8'))
        else:
            pack = pack_or_path; raw = json.dumps(pack, sort_keys=True).encode()
        pid = self.validate_pack(pack)
        if self.db.execute('SELECT 1 FROM packs WHERE id=?', (pid,)).fetchone():
            if not replace:
                raise ValueError(f'Pack {pid!r} already imported; remove it first or import with replace')
            self.remove_pack(pid)
        q = lambda sid: f'{pid}:{sid}'
        with self.db:
            self.db.execute('INSERT INTO packs VALUES(?,?,?,?,?)', (pid, str(pack.get('name', pid)), hashlib.sha256(raw).hexdigest(),
                                                                    datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(), PACK_VERSION))
            for s in pack.get('sources', []):
                self.db.execute('INSERT INTO sources VALUES(?,?,?,?,?,?,?,?,?,?)', (q(s['id']), pid, s['title'], s.get('publisher', ''), s.get('url', ''), s['licence'],
                                                                                   s.get('revision', ''), s.get('sha256', ''), s.get('reviewer', ''), s.get('reviewed', '')))
            for part in pack.get('parts', []):
                cur = self.db.execute('INSERT INTO parts(pack,mpn,mpn_norm,manufacturer,category,description) VALUES(?,?,?,?,?,?)',
                                      (pid, part['mpn'], norm_code(part['mpn']), part.get('manufacturer', ''), part.get('category', ''), part.get('description', '')))
                for po in part.get('pinouts', []):
                    c2 = self.db.execute('INSERT INTO pinouts(part_id,package,package_norm,pin_count,source_id,page) VALUES(?,?,?,?,?,?)',
                                         (cur.lastrowid, po['package'], norm_package(po['package']), len(po['pins']), q(po['source']), str(po.get('page', ''))))
                    self.db.executemany('INSERT INTO pins VALUES(?,?,?,?)', [(c2.lastrowid, str(x['pin']), x.get('name', ''), x.get('function', '')) for x in po['pins']])
            for m in pack.get('markings', []):
                self.db.execute('INSERT INTO markings(pack,code,code_norm,package,package_norm,mpn,manufacturer,source_id,page,note) VALUES(?,?,?,?,?,?,?,?,?,?)',
                                (pid, m['code'], norm_code(m['code']), m.get('package', ''), norm_package(m.get('package')), m['mpn'], m.get('manufacturer', ''),
                                 q(m['source']), str(m.get('page', '')), m.get('note', '')))
            for d in pack.get('documents', []):
                self.db.execute('INSERT INTO documents(pack,source_id,page,text) VALUES(?,?,?,?)', (pid, q(d['source']), str(d.get('page', '')), d['text']))
        return self.stats(pid)

    def remove_pack(self, pid):
        with self.db:
            ids = [r[0] for r in self.db.execute('SELECT id FROM parts WHERE pack=?', (pid,))]
            for part_id in ids:
                for (po,) in self.db.execute('SELECT id FROM pinouts WHERE part_id=?', (part_id,)).fetchall():
                    self.db.execute('DELETE FROM pins WHERE pinout_id=?', (po,))
                self.db.execute('DELETE FROM pinouts WHERE part_id=?', (part_id,))
            for table in ('parts', 'markings', 'sources', 'documents'):
                self.db.execute(f'DELETE FROM {table} WHERE pack=?', (pid,))
            self.db.execute('DELETE FROM packs WHERE id=?', (pid,))

    def packs(self):
        return [dict(r) for r in self.db.execute('SELECT * FROM packs ORDER BY id')]

    def stats(self, pid=None):
        w, a = ('WHERE pack=?', (pid,)) if pid else ('', ())
        count = lambda t: self.db.execute(f'SELECT COUNT(*) FROM {t} {w}', a).fetchone()[0]
        pinouts = self.db.execute('SELECT COUNT(*) FROM pinouts JOIN parts ON parts.id=pinouts.part_id ' + w.replace('pack', 'parts.pack'), a).fetchone()[0]
        return {'parts': count('parts'), 'pinouts': pinouts, 'markings': count('markings'), 'sources': count('sources'), 'documents': count('documents')}

    # --- lookup -------------------------------------------------------------
    def citation(self, source_id, page=''):
        s = self.db.execute('SELECT * FROM sources WHERE id=?', (source_id,)).fetchone()
        if not s:
            return {'source': source_id, 'page': page, 'title': 'unknown source'}
        return {'source': source_id, 'title': s['title'], 'publisher': s['publisher'], 'revision': s['revision'], 'page': page,
                'licence': s['licence'], 'url': s['url'], 'reviewer': s['reviewer']}

    def lookup_marking(self, code, package=None, pin_count=None):
        """Ranked candidates for a marking code. Package/pin-count act as filters.

        Each candidate: mpn, manufacturer, package, match ('exact' or 'ocr-variant'),
        read_as (the code that matched), package_match (True/False/None),
        pin_count_match, citation. Candidates whose package contradicts the given
        package are returned in 'excluded' rather than mixed in.
        """
        code_n = norm_code(code)
        if not code_n:
            return {'query': code, 'candidates': [], 'excluded': []}
        pkg_n = norm_package(package) if package else None
        rows = [(r, 'exact') for r in self.db.execute('SELECT * FROM markings WHERE code_norm=?', (code_n,))]
        variants = ocr_variants(code_n)
        if variants:
            qmarks = ','.join('?' * len(variants))
            rows += [(r, 'ocr-variant') for r in self.db.execute(f'SELECT * FROM markings WHERE code_norm IN ({qmarks})', variants)]
        cands, excluded = [], []
        for r, match in rows:
            counts = self.pin_counts(r['mpn'], r['package'])
            c = {'mpn': r['mpn'], 'manufacturer': r['manufacturer'], 'package': r['package'], 'match': match, 'read_as': r['code'],
                 'package_match': (r['package_norm'] == pkg_n) if pkg_n and r['package_norm'] else None,
                 'pin_count_match': (int(pin_count) in counts) if pin_count and counts else None,
                 'note': r['note'], 'citation': self.citation(r['source_id'], r['page'])}
            (excluded if c['package_match'] is False or c['pin_count_match'] is False else cands).append(c)
        rank = lambda c: (c['match'] != 'exact', c['package_match'] is not True, c['pin_count_match'] is not True, c['mpn'])
        return {'query': code, 'candidates': sorted(cands, key=rank), 'excluded': sorted(excluded, key=rank)}

    def pin_counts(self, mpn, package=''):
        sql = 'SELECT DISTINCT pinouts.pin_count FROM pinouts JOIN parts ON parts.id=pinouts.part_id WHERE parts.mpn_norm=?'
        args = [norm_code(mpn)]
        if package:
            sql += ' AND pinouts.package_norm=?'; args.append(norm_package(package))
        return {r[0] for r in self.db.execute(sql, args)}

    def pinouts(self, mpn, package=None):
        """All cited pin tables for an MPN (optionally one package) plus detected conflicts."""
        sql = ('SELECT pinouts.*, parts.mpn, parts.manufacturer FROM pinouts JOIN parts ON parts.id=pinouts.part_id WHERE parts.mpn_norm=?')
        args = [norm_code(mpn)]
        if package:
            sql += ' AND pinouts.package_norm=?'; args.append(norm_package(package))
        tables = []
        for po in self.db.execute(sql, args).fetchall():
            pins = [dict(r) for r in self.db.execute('SELECT pin,name,function FROM pins WHERE pinout_id=? ORDER BY rowid', (po['id'],))]
            tables.append({'mpn': po['mpn'], 'manufacturer': po['manufacturer'], 'package': po['package'], 'pin_count': po['pin_count'],
                           'pins': pins, 'citation': self.citation(po['source_id'], po['page'])})
        conflicts = []
        by_pkg = {}
        for t in tables:
            by_pkg.setdefault(norm_package(t['package']), []).append(t)
        for pkg, ts in by_pkg.items():
            for a, b in itertools.combinations(ts, 2):
                na = {p['pin']: p['name'].upper() for p in a['pins']}; nb = {p['pin']: p['name'].upper() for p in b['pins']}
                diff = sorted(k for k in set(na) | set(nb) if na.get(k) != nb.get(k))
                if diff:
                    conflicts.append({'package': a['package'], 'pins': diff, 'sources': [a['citation']['title'], b['citation']['title']]})
        return {'mpn': mpn, 'tables': tables, 'conflicts': conflicts}

    def search(self, text, limit=20):
        text = str(text).strip()
        if not text:
            return []
        if self.fts:
            terms = ' '.join('"' + t.replace('"', '') + '"' for t in text.split())
            rows = self.db.execute('SELECT source_id, page, snippet(documents, 3, "[", "]", " … ", 12) AS snip FROM documents WHERE documents MATCH ? ORDER BY rank LIMIT ?', (terms, limit))
        else:
            rows = self.db.execute('SELECT source_id, page, substr(text, 1, 200) AS snip FROM documents WHERE text LIKE ? LIMIT ?', (f'%{text}%', limit))
        return [{'snippet': r['snip'], 'citation': self.citation(r['source_id'], r['page'])} for r in rows]

    def context_for(self, marking='', mpn='', package=None, pin_count=None, max_chars=6000):
        """Cited reference text for a local AI prompt (retrieval-augmented, still unverified)."""
        out = []
        if marking:
            r = self.lookup_marking(marking, package, pin_count)
            for c in r['candidates'][:8]:
                ci = c['citation']
                out.append(f"- Marking {c['read_as']} ({c['match']}) -> {c['mpn']} {c['manufacturer']} {c['package']} [source: {ci['title']} {ci.get('revision','')} p.{ci['page']}]")
        for m in ([mpn] if mpn else []):
            po = self.pinouts(m, package)
            for t in po['tables'][:4]:
                ci = t['citation']
                out.append(f"- Pinout {t['mpn']} {t['package']}: " + ', '.join(f"{p['pin']}={p['name']}" for p in t['pins']) + f" [source: {ci['title']} p.{ci['page']}]")
            for c in po['conflicts']:
                out.append(f"- CONFLICT: sources disagree on {c['package']} pins {', '.join(c['pins'])} ({' vs '.join(c['sources'])}); do not assume either is correct")
        text = '\n'.join(out)
        return text[:max_chars]


def pdf_to_documents(pdf_path, source_id, max_pages=2000):
    """Extract per-page text from a user-supplied PDF datasheet (requires optional pypdf)."""
    try:
        from pypdf import PdfReader
    except ImportError as e:
        raise RuntimeError('Install pypdf (requirements-vision.txt) to extract datasheet text') from e
    reader = PdfReader(str(pdf_path))
    docs = []
    for i, page in enumerate(reader.pages[:max_pages], 1):
        text = (page.extract_text() or '').strip()
        if text:
            docs.append({'source': source_id, 'page': str(i), 'text': text})
    return docs
