# Local engineering knowledgebase

Studio keeps an offline SQLite knowledgebase of component markings, pinouts and datasheet text. It lives outside every project and outside this repository:

- Windows: `%APPDATA%\PCBStudio\knowledge.sqlite`
- Linux: `$XDG_DATA_HOME/pcb-studio/knowledge.sqlite` (usually `~/.local/share/pcb-studio/knowledge.sqlite`)
- Override with the environment variable `PCB_STUDIO_KB=/path/to/file.sqlite`.

Nothing is downloaded automatically and no datasheets or catalogues are bundled. You add only material you are authorized to use.

## Ways to add knowledge (Library tab)
1. **Import pack…** — a JSON knowledge pack (format below). Every fact must cite a source with a licence statement, otherwise the import is refused.
2. **Datasheet PDF…** — indexes the text of each page for full-text search with page citations (needs `pypdf`). Pinouts and marking codes are NOT extracted automatically; add them through a reviewed pack.
3. **Packs…** — list (with file SHA-256) and remove imported packs.

## How lookups behave
- **Look up** takes the marking and package of the selected component. Exact code matches rank first, then common OCR confusions (0/O/D, 1/I/L, 5/S, 8/B, 2/Z, 6/G). Candidates whose package or pin count contradicts the component are listed separately (✗) instead of mixed in.
- The same marking code is used by unrelated parts. A lookup never identifies a part; **Set as candidate identification** records the chosen MPN with its citation and status `candidate`.
- **Show pinouts** lists every cited pin table for the MPN/package and reports conflicts between sources. Applied pin names are shown with `?` until the identification is confirmed.
- **Confirm identification…** requires written evidence. Identification and pin names never create or change connections.
- With "Include cited knowledgebase references" ticked, the local AI prompt and external agent handover include the cited candidates and any conflicts (retrieval-augmented prompting, AI_TRAINING_PLAN level 2).

## Knowledge pack format (version 1)
```json
{
  "format": "pcb-studio-knowledge-pack",
  "version": 1,
  "id": "my-pack-2026-12",
  "name": "Human-readable name",
  "sources": [
    {"id": "ds1", "title": "Manufacturer XYZ123 datasheet", "publisher": "Manufacturer", "revision": "Rev. C",
     "url": "https://…", "licence": "How you may use it", "sha256": "of the document, optional",
     "reviewer": "who checked the entries", "reviewed": "2026-12-11"}
  ],
  "parts": [
    {"mpn": "XYZ123", "manufacturer": "Manufacturer", "category": "LDO", "description": "…",
     "pinouts": [{"package": "SOT-23", "source": "ds1", "page": "3",
                  "pins": [{"pin": "1", "name": "GND"}, {"pin": "2", "name": "VOUT"}, {"pin": "3", "name": "VIN"}]}]}
  ],
  "markings": [{"code": "L33", "package": "SOT-23", "mpn": "XYZ123", "manufacturer": "Manufacturer", "source": "ds1", "page": "1", "note": ""}],
  "documents": [{"source": "ds1", "page": "1", "text": "Page text for search"}]
}
```
Rules enforced on import: unique source ids, title and licence required, every pinout/marking/document cites a known source, pin numbers unique, `pin_count` (if given) equals the pin table length. Conflicting tables from different sources are kept and reported.

`examples/knowledge/example-pack.json` demonstrates the format with **fictional** parts only. Do not use it for real identification.
