"""Tkinter desktop workbench. All engineering logic lives in core.py / geometry.py."""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import uuid, threading, json
from PIL import Image, ImageTk, ImageOps
from . import core, verification, ai, geometry, knowledge, netlist, instruments, kicad_sch, boardview, cloud, __version__
from . import proposals as aiprop, analysis, report
from .history import History
from .setup import show_setup

Image.MAX_IMAGE_PIXELS = 130_000_000
MAX_IMPORT_PIXELS = 80_000_000
STATE_COLOURS = {'quarantined': '#d98b1f', 'electrical': '#53e59a', 'visual': '#efb74f', 'inferred': '#c79bff', 'unknown': '#9aa7a2'}
MODES = {
    'part': 'Click image to add a component',
    'pin': 'Click image to locate a pin of the selected component',
    'move': 'Click image to move the selected component marker',
    'landmark': 'Click image to place the selected landmark on this side (or create a new one)',
    'calibrate': 'Click two points a known distance apart',
}


class Studio(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f'PCB Reverse Engineering Studio | {__version__} Alpha'); self.geometry('1400x880'); self.minsize(1000, 620)
        self.p = core.new_project(); self.folder = None; self.disk_rev = None; self.side = tk.StringVar(value='front')
        self.zoom = 1.0; self.photo = None; self.click_mode = 'part'; self.dirty = False; self.busy = False
        self.history = History(); self._img_cache = (None, None); self._calib_first = None; self._render_pending = False
        self.iw = self.ih = 0; self.s = 1.0; self.kb = None; self.proposals = []; self.lookup_results = []; self.session_keys = {}
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        st = ttk.Style(self); st.theme_use('clam'); st.configure('TButton', padding=5)
        st.configure('Header.TLabel', font=('TkDefaultFont', 18, 'bold'), foreground='#155c42'); st.configure('Treeview', rowheight=24)
        self._menus(); self._toolbar(); self._body()
        self.status = tk.StringVar(value='Ready • no network calls unless explicitly requested')
        ttk.Label(self, textvariable=self.status, padding=6).pack(fill='x')
        for seq, fn in [('<Control-z>', self.undo), ('<Control-y>', self.redo), ('<Control-Shift-Z>', self.redo), ('<Control-s>', lambda e=None: self.save())]:
            self.bind_all(seq, lambda e, f=fn: f())
        self.set_mode('part'); self.refresh()
        self.after(50, self._initial_sashes)

    def _initial_sashes(self):
        try:
            w = self.pan.winfo_width()
            if w > 900: self.pan.sashpos(0, 270); self.pan.sashpos(1, w - 440)
        except tk.TclError:
            pass

    # --- layout -----------------------------------------------------------
    def _menus(self):
        menu = tk.Menu(self)
        fm = tk.Menu(menu, tearoff=False)
        for label, fn in [('New…', self.new), ('Open project…', self.open), ('Save', self.save), ('Import photo…', self.import_image),
                          ('Stitch two photos…', self.stitch), ('Export…', self.export)]:
            fm.add_command(label=label, command=fn)
        fm.add_separator(); fm.add_command(label='Exit', command=self.close_app); menu.add_cascade(label='File', menu=fm)
        em = tk.Menu(menu, tearoff=False)
        em.add_command(label='Undo', accelerator='Ctrl+Z', command=self.undo); em.add_command(label='Redo', accelerator='Ctrl+Y', command=self.redo)
        em.add_separator(); em.add_command(label='Edit selected component…', command=self.edit_part); em.add_command(label='Move selected component (click)', command=lambda: self.set_mode('move'))
        menu.add_cascade(label='Edit', menu=em)
        tm = tk.Menu(menu, tearoff=False); tm.add_command(label='Training studio…', command=self.training_studio)
        tm.add_command(label='Open in browser (local web UI)', command=self.open_web)
        menu.add_cascade(label='Tools', menu=tm)
        hm = tk.Menu(menu, tearoff=False); hm.add_command(label='Setup & Downloads', command=lambda: show_setup(self)); hm.add_command(label='Workflow', command=self.help)
        menu.add_cascade(label='Help', menu=hm); self.config(menu=menu)

    def _toolbar(self):
        top = ttk.Frame(self, padding=(10, 8)); top.pack(fill='x')
        ttk.Label(top, text='PCB REVERSE ENGINEERING STUDIO', style='Header.TLabel').pack(side='left')
        ttk.Label(top, text='OPEN SOURCE / LOCAL FIRST', foreground='#55756a').pack(side='right')
        bar = ttk.Frame(self, padding=(10, 0, 10, 6)); bar.pack(fill='x')
        for t, f in [('New', self.new), ('Open', self.open), ('Save', self.save), ('Import photo', self.import_image), ('Export', self.export),
                     ('Undo', self.undo), ('Redo', self.redo), ('Setup', lambda: show_setup(self))]:
            ttk.Button(bar, text=t, command=f, width=len(t) + 2).pack(side='left', padx=1)
        bar = ttk.Frame(self, padding=(10, 0, 10, 6)); bar.pack(fill='x')
        ttk.Label(bar, text='Side:').pack(side='left', padx=(0, 4))
        cb = ttk.Combobox(bar, textvariable=self.side, values=list(core.SIDES), state='readonly', width=7); cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda e: self.side_changed())
        for t, f in [('⟲', lambda: self.rotate(90)), ('⟳', lambda: self.rotate(-90)), ('Mirror', self.toggle_mirror),
                     ('−', lambda: self.scale(.8)), ('+', lambda: self.scale(1.25)), ('Fit', self.fit),
                     ('OCR crop', self.ocr), ('Trace candidates', self.trace_candidates)]:
            ttk.Button(bar, text=t, command=f, width=len(t) + 2 if len(t) > 2 else 3).pack(side='left', padx=1)
        self.ghost_bar = bar
        self.ghost = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='Show other side (registered)', variable=self.ghost, command=self.draw_overlay).pack(side='left', padx=8)

    def _body(self):
        pan = ttk.Panedwindow(self, orient='horizontal'); pan.pack(fill='both', expand=True, padx=10); self.pan = pan
        left = ttk.Frame(pan, padding=5); middle = ttk.Frame(pan); right = ttk.Frame(pan, padding=5)
        pan.add(left, weight=1); pan.add(middle, weight=4); pan.add(right, weight=2)
        ttk.Label(left, text='PROJECT / COMPONENTS', font=('TkDefaultFont', 11, 'bold')).pack(anchor='w', pady=4)
        self.title_label = ttk.Label(left, text='Untitled'); self.title_label.pack(anchor='w')
        self.parts = ttk.Treeview(left, columns=('side', 'kind', 'mark'), show='tree headings', selectmode='browse', height=8)
        for c, t, w in [('#0', 'Ref', 55), ('side', 'Side', 45), ('kind', 'Type', 80), ('mark', 'Marking', 90)]:
            self.parts.heading(c, text=t); self.parts.column(c, width=w)
        self.parts.pack(fill='both', expand=True); self.parts.bind('<<TreeviewSelect>>', lambda e: (self.draw_overlay(), self.update_library_panel()))
        self.parts.bind('<Double-1>', lambda e: self.edit_part())
        for t, m in [('Add component (click image)', 'part'), ('Locate pin (click image)', 'pin'), ('Move component (click image)', 'move')]:
            ttk.Button(left, text=t, command=lambda m=m: self.set_mode(m)).pack(fill='x', pady=2)
        ttk.Button(left, text='Edit selected component…', command=self.edit_part).pack(fill='x', pady=2)
        ttk.Button(left, text='Delete selected component', command=self.delete_part).pack(fill='x', pady=2)
        ttk.Label(left, text='DETECTION PROPOSALS', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w', pady=(8, 2))
        self.prop_list = tk.Listbox(left, height=4, exportselection=False); self.prop_list.pack(fill='x')
        self.prop_list.bind('<<ListboxSelect>>', lambda e: self.draw_overlay())
        row = ttk.Frame(left); row.pack(fill='x', pady=2)
        ttk.Button(row, text='Detect', command=self.detect_components).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Accept…', command=self.accept_proposal).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Clear', command=self.clear_proposals).pack(side='left')

        head = ttk.Frame(middle); head.pack(fill='x')
        self.mode_label = ttk.Label(head, padding=5, foreground='#155c42'); self.mode_label.pack(side='left')
        legend = tk.Canvas(head, height=18, width=480, highlightthickness=0, bg=self.cget('bg')); legend.pack(side='right')
        x = 4
        for state in ('electrical', 'visual', 'inferred', 'unknown'):
            legend.create_line(x, 9, x + 22, 9, fill=STATE_COLOURS[state], width=3, dash=() if state == 'electrical' else (5, 3))
            legend.create_text(x + 26, 9, text=core.STATE_LABELS[state].split(' (')[0].replace(' candidate', ''), anchor='w', font=('TkDefaultFont', 9)); x += 100
        cf = ttk.Frame(middle); cf.pack(fill='both', expand=True)
        self.canvas = tk.Canvas(cf, bg='#14251f', highlightthickness=0)
        xs = ttk.Scrollbar(cf, orient='horizontal', command=self._xview); ys = ttk.Scrollbar(cf, orient='vertical', command=self._yview)
        self.canvas.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        xs.pack(side='bottom', fill='x'); ys.pack(side='right', fill='y'); self.canvas.pack(fill='both', expand=True)
        self.canvas.bind('<Button-1>', self.click)
        self.canvas.bind('<ButtonPress-2>', lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind('<B2-Motion>', lambda e: (self.canvas.scan_dragto(e.x, e.y, gain=1), self.schedule_render()))
        self.canvas.bind('<ButtonPress-3>', lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind('<B3-Motion>', lambda e: (self.canvas.scan_dragto(e.x, e.y, gain=1), self.schedule_render()))
        self.canvas.bind('<MouseWheel>', lambda e: self.scale(1.15 if e.delta > 0 else 1 / 1.15, e))
        self.canvas.bind('<Button-4>', lambda e: self.scale(1.15, e)); self.canvas.bind('<Button-5>', lambda e: self.scale(1 / 1.15, e))
        self.canvas.bind('<Configure>', lambda e: self.redraw())
        self.canvas.bind('<Motion>', self.motion)

        nb = ttk.Notebook(right); nb.pack(fill='both', expand=True)
        tabs = {name: ttk.Frame(nb, padding=6) for name in ('Nets', 'Verify', 'Measurements', 'Alignment', 'Library', 'AI assistant', 'Analysis')}
        for name, fr in tabs.items():
            nb.add(fr, text=name)
        self._nets_tab(tabs['Nets']); self._verify_tab(tabs['Verify']); self._meas_tab(tabs['Measurements']); self._align_tab(tabs['Alignment']); self._library_tab(tabs['Library']); self._ai_tab(tabs['AI assistant']); self._analysis_tab(tabs['Analysis'])

    def _nets_tab(self, nt):
        self.net_tree = ttk.Treeview(nt, columns=('state',), show='tree headings', height=12)
        self.net_tree.heading('#0', text='Connection'); self.net_tree.heading('state', text='Evidence')
        self.net_tree.column('#0', width=160); self.net_tree.column('state', width=150); self.net_tree.pack(fill='both', expand=True)
        self.net_tree.bind('<<TreeviewSelect>>', lambda e: self.draw_overlay())
        for t, f in [('Add connection', self.connection), ('Change evidence state…', self.change_state), ('Delete selected connection', self.delete_connection),
                     ('View verified nets', self.show_nets), ('Connectivity report', self.show_report),
                     ('Find visible copper links (this side)…', self.copper_links), ('Compare with CAD netlist…', self.compare_cad),
                     ('Compare with boardview (.brd)…', self.compare_brd), ('Engineering rule check (ERC)', self.show_erc), ('KiCad round-trip check', self.kicad_check)]:
            ttk.Button(nt, text=t, command=f).pack(fill='x', pady=2)
        ttk.Label(nt, text='Only verified (electrical) links merge nets.\nVisual, inferred and unknown records stay separate; AI links remain candidates.', wraplength=290).pack(pady=4)

    def _meas_tab(self, mt):
        self.meas = ttk.Treeview(mt, columns=('value',), show='tree headings', height=12)
        self.meas.heading('#0', text='Test'); self.meas.heading('value', text='Reading'); self.meas.column('#0', width=180); self.meas.column('value', width=100)
        self.meas.pack(fill='both', expand=True)
        ttk.Button(mt, text='Add measurement', command=self.measure).pack(fill='x', pady=3); ttk.Button(mt, text='View conditions', command=self.show_measure).pack(fill='x')
        ttk.Button(mt, text='Import instrument CSV…', command=self.import_instrument).pack(fill='x', pady=3)
        ttk.Button(mt, text='Retract selected reading…', command=self.retract_measurement).pack(fill='x')
        ttk.Label(mt, text='Resistance, continuity, diode and capacitance readings are accepted only with the board unpowered and discharged.', wraplength=290, foreground='#55756a').pack(anchor='w')

    def _verify_tab(self, vt):
        ttk.Label(vt, text='Verification queue (most actionable first)', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w')
        self.queue = ttk.Treeview(vt, columns=('kind',), show='tree headings', height=10, selectmode='browse')
        self.queue.heading('#0', text='Item'); self.queue.heading('kind', text='Kind'); self.queue.column('#0', width=250); self.queue.column('kind', width=80)
        self.queue.pack(fill='both', expand=True); self.queue.bind('<<TreeviewSelect>>', lambda e: self.show_queue_item())
        self.queue_text = tk.Text(vt, height=8, wrap='word'); self.queue_text.pack(fill='x', pady=4)
        for t, f in [('Record measurement for this item…', self.queue_measure), ('Change evidence state…', self.queue_change_state)]:
            ttk.Button(vt, text=t, command=f).pack(fill='x', pady=2)
        self.queue_items = []
    def _align_tab(self, at):
        ttk.Label(at, text='Front/back landmarks', font=('TkDefaultFont', 10, 'bold')).pack(anchor='w')
        self.lm_tree = ttk.Treeview(at, columns=('front', 'back', 'res'), show='tree headings', height=8, selectmode='browse')
        for c, t, w in [('#0', 'Landmark', 120), ('front', 'Front', 45), ('back', 'Back', 45), ('res', 'Residual', 75)]:
            self.lm_tree.heading(c, text=t); self.lm_tree.column(c, width=w)
        self.lm_tree.pack(fill='both', expand=True)
        ttk.Button(at, text='Place landmark (click image)', command=lambda: self.set_mode('landmark')).pack(fill='x', pady=2)
        ttk.Button(at, text='New landmark', command=self.new_landmark).pack(fill='x', pady=2)
        ttk.Button(at, text='Delete selected landmark', command=self.delete_landmark).pack(fill='x', pady=2)
        row = ttk.Frame(at); row.pack(fill='x', pady=2)
        self.reg_model = tk.StringVar(value='similarity')
        ttk.Combobox(row, textvariable=self.reg_model, values=['similarity', 'affine'], state='readonly', width=10).pack(side='left')
        ttk.Button(row, text='Compute registration', command=self.compute_registration).pack(side='left', fill='x', expand=True, padx=(4, 0))
        ttk.Button(at, text='Calibrate scale (two clicks)', command=lambda: self.set_mode('calibrate')).pack(fill='x', pady=2)
        self.reg_text = tk.StringVar(); ttk.Label(at, textvariable=self.reg_text, wraplength=300, justify='left').pack(anchor='w', pady=4)
        ttk.Label(at, text='Use 4+ landmarks spread over the board (mounting holes, through-hole pads, vias). '
                  'Leave-one-out error predicts how far a projected point may be from its true position.', wraplength=300, foreground='#55756a').pack(anchor='w')

    def _library_tab(self, lt):
        self.kb_label = tk.StringVar(value='Knowledgebase: not opened')
        ttk.Label(lt, textvariable=self.kb_label, wraplength=300, foreground='#55756a').pack(anchor='w')
        row = ttk.Frame(lt); row.pack(fill='x', pady=2)
        ttk.Button(row, text='Import pack…', command=self.kb_import).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Datasheet PDF…', command=self.kb_import_pdf).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Packs…', command=self.kb_packs).pack(side='left')
        self.lib_part = tk.StringVar(value='Select a component'); ttk.Label(lt, textvariable=self.lib_part, font=('TkDefaultFont', 10, 'bold'), wraplength=300).pack(anchor='w', pady=(6, 2))
        row = ttk.Frame(lt); row.pack(fill='x')
        ttk.Label(row, text='Marking').pack(side='left'); self.lib_mark = tk.StringVar(); ttk.Entry(row, textvariable=self.lib_mark, width=10).pack(side='left', padx=2)
        ttk.Label(row, text='Package').pack(side='left'); self.lib_pkg = tk.StringVar(); ttk.Entry(row, textvariable=self.lib_pkg, width=9).pack(side='left', padx=2)
        row = ttk.Frame(lt); row.pack(fill='x', pady=2)
        ttk.Button(row, text='OCR marking', command=self.ocr).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Look up', command=self.kb_lookup).pack(side='left', fill='x', expand=True)
        self.lib_tree = ttk.Treeview(lt, columns=('pkg', 'match', 'src'), show='tree headings', height=6, selectmode='browse')
        for c, t, w in [('#0', 'MPN', 110), ('pkg', 'Package', 60), ('match', 'Match', 70), ('src', 'Source', 90)]:
            self.lib_tree.heading(c, text=t); self.lib_tree.column(c, width=w)
        self.lib_tree.pack(fill='both', expand=True)
        for t, f in [('Set as candidate identification', self.kb_set_candidate), ('Show pinouts / apply pin names…', self.kb_pinouts),
                     ('Confirm identification…', self.confirm_ident), ('Clear identification', self.clear_ident)]:
            ttk.Button(lt, text=t, command=f).pack(fill='x', pady=1)
        row = ttk.Frame(lt); row.pack(fill='x', pady=(6, 2))
        self.kb_query = tk.StringVar(); ttk.Entry(row, textvariable=self.kb_query).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Search datasheets', command=self.kb_search).pack(side='left')
        ttk.Label(lt, text='Lookups give cited candidates only. Same marking codes are used by different parts; confirm with package, logo, circuit context and the datasheet.',
                  wraplength=300, foreground='#55756a').pack(anchor='w')

    def _ai_tab(self, at):
        row = ttk.Frame(at); row.pack(fill='x')
        ttk.Label(row, text='Local model').pack(side='left'); self.model = tk.StringVar(value='')
        self.model_box = ttk.Combobox(row, textvariable=self.model, width=22); self.model_box.pack(side='left', fill='x', expand=True, padx=2)
        ttk.Button(row, text='Refresh', command=self.refresh_models).pack(side='left')
        self.local_state = tk.StringVar(value='Local AI: not checked'); ttk.Label(at, textvariable=self.local_state, foreground='#55756a', wraplength=300).pack(anchor='w')
        row = ttk.Frame(at); row.pack(fill='x')
        ttk.Button(row, text='Download model…', command=self.pull_model).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Setup help', command=lambda: show_setup(self)).pack(side='left', fill='x', expand=True)
        ttk.Label(at, text='Question / engineering task').pack(anchor='w')
        self.question = tk.Text(at, height=4, wrap='word'); self.question.insert('1.0', 'Review the components and propose the next safe verification checks.'); self.question.pack(fill='x')
        self.include = tk.BooleanVar(value=False); ttk.Checkbutton(at, text='Include PCB photos', variable=self.include).pack(anchor='w')
        self.include_refs = tk.BooleanVar(value=True); ttk.Checkbutton(at, text='Include cited knowledgebase references', variable=self.include_refs).pack(anchor='w')
        row = ttk.Frame(at); row.pack(fill='x')
        ttk.Button(row, text='Ask local model', command=self.ask).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Ask cloud AI…', command=self.ask_cloud).pack(side='left', fill='x', expand=True)
        row = ttk.Frame(at); row.pack(fill='x')
        ttk.Button(row, text='Export agent task', command=self.handover).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Import agent answer', command=self.import_review).pack(side='left', fill='x', expand=True)
        ttk.Button(at, text='Cloud AI settings & keys…', command=self.cloud_settings).pack(fill='x', pady=(2, 0))
        ttk.Label(at, text='AI proposals awaiting review').pack(anchor='w', pady=(6, 0))
        self.ai_tree = ttk.Treeview(at, columns=('kind', 'origin'), show='tree headings', height=6, selectmode='browse')
        self.ai_tree.heading('#0', text='Proposal'); self.ai_tree.heading('kind', text='Kind'); self.ai_tree.heading('origin', text='From')
        self.ai_tree.column('#0', width=170); self.ai_tree.column('kind', width=70); self.ai_tree.column('origin', width=80); self.ai_tree.pack(fill='x')
        self.ai_tree.bind('<<TreeviewSelect>>', lambda e: self.show_ai_proposal())
        row = ttk.Frame(at); row.pack(fill='x')
        ttk.Button(row, text='Accept as candidate…', command=lambda: self.decide_ai(True)).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Reject…', command=lambda: self.decide_ai(False)).pack(side='left', fill='x', expand=True)
        self.ai_text = tk.Text(at, height=8, wrap='word'); self.ai_text.pack(fill='both', expand=True)
        ttk.Label(at, text='AI output is never verified. Accepted proposals become visual/inferred/unknown candidates (source "ai").', wraplength=300, foreground='#55756a').pack(pady=3)

    def _analysis_tab(self, t):
        row = ttk.Frame(t); row.pack(fill='x')
        ttk.Button(row, text='Analyse verified circuit', command=self.run_analysis).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Save report…', command=self.save_report).pack(side='left', fill='x', expand=True)
        self.an_text = tk.Text(t, height=14, wrap='word'); self.an_text.pack(fill='both', expand=True, pady=3)
        ttk.Label(t, text='Diagnosis log').pack(anchor='w')
        self.diag_tree = ttk.Treeview(t, columns=('hazard', 'status'), show='tree headings', height=5, selectmode='browse')
        self.diag_tree.heading('#0', text='Symptom'); self.diag_tree.heading('hazard', text='Hazard'); self.diag_tree.heading('status', text='Status')
        self.diag_tree.column('#0', width=170); self.diag_tree.column('hazard', width=80); self.diag_tree.column('status', width=70); self.diag_tree.pack(fill='x')
        self.diag_tree.bind('<<TreeviewSelect>>', lambda e: self.show_diagnosis())
        row = ttk.Frame(t); row.pack(fill='x')
        ttk.Button(row, text='New entry…', command=self.diagnosis_dialog).pack(side='left', fill='x', expand=True)
        ttk.Button(row, text='Record outcome…', command=self.diagnosis_outcome).pack(side='left', fill='x', expand=True)
        ttk.Label(t, text='Analysis uses verified links only; blocks are hypotheses with the checks that would confirm them.', wraplength=300, foreground='#55756a').pack(pady=3)

    # --- helpers ---------------------------------------------------------
    def error(self, e): messagebox.showerror('PCB Studio', str(e), parent=self)
    def askstr(self, t, p, initial=''): return simpledialog.askstring(t, p, initialvalue=initial, parent=self)
    def guard(self): return not self.dirty or messagebox.askyesno('Unsaved edits', 'Discard unsaved edits?', parent=self)

    def mutate(self, label, fn, *args):
        """Run a core mutation with an undo checkpoint. Returns fn's result or None on error."""
        self.history.checkpoint(self.p, label)
        try:
            out = fn(self.p, *args)
        except Exception as e:
            self.history.discard_last(); self.error(e); return None
        self.changed(); return out if out is not None else True

    def undo(self):
        self.p, label = self.history.undo(self.p)
        if label is not None:
            self.changed(); self.status.set(f'Undid: {label}')

    def redo(self):
        self.p, label = self.history.redo(self.p)
        if label is not None:
            self.changed(); self.status.set(f'Redid: {label}')

    # --- project ---------------------------------------------------------
    def new(self):
        if self.busy or not self.guard(): return
        n = self.askstr('New project', 'Board/project name:', 'Untitled')
        if n is None: return
        f = filedialog.askdirectory(title='Select an empty project folder')
        if not f: return
        if (Path(f) / 'project.json').exists(): return self.error('Project already exists in this folder')
        self.p = core.new_project(n); self.folder = Path(f); self.disk_rev = None; self.history.clear(); self.dirty = True; self.save(); self.refresh()

    def open(self, folder=None):
        if self.busy or not self.guard(): return
        f = folder or filedialog.askdirectory(title='Open project folder')
        if not f: return
        try:
            self.p, self.disk_rev = core.load_with_revision(f); self.folder = Path(f); self.history.clear(); self.dirty = False; self.zoom = 1.0
            for side, name in self.p['images'].items():
                if side not in self.p['image_meta'] and (self.folder / name).is_file():
                    with Image.open(self.folder / name) as im:
                        core.backfill_image_meta(self.p, self.folder, side, *im.size)
                    self.dirty = True
            self.refresh()
            problems = core.verify_images(self.p, self.folder)
            if problems:
                messagebox.showwarning('Source image check', 'Annotations may not match the stored photographs:\n' + '\n'.join(problems), parent=self)
        except Exception as e:
            self.error(e)

    def save(self):
        if not self.folder:
            f = filedialog.askdirectory(title='Choose project folder')
            if not f: return False
            if (Path(f) / 'project.json').exists(): self.error('Existing project: choose another folder'); return False
            self.folder = Path(f)
        try:
            try:  # compare-and-swap under the OS-level project lock shared with the web UI and other windows
                self.disk_rev = core.save(self.p, self.folder, expected_revision=getattr(self, 'disk_rev', None))
            except core.RevisionConflict:
                choice = messagebox.askyesnocancel(
                    'Project changed elsewhere', 'project.json was changed by another program (for example the local web UI) '
                    'after you opened it.\n\nYes: replace those changes with yours.\nNo: keep your version as a separate copy '
                    '(project.conflict-<time>.json) and reload the project from disk.\nCancel: do nothing.', parent=self)
                if choice is None:
                    return False
                if choice:
                    self.disk_rev = core.save(self.p, self.folder)
                else:
                    copy = self.folder / f"project.conflict-{core.now().replace(':', '').replace('+', '_')}.json"
                    copy.write_text(json.dumps(self.p, indent=2, ensure_ascii=False), encoding='utf-8')
                    self.p, self.disk_rev = core.load_with_revision(self.folder); self.history.clear(); self.dirty = False; self.refresh()
                    messagebox.showinfo('Reloaded', f'Reloaded from disk. Your version is kept in {copy.name}.', parent=self)
                    return False
            self.dirty = False; self.status.set('Project saved locally'); return True
        except Exception as e:
            self.error(e); return False

    def open_web(self, open_browser=True):
        """Serve this project to a browser on this computer only, from a separate process (Tk is not thread-safe).
        Returns the launch URL."""
        if not self.folder or (self.dirty and not self.save()):
            return self.error('Save the project to a folder first.')
        from . import web
        import webbrowser
        proc = getattr(self, 'web_proc', None)
        if proc is None or proc[0].poll() is not None or proc[1] != Path(self.folder).resolve():
            self.stop_web()
            try:
                self.web_proc = web.spawn(self.folder)
            except Exception as e:
                return self.error(f'Could not start the local web UI: {e}')
        url = self.web_proc[2]
        if open_browser:
            webbrowser.open(url)
        self.status.set('Local web UI running on this computer only: ' + url.split('#')[0])
        messagebox.showinfo('Local web UI', 'The project is open in your browser (this computer only; nothing is uploaded).\n\n'
                            'Both windows edit the same files. After editing in the browser, reopen the project here '
                            'before editing it on the desktop; Studio will warn you if you try to save over browser changes.\n\n'
                            'The browser link stops working when you close Studio.', parent=self)
        return url

    def stop_web(self):
        proc = getattr(self, 'web_proc', None)
        if proc and proc[0].poll() is None:
            proc[0].terminate()
            try:
                proc[0].wait(5)
            except Exception:
                proc[0].kill()
        self.web_proc = None

    def close_app(self):
        if self.guard():
            self.stop_web()
            self.destroy()

    def import_image(self):
        if not self.folder and not self.save(): return
        f = filedialog.askopenfilename(filetypes=[('Images', '*.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp'), ('All files', '*')])
        if f: self.import_image_file(f)

    def import_image_file(self, f, side=None):
        side = side or self.side.get()
        try:
            with Image.open(f) as im:
                if im.width * im.height > MAX_IMPORT_PIXELS: raise ValueError('Image exceeds 80 megapixels; use a cropped image')
                if side in self.p['images'] and (any(c['side'] == side for c in self.p['parts'].values()) or self.p['landmarks']):
                    if not messagebox.askyesno('Replace image', 'Existing component coordinates may be wrong on a new image, and landmarks, '
                                               'calibration and registration for this side will be cleared. Replace anyway?', parent=self): return
                im = ImageOps.exif_transpose(im).convert('RGB'); name = side + '-' + uuid.uuid4().hex[:8] + '.png'; im.save(self.folder / name); size = im.size
            self.mutate(f'import {side} photo', core.record_image, side, self.folder, name, size[0], size[1], f)
            self.zoom = 1.0; self._img_cache = (None, None); self.redraw(); self.save()
        except Exception as e:
            self.error(e)

    def stitch(self):
        if not self.folder and not self.save(): return
        a = filedialog.askopenfilename(title='First (reference) photo of this side'); b = a and filedialog.askopenfilename(title='Second overlapping photo of the same side')
        if not a or not b: return
        try:
            from . import vision
            import numpy as np
            with Image.open(a) as ia, Image.open(b) as ib:
                A = np.array(ImageOps.exif_transpose(ia).convert('RGB')); B = np.array(ImageOps.exif_transpose(ib).convert('RGB'))
            mosaic, st = vision.stitch_pair(A, B)
            tmp = self.folder / f'stitched-{uuid.uuid4().hex[:8]}.png'; Image.fromarray(mosaic).save(tmp)
            if messagebox.askyesno('Stitch result', f'{st["inliers"]} inlier matches, {st["rms_px"]:.2f} px RMS reprojection error.\n'
                                   f'Mosaic {st["size"][0]}×{st["size"][1]} px.\n\nStitching assumes a flat board; tall parts can misalign. '
                                   f'Use the mosaic as the {self.side.get()} photo?', parent=self):
                self.import_image_file(tmp)
            tmp.unlink(missing_ok=True)
        except Exception as e:
            self.error(e)

    # --- view / rendering -----------------------------------------------
    def view(self): return self.p['view'][self.side.get()]

    def image_path(self):
        name = self.p['images'].get(self.side.get()); return self.folder / name if self.folder and name else None

    def display_image(self):
        """Full-resolution image with the side's rotation/mirror applied (cached)."""
        p = self.image_path()
        if not p or not p.exists(): return None
        v = self.view(); key = (str(p), v['rotation'], v['mirror'])
        if self._img_cache[0] != key:
            with Image.open(p) as src:
                im = src.convert('RGB')
            if v['mirror']: im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if v['rotation']: im = im.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[v['rotation']])
            self._img_cache = (key, im)
        return self._img_cache[1]

    def base_scale(self, im):
        return min(max(100, self.canvas.winfo_width()) / im.width, max(100, self.canvas.winfo_height()) / im.height)

    def to_canvas(self, side, pos):
        """Normalised original-image point on `side` -> canvas coordinates of the current view."""
        meta = self.p['image_meta'].get(side) or {}
        w, h = meta.get('width'), meta.get('height')
        if not w: return None
        v = self.p['view'][side]; m, _, _ = geometry.view_matrix(v['rotation'], v['mirror'], w, h)
        x, y = geometry.apply(m, (pos[0] * w, pos[1] * h)); return x * self.s, y * self.s

    def from_canvas(self, cx, cy):
        meta = self.p['image_meta'].get(self.side.get()) or {}
        w, h = meta.get('width'), meta.get('height')
        if not w: return None
        v = self.view(); m, _, _ = geometry.view_matrix(v['rotation'], v['mirror'], w, h)
        x, y = geometry.apply(geometry.invert(m), (cx / self.s, cy / self.s)); return x / w, y / h

    def _xview(self, *a): self.canvas.xview(*a); self.schedule_render()
    def _yview(self, *a): self.canvas.yview(*a); self.schedule_render()

    def schedule_render(self):
        if not self._render_pending:
            self._render_pending = True; self.after_idle(self.render_viewport)

    def redraw(self):
        self.canvas.delete('all'); self.iw = self.ih = 0; self.s = 1.0
        try:
            im = self.display_image()
        except Exception as e:
            self.status.set(str(e)); im = None
        if im is None:
            self.canvas.create_text(20, 20, text='Import front or back PCB photograph', anchor='nw', fill='#c6e0d4', font=('TkDefaultFont', 14)); return
        self.s = min(self.base_scale(im) * self.zoom, 40.0)
        self.iw, self.ih = max(1, int(im.width * self.s)), max(1, int(im.height * self.s))
        self.canvas.configure(scrollregion=(0, 0, self.iw, self.ih))
        self.render_viewport(); self.draw_overlay()

    def render_viewport(self):
        """Render only the visible part of the image (keeps very large photos responsive)."""
        self._render_pending = False
        im = self._img_cache[1]
        if im is None or not self.iw: return
        cw, ch = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        x0, y0 = max(0, self.canvas.canvasx(0)), max(0, self.canvas.canvasy(0))
        x1, y1 = min(self.iw, x0 + cw), min(self.ih, y0 + ch)
        if x1 <= x0 or y1 <= y0: return
        box = (int(x0 / self.s), int(y0 / self.s), min(im.width, int(x1 / self.s) + 1), min(im.height, int(y1 / self.s) + 1))
        crop = im.crop(box)
        tw, th = max(1, round((box[2] - box[0]) * self.s)), max(1, round((box[3] - box[1]) * self.s))
        crop = crop.resize((tw, th), Image.Resampling.NEAREST if self.s > 3 else Image.Resampling.BILINEAR, reducing_gap=2.0 if self.s < 1 else None)
        self.photo = ImageTk.PhotoImage(crop)
        self.canvas.delete('image')
        self.canvas.create_image(box[0] * self.s, box[1] * self.s, anchor='nw', image=self.photo, tags='image'); self.canvas.tag_lower('image')

    def draw_overlay(self):
        self.canvas.delete('overlay')
        if not self.iw: return
        side = self.side.get(); other = 'back' if side == 'front' else 'front'; sel = self.parts.selection(); positions = {}
        for r, c in self.p['parts'].items():
            if c['side'] == side:
                pts = [(None, (c['x'], c['y']))] + [(pin, pos) for pin, pos in c['pins'].items() if pos]
                ghost = False
            elif self.ghost.get() and self.p.get('registration'):
                try:
                    pts = [(None, core.map_point(self.p, other, side, (c['x'], c['y'])))] + [(pin, core.map_point(self.p, other, side, pos)) for pin, pos in c['pins'].items() if pos]
                except ValueError:
                    continue
                ghost = True
            else:
                continue
            for pin, pos in pts:
                xy = self.to_canvas(side, pos) if pos else None
                if not xy: continue
                x, y = xy
                if pin is None:
                    col = '#6fd3ff' if ghost else ('#71ffbb' if r in sel else '#ffc857')
                    self.canvas.create_rectangle(x - 7, y - 7, x + 7, y + 7, outline=col, width=2, dash=(3, 3) if ghost else (), tags='overlay')
                    self.canvas.create_text(x + 10, y - 10, text=r + (' (other side)' if ghost else ''), anchor='w', fill=col if ghost else 'white', font=('TkDefaultFont', 10, 'bold'), tags='overlay')
                else:
                    if not ghost: positions[f'{r}:{pin}'] = (x, y)
                    self.canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill='' if ghost else '#ffcc66', outline='#6fd3ff' if ghost else '', tags='overlay')
                    nm = core.pin_label(c, pin)
                    self.canvas.create_text(x + 5, y, text=pin + (f' {nm}' if nm else ''), anchor='w', fill='#6fd3ff' if ghost else 'white', tags='overlay')
        nsel = self.net_tree.selection() if hasattr(self, 'net_tree') else ()
        if nsel:
            try:
                e0 = core.find_connection(self.p, nsel[0]); members = {e0['a'], e0['b']}
                for v in core.graph(self.p).values():
                    if e0['a'] in v: members |= set(v)
                for a in members:
                    if a in positions:
                        x, y = positions[a]; self.canvas.create_oval(x - 9, y - 9, x + 9, y + 9, outline='#ffffff', width=2, tags='overlay')
            except ValueError:
                pass
        for e in self.p['connections']:
            if e['state'] != 'rejected' and e['a'] in positions and e['b'] in positions:
                key = 'quarantined' if e['state'] == 'electrical' and e.get('quarantine') else e['state']
                self.canvas.create_line(*positions[e['a']], *positions[e['b']], fill=STATE_COLOURS[key], dash=() if core.is_verified(e) else (5, 4), width=2, tags='overlay')
        for r, c in self.p['parts'].items():
            if c['side'] == side and c.get('bbox'):
                b = c['bbox']; a0 = self.to_canvas(side, b[:2]); a1 = self.to_canvas(side, b[2:])
                if a0 and a1: self.canvas.create_rectangle(*a0, *a1, outline='#71ffbb' if r in sel else '#c8b35a', tags='overlay')
        psel = self.prop_list.curselection()
        for i, pr in enumerate(self.proposals):
            if pr['side'] != side: continue
            a0 = self.to_canvas(side, pr['nbox'][:2]); a1 = self.to_canvas(side, pr['nbox'][2:])
            if a0 and a1:
                col = '#ff3df5' if i in psel else '#d36bd0'
                self.canvas.create_rectangle(*a0, *a1, outline=col, dash=(4, 3), width=2 if i in psel else 1, tags='overlay')
                self.canvas.create_text(min(a0[0], a1[0]), min(a0[1], a1[1]) - 7, text=f'P{i+1}', anchor='w', fill=col, tags='overlay')
        lsel = self.lm_tree.selection()
        for lm in self.p['landmarks']:
            if lm[side]:
                xy = self.to_canvas(side, lm[side])
                if xy:
                    x, y = xy; col = '#ff5fa2' if lm['id'] in lsel else '#ff9fca'
                    self.canvas.create_line(x - 9, y, x + 9, y, fill=col, width=2, tags='overlay'); self.canvas.create_line(x, y - 9, x, y + 9, fill=col, width=2, tags='overlay')
                    self.canvas.create_text(x + 8, y + 10, text=lm['label'], anchor='w', fill=col, tags='overlay')
        c = self.p['calibration'].get(side)
        if c:
            a, b = self.to_canvas(side, c['a']), self.to_canvas(side, c['b'])
            if a and b: self.canvas.create_line(*a, *b, fill='#ffffff', dash=(2, 2), tags='overlay')

    def scale(self, v, event=None):
        if not self.iw: return
        cx = self.canvas.canvasx(event.x if event else self.canvas.winfo_width() / 2); cy = self.canvas.canvasy(event.y if event else self.canvas.winfo_height() / 2)
        fx, fy = cx / self.iw, cy / self.ih
        self.zoom = max(.2, min(60, self.zoom * v)); self.redraw()
        sx = event.x if event else self.canvas.winfo_width() / 2; sy = event.y if event else self.canvas.winfo_height() / 2
        self.canvas.xview_moveto(max(0, (fx * self.iw - sx) / max(1, self.iw))); self.canvas.yview_moveto(max(0, (fy * self.ih - sy) / max(1, self.ih))); self.render_viewport()

    def fit(self): self.zoom = 1.0; self.redraw()

    def rotate(self, deg):
        v = self.view(); core.set_view(self.p, self.side.get(), rotation=v['rotation'] + deg); self.dirty = True; self.redraw()

    def toggle_mirror(self):
        core.set_view(self.p, self.side.get(), mirror=not self.view()['mirror']); self.dirty = True; self.redraw()

    def side_changed(self): self._calib_first = None; self.redraw()

    def set_mode(self, m):
        self.click_mode = m; self._calib_first = None; self.mode_label.configure(text=MODES[m])

    def motion(self, e):
        if not self.iw: return
        pos = self.from_canvas(self.canvas.canvasx(e.x), self.canvas.canvasy(e.y))
        if pos and 0 <= pos[0] <= 1 and 0 <= pos[1] <= 1:
            w, h = core.image_size(self.p, self.side.get()); mm = core.mm_per_px(self.p, self.side.get())
            txt = f'{self.side.get()} x={pos[0]*w:.0f}px y={pos[1]*h:.0f}px' + (f' ({pos[0]*w*mm:.2f} mm, {pos[1]*h*mm:.2f} mm)' if mm else '')
            self.status.set(txt)

    # --- clicks ------------------------------------------------------------
    def click(self, e):
        if not self.iw: return
        pos = self.from_canvas(self.canvas.canvasx(e.x), self.canvas.canvasy(e.y))
        if not pos: return
        x, y = pos
        if not 0 <= x <= 1 or not 0 <= y <= 1: return
        side = self.side.get(); mode = self.click_mode
        if mode in ('pin', 'move'):
            s = self.parts.selection()
            if not s: return self.error('Select a component first')
            r = s[0]; c = self.p['parts'][r]
            if c['side'] != side: return self.error('Component is on the other side')
            if mode == 'move': return self.mutate(f'move {r}', core.move_part, r, x, y)
            pin = self.askstr('Pin location', 'Pin: ' + ', '.join(c['pins']))
            if pin is None: return
            return self.mutate(f'locate {r}:{pin}', core.set_pin_position, r, pin.strip(), [x, y])
        if mode == 'landmark':
            s = self.lm_tree.selection()
            if s:
                lid = s[0]; self.mutate('place landmark', core.set_landmark, lid, side, [x, y])
                if self.lm_tree.exists(lid): self.lm_tree.selection_set(lid)
                return
            label = self.askstr('Landmark', 'Label (e.g. mounting hole top-left, via near J1):')
            if label: self.mutate('add landmark', lambda p: core.add_landmark(p, label, **{side: [x, y]}))
            return
        if mode == 'calibrate':
            if self._calib_first is None:
                self._calib_first = [x, y]; self.mode_label.configure(text='Click the second calibration point'); return
            a, self._calib_first = self._calib_first, None
            d = simpledialog.askfloat('Scale calibration', 'Physical distance between the two points (mm):', minvalue=0.01, parent=self)
            self.set_mode('calibrate')
            if d: self.mutate(f'calibrate {side}', core.set_calibration, side, a, [x, y], d)
            return
        r = self.askstr('Component', 'Reference (e.g. U1, R12):')
        if not r: return
        k = self.askstr('Component', 'Type (IC, resistor, capacitor, connector...)', 'unknown')
        if k is None: return
        m = self.askstr('Component', 'Visible marking / verified part number:', '')
        if m is None: return
        pins = self.askstr('Component', 'Pin numbers separated by commas (e.g. 1,2):', '1,2')
        if pins is None: return
        self.mutate(f'add {r}', core.add_part, r, k, m, side, x, y, pins.split(','))

    def changed(self): self.dirty = True; self.refresh()

    def refresh(self):
        sel = self.parts.selection(); lsel = self.lm_tree.selection()
        for t in (self.parts, self.net_tree, self.meas, self.lm_tree): t.delete(*t.get_children())
        self.title_label.config(text=self.p['name'])
        for r, c in self.p['parts'].items(): self.parts.insert('', 'end', iid=r, text=r, values=(c['side'], c['kind'], c['mark']))
        if sel and self.parts.exists(sel[0]): self.parts.selection_set(sel[0])
        for e in self.p['connections']:
            self.net_tree.insert('', 'end', iid=e['id'], text=e['a'] + ' ↔ ' + e['b'], values=(core.state_label(e) + ('' if e['source'] == 'manual' else f" [{e['source']}]"),))
        for m in self.p['measurements']: self.meas.insert('', 'end', iid=m['id'], text=m['a'] + ' ↔ ' + m['b'], values=(f'{m["value"]} {m["unit"]}' + (' (retracted)' if m.get('retracted') else ''),))
        reg = self.p.get('registration') or {}
        for lm in self.p['landmarks']:
            res = reg.get('residuals', {}).get(lm['id'])
            self.lm_tree.insert('', 'end', iid=lm['id'], text=lm['label'], values=('✓' if lm['front'] else '—', '✓' if lm['back'] else '—', f'{res:.1f} px' if res is not None else ''))
        if lsel and self.lm_tree.exists(lsel[0]): self.lm_tree.selection_set(lsel[0])
        self.reg_text.set(self.registration_summary())
        self.update_library_panel(); self.refresh_queue(); self.refresh_ai_proposals(); self.refresh_diagnosis()
        self.redraw()
        self.status.set(f'{len(self.p["parts"])} components • {len(self.p["connections"])} connection records • {len(self.p["measurements"])} readings'
                        + (' • unsaved' if self.dirty else '') + (f' • undo: {self.history.undo_stack[-1][0]}' if self.history.can_undo() else ''))

    def registration_summary(self):
        lines = []
        for side in core.SIDES:
            mm = core.mm_per_px(self.p, side)
            lines.append(f'{side.title()} scale: ' + (f'{mm:.4f} mm/px' + ('' if side in self.p['calibration'] else ' (via registration)') if mm else 'not calibrated'))
        r = self.p.get('registration')
        if not r:
            lines.append('Registration: none (needs paired landmarks)')
        else:
            mm = lambda v: f' ({v:.3f} mm)' if v is not None else ''
            loo = f"{r['loo_rms_px']:.2f} px{mm(r['loo_rms_mm'])}" if r['loo_rms_px'] is not None else 'n/a (add more landmarks)'
            lines.append(f"Registration ({r['model']}, {r['n']} pairs{', mirrored' if r['mirrored'] else ''}):\n"
                         f"  fit RMS {r['rms_px']:.2f} px{mm(r['rms_mm'])}, max {r['max_px']:.2f} px\n  leave-one-out RMS {loo}\n"
                         f"  scale {r['scale']:.4f}, rotation {r['rotation_deg']:.1f}°")
        return '\n'.join(lines)

    # --- components ------------------------------------------------------
    def edit_part(self):
        s = self.parts.selection()
        if not s: return self.error('Select a component first')
        r = s[0]; c = self.p['parts'][r]
        w = tk.Toplevel(self); w.title(f'Edit {r}'); w.transient(self); w.grab_set(); fr = ttk.Frame(w, padding=14); fr.pack(fill='both', expand=True)
        vals = [tk.StringVar(value=v) for v in (r, c['kind'], c['mark'], ','.join(c['pins']))]
        for i, (label, v) in enumerate(zip(('Reference', 'Type', 'Marking / verified part number', 'Pins (comma separated)'), vals)):
            ttk.Label(fr, text=label).grid(row=i, column=0, sticky='w', pady=4); ttk.Entry(fr, textvariable=v, width=40).grid(row=i, column=1, pady=4)

        def commit():
            ref, kind, mark, pins = (v.get() for v in vals)
            out = self.mutate(f'edit {r}', core.edit_part, r, kind, mark, ref, [x for x in pins.split(',')])
            if out:
                w.destroy()
                if self.parts.exists(out): self.parts.selection_set(out)
        ttk.Button(fr, text='Apply', command=commit).grid(row=4, column=1, sticky='e', pady=8)

    def delete_part(self):
        s = self.parts.selection()
        if s and messagebox.askyesno('Delete component', 'Delete component and related connections and measurements?', parent=self):
            self.mutate(f'delete {s[0]}', core.delete_part, s[0])

    # --- landmarks ---------------------------------------------------------
    def new_landmark(self):
        label = self.askstr('Landmark', 'Label (e.g. mounting hole top-left):')
        if label:
            lid = self.mutate('add landmark', core.add_landmark, label)
            if isinstance(lid, str): self.lm_tree.selection_set(lid); self.set_mode('landmark')

    def delete_landmark(self):
        s = self.lm_tree.selection()
        if s: self.mutate('delete landmark', core.delete_landmark, s[0])

    def compute_registration(self):
        r = self.mutate('compute registration', core.compute_registration, self.reg_model.get())
        if isinstance(r, dict):
            messagebox.showinfo('Registration', self.registration_summary(), parent=self)

    # --- connections & measurements -------------------------------------
    def endpoint_dialog(self, title, fields, callback, a=None, b=None):
        ends = core.endpoints(self.p)
        if len(ends) < 2: return self.error('Add at least two pins first')
        w = tk.Toplevel(self); w.title(title); w.transient(self); w.grab_set(); fr = ttk.Frame(w, padding=14); fr.pack(fill='both', expand=True); vars_ = []
        self._last_dialog = w
        for i, (label, choices, default) in enumerate([('Endpoint A', ends, a or ends[0]), ('Endpoint B', ends, b or ends[1])] + fields):
            ttk.Label(fr, text=label).grid(row=i, column=0, sticky='w', pady=4); v = tk.StringVar(value=default); vars_.append(v)
            (ttk.Combobox(fr, textvariable=v, values=choices, state='readonly', width=40) if choices else ttk.Entry(fr, textvariable=v, width=42)).grid(row=i, column=1, padx=5, pady=4)

        def commit():
            if self.mutate(title, lambda p: callback(p, *[v.get() for v in vars_])): w.destroy()
        ttk.Button(fr, text='Record', command=commit).grid(row=len(vars_), column=1, sticky='e', pady=8)

    def connection(self):
        self.endpoint_dialog('Record connection', [('Evidence state (verify later with readings)', [s for s in core.STATES if s != 'electrical'], 'inferred'), ('Evidence / conditions', None, '')],
                             lambda p, a, b, s, e: core.add_connection(p, a, b, s, e))

    def delete_connection(self):
        s = self.net_tree.selection()
        if s and messagebox.askyesno('Delete connection', 'Delete this connection record? The audit trail keeps a note of the deletion.', parent=self):
            self.mutate('delete connection', core.delete_connection, s[0])

    def change_state(self, cid=None):
        s = [cid] if cid else self.net_tree.selection()
        if not s: return self.error('Select a connection record first')
        e = core.find_connection(self.p, s[0]); w = tk.Toplevel(self); w.title('Change evidence state'); w.transient(self); w.grab_set()
        self._last_dialog = w
        fr = ttk.Frame(w, padding=14); fr.pack(fill='both', expand=True)
        ttk.Label(fr, text=f"{e['a']} ↔ {e['b']}  (currently {core.state_label(e)}, source {e['source']})").grid(row=0, column=0, columnspan=2, sticky='w')
        if e.get('quarantine'):
            ttk.Label(fr, text='Quarantined: ' + e['quarantine']['reason'], wraplength=460, foreground='#8a4b00').grid(row=1, column=0, columnspan=2, sticky='w')
        st = tk.StringVar(value=e['state']); ev = tk.StringVar(); basis = tk.StringVar(value='measurement'); rv = tk.StringVar(value=getattr(self, 'reviewer', ''))
        ref = tk.StringVar(); exc = tk.StringVar(); inspected = tk.BooleanVar(value=False)
        rows = [('New state', ttk.Combobox(fr, textvariable=st, values=core.STATES, state='readonly', width=40)),
                ('Evidence / justification', ttk.Entry(fr, textvariable=ev, width=42)),
                ('Verification basis', ttk.Combobox(fr, textvariable=basis, values=verification.EVIDENCE_TYPES, state='readonly', width=40)),
                ('Reviewer (your name)', ttk.Entry(fr, textvariable=rv, width=42)),
                ('Document reference', ttk.Entry(fr, textvariable=ref, width=42)),
                ('Reviewed exception', ttk.Entry(fr, textvariable=exc, width=42))]
        for i, (label, widget) in enumerate(rows, 2):
            ttk.Label(fr, text=label).grid(row=i, column=0, sticky='w', pady=3); widget.grid(row=i, column=1, pady=3)
        ttk.Checkbutton(fr, text='I inspected the copper path; it does not pass through a component\n(zero-ohm link, fuse, inductor, ferrite, resistor)',
                        variable=inspected).grid(row=8, column=0, columnspan=2, sticky='w', pady=3)
        ttk.Label(fr, text=f'Verified (electrical) needs unpowered resistance/continuity readings between exactly these pins '
                           f'(≤{verification.DIRECT_MAX_OHMS:g} Ω; up to {verification.EXCEPTION_MAX_OHMS:g} Ω or a bare tone only with a written exception), '
                           'or an authoritative document reference, plus your name. A continuity beep alone is not sufficient.',
                  wraplength=460, foreground='#8a4b00').grid(row=9, column=0, columnspan=2, pady=5)
        ms = [m for m in self.p['measurements'] if {m['a'], m['b']} == {e['a'], e['b']} and not m.get('retracted')]
        ttk.Label(fr, text='Supporting readings').grid(row=10, column=0, sticky='nw', pady=5)
        lb = tk.Listbox(fr, selectmode='multiple', height=min(5, max(1, len(ms))), width=52, exportselection=False); lb.grid(row=10, column=1, pady=5)
        for m in ms: lb.insert('end', f"{m['mode']} {m['value']} {m['unit']} [{m['power_state']}] {m['conditions'][:30]}")
        if not ms: lb.insert('end', '(no readings between these endpoints yet)'); lb.configure(state='disabled')
        w._vars = {'state': st, 'evidence': ev, 'basis': basis, 'reviewer': rv, 'reference': ref, 'exception': exc, 'inspected': inspected, 'readings': lb}

        def commit():
            verify = st.get() == 'electrical'
            if verify and not messagebox.askyesno('Confirm verification', 'Mark this link as verified electrical connectivity?', parent=w): return
            ids = [ms[i]['id'] for i in lb.curselection()] if ms else []
            if verify: self.reviewer = rv.get().strip()
            kw = dict(reviewer=rv.get(), evidence_type=basis.get(), reference=ref.get(), exception=exc.get(), path_inspected=inspected.get()) if verify else {}
            if self.mutate('change evidence state', lambda p: core.set_connection_state(p, e['id'], st.get(), ev.get(), ids, **kw)): w.destroy()
        w._commit = commit
        ttk.Button(fr, text='Apply', command=commit).grid(row=11, column=1, sticky='e', pady=8)

    def retract_measurement(self):
        s = self.meas.selection()
        if not s: return self.error('Select a reading first')
        m = core.find_measurement(self.p, s[0])
        reason = self.askstr('Retract reading', f"Why is the reading {m['a']} – {m['b']} ({m['value']} {m['unit']}) wrong?\n"
                                                 'It stays in the project, marked retracted. Verified links that used it are quarantined.')
        if reason: self.mutate('retract reading', core.retract_measurement, m['id'], reason)

    def show_report(self):
        try: r = core.connectivity_report(self.p)
        except Exception as e: return self.error(e)
        lines = [f"Verified nets: {len(r['verified_nets'])}"] + [f"{core.STATE_LABELS[k]}: {len(v)}" for k, v in r['candidates_and_unknowns'].items()] + [f"Quarantined (re-verify): {len(r['quarantined'])}", f"Unresolved endpoints: {len(r['unresolved_endpoints'])}"]
        messagebox.showinfo('Connectivity report', '\n'.join(lines), parent=self)

    def measure(self, a=None, b=None, mode='resistance', value='', unit='ohm', source='manual', raw=None):
        self.endpoint_dialog('Record measurement', [('Mode', list(core.MEASUREMENT_MODES), mode), ('Numeric value', None, str(value)), ('Unit', None, unit),
                                                    ('Power state', list(core.POWER_STATES), 'unpowered'), ('Instrument (make/model)', None, ''),
                                                    ('Conditions (discharged?, probe points, polarity, range)', None, 'Discharged; red on A, black on B')],
                             lambda p, a_, b_, mo, v, u, ps, ins, cond: core.add_measurement(p, a_, b_, mo, v, u, cond, ps, ins, source, raw), a, b)

    # --- verification queue ---------------------------------------------------
    def refresh_queue(self):
        if not hasattr(self, 'queue'): return
        sel = self.queue.selection(); self.queue.delete(*self.queue.get_children())
        self.queue_items = core.verification_queue(self.p)
        for i, it in enumerate(self.queue_items):
            self.queue.insert('', 'end', iid=str(i), text=it['title'], values=(it['kind'],))
        if sel and self.queue.exists(sel[0]): self.queue.selection_set(sel[0])

    def queue_item(self):
        s = self.queue.selection(); return self.queue_items[int(s[0])] if s else None

    def show_queue_item(self):
        it = self.queue_item(); self.queue_text.delete('1.0', 'end')
        if it:
            self.queue_text.insert('1.0', it['title'] + '\n\nNext safe check: ' + it['check'] + ('\n\nReadings: ' + '; '.join(it['readings']) if it.get('readings') else '') + (('\n\n' + it['detail']) if it.get('detail') else ''))

    def queue_measure(self):
        it = self.queue_item()
        if not it or 'a' not in it: return self.error('Select a connection or pin item')
        self.measure(it['a'], it.get('b'))

    def queue_change_state(self):
        it = self.queue_item()
        if not it or it['kind'] not in ('connection', 'quarantined'): return self.error('Select a connection item')
        self.change_state(it['id'])

    # --- copper candidates, CAD comparison, instrument import ------------------
    def copper_links(self):
        p = self.image_path(); side = self.side.get()
        if not p: return self.error('Import photo first')
        try:
            from . import copper
            import numpy as np
            with Image.open(p) as im:
                arr = np.array(im.convert('RGB')); w, h = im.size
            pins, boxes, no_outline = {}, [], set()
            for r, c in self.p['parts'].items():
                if c['side'] != side: continue
                if c.get('bbox'): boxes.append([c['bbox'][0] * w, c['bbox'][1] * h, c['bbox'][2] * w, c['bbox'][3] * h])
                else: no_outline.add(r)
                for pin, pos in c['pins'].items():
                    if pos: pins[f'{r}:{pin}'] = (pos[0] * w, pos[1] * h)
            if len(pins) < 2: return self.error('Locate at least two pins on this side first')
            mm = core.mm_per_px(self.p, side)
            res = copper.visual_links(arr, pins, (0.6 / mm) if mm else max(4, 0.004 * max(w, h)), boxes)
        except Exception as e:
            return self.error(e)
        known = {frozenset((e['a'], e['b'])) for e in self.p['connections']}
        links = [l for l in res['links'] if frozenset((l['a'], l['b'])) not in known
                 and not (l['a'].split(':')[0] == l['b'].split(':')[0] and l['a'].split(':')[0] in no_outline)]
        if not links:
            return messagebox.showinfo('Visible copper', 'No new pad-to-pad copper paths found on this side.' + ('\nParts without outlines were not separated from their own pins: ' + ', '.join(sorted(no_outline)) if no_outline else ''), parent=self)
        msg = '\n'.join(f"{l['a']} ↔ {l['b']} (copper region {l['region_px']} px)" for l in links[:40])
        if messagebox.askyesno('Visible copper candidates', f'{len(links)} pad-to-pad paths found by {res["algorithm"]}:\n\n{msg}\n\nAdd them as VISUAL candidates (not verified)?', parent=self):
            sha = (self.p['image_meta'].get(side) or {}).get('sha256', '')[:12]

            def add(pr):
                for l in links:
                    core.add_connection(pr, l['a'], l['b'], 'visual', f"{res['algorithm']}: continuous surface copper on {side} photo (sha256 {sha}…, region {l['region_px']} px)", 'vision')
            self.mutate('visible copper candidates', add)

    def compare_cad(self):
        f = filedialog.askopenfilename(title='Independent CAD netlist (KiCad .net, s-expression or XML)', filetypes=[('KiCad netlist', '*.net *.xml'), ('All files', '*')])
        if not f: return
        try:
            cad = netlist.parse(Path(f).read_text(encoding='utf-8', errors='replace'))
            r = netlist.compare(core.graph(self.p), cad, core.endpoints(self.p))
        except Exception as e:
            return self.error(e)
        pct = lambda v: 'n/a' if v is None else f'{100 * v:.1f}%'
        lines = [f'CAD nets: {len(cad)}; scored endpoints: {r["scored_endpoints"]}', f'Pairwise precision of verified nets: {pct(r["precision"])}  ({r["true_pairs"]}/{r["pairs_project"]})',
                 f'Pairwise recall: {pct(r["recall"])}  ({r["true_pairs"]}/{r["pairs_cad"]})', f'FALSE JOINS (verified nets merging separate CAD nets): {len(r["false_joins"])}',
                 f'Split CAD nets (not yet fully verified): {len(r["splits"])}', f'Pins missing in CAD: {len(r["missing_in_cad"])}; CAD pins not annotated: {len(r["missing_in_project"])}']
        for fj in r['false_joins'][:10]: lines.append('  ✗ ' + fj['project_net'] + ': ' + json.dumps(fj['cad_nets']))
        core.log(self.p, 'compare_cad', f'{Path(f).name} sha256={core.sha256_file(f)[:12]} precision={r["precision"]} recall={r["recall"]} false_joins={len(r["false_joins"])}'); self.dirty = True
        w = tk.Toplevel(self); w.title('CAD comparison'); txt = tk.Text(w, width=100, height=24, wrap='word'); txt.pack(fill='both', expand=True, padx=8, pady=8)
        txt.insert('1.0', '\n'.join(lines)); txt.configure(state='disabled')

        def save():
            out = filedialog.asksaveasfilename(defaultextension='.json', filetypes=[('JSON', '*.json')], parent=w)
            if out: Path(out).write_text(json.dumps(r, indent=2), encoding='utf-8')
        ttk.Button(w, text='Save full report (JSON)…', command=save).pack(anchor='e', padx=8, pady=(0, 8))

    def compare_brd(self):
        f = filedialog.askopenfilename(title='Boardview (text BRD)', filetypes=[('Boardview', '*.brd'), ('All files', '*')])
        if not f: return
        try:
            bv = boardview.parse_brd(Path(f).read_text(encoding='utf-8', errors='replace'))
            r = netlist.compare(core.graph(self.p), bv['nets'], core.endpoints(self.p))
        except Exception as e:
            return self.error(e)
        pct = lambda v: 'n/a' if v is None else f'{100 * v:.1f}%'
        core.log(self.p, 'compare_boardview', f'{Path(f).name} sha256={core.sha256_file(f)[:12]} precision={r["precision"]} recall={r["recall"]} false_joins={len(r["false_joins"])}'); self.dirty = True
        messagebox.showinfo('Boardview comparison', f"Parts in boardview: {len(bv['parts'])}; nets: {len(bv['nets'])}\n"
                            f"Pin numbers in BRD files are file order; check they match your annotation.\n\n"
                            f"Precision {pct(r['precision'])}, recall {pct(r['recall'])}, false joins {len(r['false_joins'])}, split nets {len(r['splits'])}", parent=self)

    def show_erc(self):
        issues = core.erc(self.p)
        w = tk.Toplevel(self); w.title('Engineering rule check'); txt = tk.Text(w, width=100, height=24, wrap='word'); txt.pack(fill='both', expand=True, padx=8, pady=8)
        txt.insert('1.0', '\n'.join(f"[{i['severity'].upper()}] {i['message']}" + (f"\n    {', '.join(i['items'])}" if i['items'] else '') for i in issues) or 'No issues found by the built-in checks. This does not prove the reconstruction is complete or correct.')
        txt.configure(state='disabled')

    def kicad_check(self):
        exe = kicad_sch.kicad_cli()
        if not exe: return self.error('kicad-cli not found. Install KiCad 7 or newer (Help → Setup & Downloads).')
        import tempfile
        try:
            with tempfile.TemporaryDirectory() as d:
                sch = Path(d) / 'check.kicad_sch'; sch.write_text(kicad_sch.schematic(self.p, project_name='check')[0], encoding='utf-8')
                rt = kicad_sch.round_trip(sch, exe)
            ok = kicad_sch.nets_equal(core.graph(self.p), rt)
        except Exception as e:
            return self.error(e)
        core.log(self.p, 'kicad_round_trip', f'{exe}: {"equal" if ok else "DIFFERENT"} ({len(rt)} nets)'); self.dirty = True
        (messagebox.showinfo if ok else messagebox.showerror)('KiCad round trip', f'KiCad re-read the generated schematic: {len(rt)} nets, '
                                                              + ('identical to the verified graph.' if ok else 'DIFFERENT from the verified graph. Please report this.'), parent=self)

    def import_instrument(self):
        f = filedialog.askopenfilename(title='Instrument export (CSV/TSV)', filetypes=[('CSV/TSV', '*.csv *.tsv *.txt'), ('All files', '*')])
        if not f: return
        try: res = instruments.parse_csv(Path(f).read_bytes())
        except Exception as e: return self.error(e)
        if not res['rows']: return self.error(f'No numeric readings found ({res["skipped"]} rows skipped)')
        w = tk.Toplevel(self); w.title(f'Assign readings from {Path(f).name}'); w.transient(self)
        ttk.Label(w, text=f'{len(res["rows"])} readings, {res["skipped"]} skipped (overload/non-numeric). Select a reading, then record it with its endpoints.', padding=8).pack(anchor='w')
        lb = tk.Listbox(w, width=80, height=14, exportselection=False); lb.pack(fill='both', expand=True, padx=8)
        for r in res['rows']: lb.insert('end', f"#{r['index']}  {r['value']} {r['unit']}  ({r['mode']})  {r['time']}")

        def record():
            sel = lb.curselection()
            if not sel: return
            r = res['rows'][sel[0]]
            self.measure(mode=r['mode'] if r['mode'] in core.MEASUREMENT_MODES else 'other', value=r['value'], unit=r['unit'], source='import',
                         raw={'file': Path(f).name, 'sha256': res['sha256'], 'row': r['index'], 'text': r['raw'], 'time': r['time']})
        ttk.Button(w, text='Record selected reading…', command=record).pack(anchor='e', padx=8, pady=8)

    def show_measure(self):
        s = self.meas.selection()
        if s: messagebox.showinfo('Measurement', json.dumps(next(m for m in self.p['measurements'] if m['id'] == s[0]), indent=2), parent=self)

    def show_nets(self):
        try: messagebox.showinfo('Verified nets', json.dumps(core.graph(self.p), indent=2), parent=self)
        except Exception as e: self.error(e)

    def export(self):
        f = filedialog.askdirectory(title='Select export folder')
        if not f: return
        try:
            rev = None if self.dirty else getattr(self, 'disk_rev', None)
            try: ns = core.export(self.p, f, revision=rev)
            except FileExistsError as fe:
                if not messagebox.askyesno('Overwrite export', str(fe) + '\n\nOverwrite these files?', parent=self): return
                ns = core.export(self.p, f, overwrite=True, revision=rev)
            msg = (f'{len(ns)} verified nets exported: KiCad schematic, KiCad netlist, boardview (.brd + manifest), ERC report, engineering report, '
                   'analysis, connectivity report, SVG, CSV, JSON, export audit and a manifest with checksums.')
            if not ns.boardview_complete:
                msg += f'\n\nBoardview is INCOMPLETE (declared in boardview-manifest.json): {ns.boardview_omitted} pins or parts without a measured position were left out, not guessed.'
            if not ns.audit_ok:
                msg += '\n\nEXPORT AUDIT FOUND PROBLEMS: see export-audit.json before using these files.'
            if rev is None:
                msg += '\n\nThe project had unsaved changes; the manifest records the exported content hash instead of a saved revision.'
            (messagebox.showwarning if not ns.audit_ok else messagebox.showinfo)('Export complete', msg, parent=self)
        except Exception as e:
            self.error(e)

    # --- vision aids -------------------------------------------------------
    def selected_part(self):
        s = self.parts.selection(); return (s[0], self.p['parts'][s[0]]) if s else (None, None)

    def ocr(self):
        p = self.image_path()
        if not p: return self.error('Import photo first')
        r, c = self.selected_part()
        if not r: return self.error('Select a component first; OCR uses its outline or a crop around its marker')
        if c['side'] != self.side.get(): return self.error('Select correct board side')
        from . import ocr
        try:
            with Image.open(p) as im:
                if c.get('bbox'):
                    b = c['bbox']; pad = 0.15 * max(b[2] - b[0], b[3] - b[1])
                    box = (b[0] - pad, b[1] - pad, b[2] + pad, b[3] + pad)
                else:
                    rad = simpledialog.askfloat('OCR', 'Crop radius as fraction of image width (0.01–0.4)', initialvalue=.04, minvalue=.01, maxvalue=.4, parent=self)
                    if rad is None: return
                    ry = rad * im.width / im.height; box = (c['x'] - rad, c['y'] - ry, c['x'] + rad, c['y'] + ry)
                crop = im.crop((max(0, int(box[0] * im.width)), max(0, int(box[1] * im.height)), min(im.width, int(box[2] * im.width)), min(im.height, int(box[3] * im.height))))
                crop.load()
            self.status.set('Running Tesseract on several variants…'); self.update_idletasks()
            res = ocr.read_marking(crop)
        except Exception as e:
            return self.error(e)
        if not res: return messagebox.showinfo('OCR', 'No text recognized. Try a sharper close-up photo with raking light.', parent=self)
        w = tk.Toplevel(self); w.title(f'OCR candidates for {r} — verify against the part'); w.transient(self)
        lb = tk.Listbox(w, width=60, height=min(12, len(res))); lb.pack(fill='both', expand=True, padx=8, pady=8)
        for x in res: lb.insert('end', f"{x['text']}    ({x['confidence']:.0f}% • {x['variant']})")
        lb.selection_set(0)

        def use():
            sel = lb.curselection()
            if sel:
                text = res[sel[0]]['text'].split(' / ')[0]
                if self.mutate(f'OCR marking {r}', core.edit_part, r, None, text): self.lib_mark.set(text); w.destroy()
        ttk.Button(w, text='Use first line as marking', command=use).pack(anchor='e', padx=8, pady=(0, 8))

    # --- knowledgebase ------------------------------------------------------
    def get_kb(self):
        if self.kb is None:
            self.kb = knowledge.KnowledgeBase()
        st = self.kb.stats(); self.kb_label.set(f"Knowledgebase {self.kb.path}: {st['parts']} parts, {st['markings']} markings, {st['sources']} sources")
        return self.kb

    def update_library_panel(self):
        r, c = self.selected_part()
        if not r:
            self.lib_part.set('Select a component'); return
        ident = c.get('identification')
        txt = f"{r}: {c['kind']}" + (f" • {ident['mpn']} ({ident['status']})" if ident else ' • unidentified')
        self.lib_part.set(txt); self.lib_mark.set(c['mark']); self.lib_pkg.set(c.get('package', ''))

    def kb_import(self):
        f = filedialog.askopenfilename(title='Import knowledge pack (JSON)', filetypes=[('Knowledge pack', '*.json'), ('All files', '*')])
        if not f: return
        try:
            kb = self.get_kb()
            try: st = kb.import_pack(f)
            except ValueError as e:
                if 'already imported' not in str(e) or not messagebox.askyesno('Replace pack', str(e) + '\nReplace it?', parent=self): raise
                st = kb.import_pack(f, replace=True)
            self.get_kb(); messagebox.showinfo('Knowledge pack', f"Imported: {st}", parent=self)
        except Exception as e:
            self.error(e)

    def kb_import_pdf(self):
        f = filedialog.askopenfilename(title='Datasheet PDF you are authorized to use', filetypes=[('PDF', '*.pdf')])
        if not f: return
        title = self.askstr('Datasheet', 'Title (e.g. manufacturer + part + "datasheet"):', Path(f).stem)
        if not title: return
        licence = self.askstr('Datasheet', 'Licence / permission statement (required):', 'Personal reference copy; not redistributed')
        if not licence: return
        rev = self.askstr('Datasheet', 'Revision (if printed on the document):', '') or ''
        try:
            sid = 'ds1'; docs = knowledge.pdf_to_documents(f, sid)
            if not docs: raise ValueError('No extractable text (scanned PDF?)')
            pid = 'pdf-' + core.sha256_file(f)[:12]
            pack = {'format': knowledge.PACK_FORMAT, 'version': knowledge.PACK_VERSION, 'id': pid, 'name': title,
                    'sources': [{'id': sid, 'title': title, 'licence': licence, 'revision': rev, 'sha256': core.sha256_file(f)}], 'documents': docs}
            st = self.get_kb().import_pack(pack, replace=True); self.get_kb()
            messagebox.showinfo('Datasheet', f"Indexed {st['documents']} pages for full-text search. Pinouts and markings are not extracted automatically.", parent=self)
        except Exception as e:
            self.error(e)

    def kb_packs(self):
        try: kb = self.get_kb()
        except Exception as e: return self.error(e)
        w = tk.Toplevel(self); w.title('Knowledge packs'); w.transient(self)
        lb = tk.Listbox(w, width=80, height=10); lb.pack(fill='both', expand=True, padx=8, pady=8); packs = kb.packs()
        for pk in packs: lb.insert('end', f"{pk['id']} — {pk['name']} (imported {pk['imported']}, sha256 {pk['file_sha256'][:12]}…)")

        def remove():
            sel = lb.curselection()
            if sel and messagebox.askyesno('Remove pack', f"Remove {packs[sel[0]]['id']} from the knowledgebase?", parent=w):
                kb.remove_pack(packs[sel[0]]['id']); lb.delete(sel[0]); packs.pop(sel[0]); self.get_kb()
        ttk.Button(w, text='Remove selected pack', command=remove).pack(anchor='e', padx=8, pady=(0, 8))

    def kb_lookup(self):
        r, c = self.selected_part()
        code = self.lib_mark.get().strip()
        if not code: return self.error('Enter or OCR a marking first')
        if r and (self.lib_pkg.get().strip() != c.get('package', '') or code != c['mark']):
            self.mutate(f'marking/package {r}', core.edit_part, r, None, code, None, None, self.lib_pkg.get().strip())
            self.lib_mark.set(code)
        try: res = self.get_kb().lookup_marking(code, self.lib_pkg.get().strip() or None, len(c['pins']) if c else None)
        except Exception as e: return self.error(e)
        self.lib_tree.delete(*self.lib_tree.get_children()); self.lookup_results = res['candidates'] + res['excluded']
        for i, cand in enumerate(self.lookup_results):
            excluded = i >= len(res['candidates'])
            ci = cand['citation']
            self.lib_tree.insert('', 'end', iid=str(i), text=('✗ ' if excluded else '') + cand['mpn'],
                                 values=(cand['package'], cand['match'] + (' (pkg/pins differ)' if excluded else ''), f"{ci['title'][:30]} p.{ci['page']}"))
        if not self.lookup_results:
            messagebox.showinfo('Look up', 'No candidates in the local knowledgebase. Import a pack or datasheet, or record the marking as unknown.', parent=self)

    def kb_set_candidate(self):
        r, c = self.selected_part(); s = self.lib_tree.selection()
        if not r or not s: return self.error('Select a component and a lookup result')
        cand = self.lookup_results[int(s[0])]
        self.mutate(f'identify {r}', core.set_identification, r, cand['mpn'], cand['manufacturer'], cand['package'], [cand['citation']], 'knowledgebase',
                    f"marking {cand['read_as']} ({cand['match']})")

    def kb_pinouts(self):
        r, c = self.selected_part()
        if not r or not c.get('identification'): return self.error('Set a candidate identification first')
        ident = c['identification']
        try: po = self.get_kb().pinouts(ident['mpn'], c.get('package') or ident.get('package') or None)
        except Exception as e: return self.error(e)
        if not po['tables']: return messagebox.showinfo('Pinouts', 'No cited pinout for this MPN/package in the knowledgebase.', parent=self)
        w = tk.Toplevel(self); w.title(f"Pinouts for {ident['mpn']}"); w.transient(self)
        txt = tk.Text(w, width=80, height=18, wrap='word'); txt.pack(fill='both', expand=True, padx=8, pady=8)
        for i, t in enumerate(po['tables'], 1):
            ci = t['citation']
            txt.insert('end', f"[{i}] {t['package']} — {ci['title']} rev {ci.get('revision','')} p.{ci['page']} (licence: {ci.get('licence','')})\n    " + ', '.join(f"{x['pin']}={x['name']}" for x in t['pins']) + '\n')
        for cf in po['conflicts']:
            txt.insert('end', f"\n⚠ CONFLICT in {cf['package']} pins {', '.join(cf['pins'])}: {' vs '.join(cf['sources'])}. Resolve with the exact datasheet revision before using pin names.\n")
        txt.configure(state='disabled')

        def apply():
            n = simpledialog.askinteger('Apply pin names', f'Table number (1–{len(po["tables"])}):', minvalue=1, maxvalue=len(po['tables']), parent=w)
            if not n: return
            if po['conflicts'] and not messagebox.askyesno('Conflicting sources', 'Sources disagree. Apply this table anyway (names stay marked as candidates)?', parent=w): return
            t = po['tables'][n - 1]
            if self.mutate(f'pin names {r}', core.apply_pin_names, r, t['pins'], t['citation']): w.destroy()
        ttk.Button(w, text='Apply pin names from table…', command=apply).pack(anchor='e', padx=8, pady=(0, 8))

    def confirm_ident(self):
        r, c = self.selected_part()
        if not r or not c.get('identification'): return self.error('Set a candidate identification first')
        ev = self.askstr('Confirm identification', f"Evidence that {r} is {c['identification']['mpn']} (full marking, logo, package, datasheet revision, measurement…):")
        if ev: self.mutate(f'confirm {r}', core.confirm_identification, r, ev)

    def clear_ident(self):
        r, c = self.selected_part()
        if r and c.get('identification'): self.mutate(f'clear identification {r}', core.clear_identification, r)

    def kb_search(self):
        try: res = self.get_kb().search(self.kb_query.get())
        except Exception as e: return self.error(e)
        w = tk.Toplevel(self); w.title('Datasheet search'); w.transient(self)
        txt = tk.Text(w, width=90, height=20, wrap='word'); txt.pack(fill='both', expand=True, padx=8, pady=8)
        for x in res or [{'snippet': 'No matches.', 'citation': {'title': '', 'page': ''}}]:
            txt.insert('end', f"{x['snippet']}\n    — {x['citation']['title']} p.{x['citation']['page']}\n\n")
        txt.configure(state='disabled')

    def kb_references(self):
        """Cited references for identified/marked parts, for AI prompts and handover."""
        if not self.include_refs.get(): return ''
        try: kb = self.get_kb()
        except Exception: return ''
        out = []
        for r, c in self.p['parts'].items():
            ident = c.get('identification') or {}
            ctx = kb.context_for(c['mark'], ident.get('mpn', ''), c.get('package') or None, len(c['pins']))
            if ctx: out.append(f'{r}:\n{ctx}')
        return '\n'.join(out)[:12000]

    # --- detection -----------------------------------------------------------
    def detect_components(self):
        p = self.image_path()
        if not p: return self.error('Import photo first')
        try:
            from . import detect
            import numpy as np
            side = self.side.get(); mm = core.mm_per_px(self.p, side)
            with Image.open(p) as im:
                arr = np.array(im.convert('RGB')); w, h = im.size
            from . import training
            model, params = training.active_detector()
            props = [dict(pr, detector=model) for pr in detect.propose_components(arr, min_size_px=(1.0 / mm) if mm else None, **params)]
        except Exception as e:
            return self.error(e)
        existing = [c['bbox'] for c in self.p['parts'].values() if c['side'] == side and c.get('bbox')]
        self.proposals = [pr for pr in self.proposals if pr['side'] != side]
        for pr in props:
            nb = [pr['box'][0] / w, pr['box'][1] / h, pr['box'][2] / w, pr['box'][3] / h]
            if any(detect.iou(nb, b) > 0.5 for b in existing): continue
            self.proposals.append(dict(pr, side=side, nbox=[min(1, max(0, v)) for v in nb]))
        self.refresh_proposals(); self.draw_overlay()
        self.status.set(f'{len(props)} proposals from {model} — unverified; accept only real components')

    def refresh_proposals(self):
        self.prop_list.delete(0, 'end')
        for i, pr in enumerate(self.proposals):
            self.prop_list.insert('end', f"P{i+1} {pr['side']} score {pr['score']:.2f}")

    def clear_proposals(self): self.proposals = []; self.refresh_proposals(); self.draw_overlay()

    def accept_proposal(self):
        sel = self.prop_list.curselection()
        if not sel: return self.error('Select a proposal first')
        pr = self.proposals[sel[0]]
        r = self.askstr('Component', 'Reference (e.g. U1, R12):')
        if not r: return
        k = self.askstr('Component', 'Type (IC, resistor, capacitor, connector...)', 'unknown')
        if k is None: return
        pins = self.askstr('Component', 'Pin numbers separated by commas:', '1,2')
        if pins is None: return
        b = pr['nbox']

        def add(p):
            ref = core.add_part(p, r, k, '', pr['side'], (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, pins.split(','))
            core.set_bbox(p, ref, b, pr['detector']); return ref
        if self.mutate(f'accept proposal {r}', add):
            self.proposals.pop(sel[0]); self.refresh_proposals(); self.draw_overlay()

    def trace_candidates(self):
        p = self.image_path()
        if not p: return self.error('Import photo first')
        try:
            import cv2, numpy as np
            with Image.open(p) as im: im.thumbnail((2000, 2000)); a = np.array(im.convert('RGB'))
            gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY); edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 130)
            lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 45, minLineLength=25, maxLineGap=7); overlay = a.copy()
            for line in ([] if lines is None else lines[:3000]):
                x1, y1, x2, y2 = map(int, line[0]); cv2.line(overlay, (x1, y1), (x2, y2), (255, 80, 0), 1)
            w = tk.Toplevel(self); w.title('Visual line candidates — NOT electrical connectivity'); img = Image.fromarray(overlay); img.thumbnail((1000, 720))
            ph = ImageTk.PhotoImage(img); lbl = ttk.Label(w, image=ph); lbl.image = ph; lbl.pack()
            ttk.Label(w, text='Edges include silkscreen, pads, components and reflections. Do not treat as copper nets.').pack(pady=8)
        except Exception as e:
            self.error('Install optional OpenCV dependency. ' + str(e))

    # --- AI ------------------------------------------------------------------
    def refresh_models(self):
        st = ai.local_status()
        names = [m['name'] for m in st['models']]
        self.model_box['values'] = names
        if st['running']:
            vis = [m['name'] for m in st['models'] if m['vision']]
            self.local_state.set(f"Ollama {st['version']} running: {len(names)} models" + (f"; photo-capable: {', '.join(vis)}" if vis else '; no photo-capable model'))
            if names and not self.model.get(): self.model.set((vis or names)[0])
        else:
            self.local_state.set('Ollama not running or not installed (Help → Setup & Downloads). Everything else works offline.')
        return st

    def pull_model(self):
        name = self.askstr('Download local model', 'Ollama model name to download (e.g. qwen2.5vl:7b). This uses the Ollama registry and may be several GB:', 'qwen2.5vl:7b')
        if not name or self.busy: return
        self.busy = True; self.status.set(f'Ollama is downloading {name}…')

        def run():
            try: res = ai.pull_model(name.strip()); msg = f'{name}: {res}'
            except Exception as e: msg = f'Download failed: {e}'
            self.after(0, lambda: (setattr(self, 'busy', False), self.status.set(msg), self.refresh_models()))
        threading.Thread(target=run, daemon=True).start()

    def _ai_inputs(self):
        q = self.question.get('1.0', 'end').strip()
        imgs = [self.folder / n for n in self.p['images'].values()] if self.include.get() and self.folder else []
        return q, imgs, (self.kb_references() if self.include_refs.get() else '')

    def ask(self):
        if self.busy: return
        m = self.model.get().strip(); q, imgs, refs = self._ai_inputs(); p = json.loads(json.dumps(self.p))
        if not m or not q: return self.error('Choose an installed model (Refresh) and enter a task')
        self.busy = True; self.status.set('Waiting for local Ollama (up to 180 seconds)…')

        def run():
            try:
                res = ai.ask_local(m, q, p, imgs, references=refs); self.after(0, lambda: self.finish_ai(res, 'local Ollama', m, 'local'))
            except Exception as e:
                self.after(0, lambda msg=str(e): self.finish_ai('ERROR: ' + msg, ok=False))
        threading.Thread(target=run, daemon=True).start()

    def finish_ai(self, res, label='AI', model='', kind='local', ok=True):
        self.busy = False; self.ai_text.delete('1.0', 'end'); self.ai_text.insert('1.0', res)
        if not ok:
            return self.status.set('AI request failed')
        r = aiprop.record(self.p, res, label, model, kind); self.dirty = True
        self.refresh_ai_proposals()
        extra = (f"; {len(r['dropped'])} items dropped" if r['dropped'] else '') + (f"; {len(r['warnings'])} warnings" if r['warnings'] else '')
        self.status.set(f"{label}: {len(r['ids'])} proposals awaiting review{extra}")
        if r['dropped'] or r['warnings']:
            self.ai_text.insert('end', '\n\n--- Studio check of this answer ---\n' + '\n'.join(r['warnings'] + r['dropped']))

    def refresh_ai_proposals(self):
        if not hasattr(self, 'ai_tree'): return
        self.ai_tree.delete(*self.ai_tree.get_children())
        for pr in self.p.get('proposals', []):
            if pr['status'] == 'pending':
                self.ai_tree.insert('', 'end', iid=pr['id'], text=aiprop.describe(pr), values=(pr['kind'], pr['origin'].get('label', '')))

    def show_ai_proposal(self):
        s = self.ai_tree.selection()
        if not s: return
        pr = core.find_proposal(self.p, s[0])
        self.ai_text.delete('1.0', 'end'); self.ai_text.insert('1.0', aiprop.describe(pr) + '\n\n' + json.dumps(pr['data'], indent=2, ensure_ascii=False)
                                                               + f"\n\nFrom: {pr['origin'].get('label')} {pr['origin'].get('model', '')}")

    def decide_ai(self, accept):
        s = self.ai_tree.selection()
        if not s: return self.error('Select a proposal first')
        pr = core.find_proposal(self.p, s[0])
        what = 'Accept as an UNVERIFIED candidate' if accept else 'Reject'
        note = self.askstr('AI proposal', f'{what}: {aiprop.describe(pr)}\nReviewer note (why):', '')
        if note is None: return
        try: self.mutate(('accept' if accept else 'reject') + ' AI proposal', core.decide_proposal, s[0], accept, note)
        except Exception as e: self.error(e)

    def ask_cloud(self):
        if self.busy: return
        q, imgs, refs = self._ai_inputs()
        w = tk.Toplevel(self); w.title('Send to cloud AI — preview'); w.transient(self); self._last_dialog = w
        top = ttk.Frame(w, padding=6); top.pack(fill='x')
        ttk.Label(top, text='Provider').pack(side='left'); prov = tk.StringVar(value='anthropic')
        ttk.Combobox(top, textvariable=prov, values=list(cloud.PROVIDERS), state='readonly', width=12).pack(side='left', padx=4)
        txt = tk.Text(w, width=110, height=28, wrap='word'); txt.pack(fill='both', expand=True, padx=6)
        agree = tk.BooleanVar(value=False); state = {}
        chk = ttk.Checkbutton(w, variable=agree); chk.pack(anchor='w', padx=6)
        bottom = ttk.Frame(w, padding=6); bottom.pack(fill='x')

        def preview(*_):
            agree.set(False); txt.configure(state='normal'); txt.delete('1.0', 'end')
            try:
                state['pv'] = cloud.build_preview(prov.get(), q, self.p, imgs, refs)
                key, where = cloud.get_key(prov.get(), self.session_keys)
                txt.insert('1.0', f'Credential: {where}\n' + cloud.preview_text(state['pv']))
                chk.configure(text=f"I have reviewed this and consent to send it to {cloud.PROVIDERS[prov.get()]['label']}")
            except Exception as e:
                state.pop('pv', None); txt.insert('1.0', f'Cannot prepare the request: {e}'); chk.configure(text='')
            txt.configure(state='disabled')

        def send():
            pv = state.get('pv')
            if not pv or not agree.get(): return self.error('Tick the consent box after reviewing the preview')
            digest = pv['digest']; w.destroy(); self.busy = True; self.status.set(f"Sending to {pv['host']}…")

            def run():
                try:
                    r = cloud.send(pv, digest, self.session_keys)
                    self.after(0, lambda: (self.finish_ai(r['text'], r['label'], r['model'], 'cloud'), self.status.set(self.status.get() + f" • cost ≈ ${r['cost_usd']:.4f}")))
                except Exception as e:
                    self.after(0, lambda msg=str(e): self.finish_ai('ERROR: ' + msg, ok=False))
            threading.Thread(target=run, daemon=True).start()
        prov.trace_add('write', preview)
        ttk.Button(bottom, text='Settings & keys…', command=self.cloud_settings).pack(side='left')
        ttk.Button(bottom, text='Refresh preview', command=preview).pack(side='left', padx=4)
        ttk.Button(bottom, text='Cancel', command=w.destroy).pack(side='right')
        ttk.Button(bottom, text='Send', command=send).pack(side='right', padx=4)
        preview()
        return state

    def cloud_settings(self):
        s = cloud.load_settings()
        w = tk.Toplevel(self); w.title('Cloud AI settings (optional)'); w.transient(self); self._last_dialog = w
        f = ttk.Frame(w, padding=8); f.pack(fill='both', expand=True)
        ttk.Label(f, text='Cloud AI is optional and off until you set a monthly cap. Every request shows a preview and needs your consent. '
                          'Keys are kept in the OS credential store, an environment variable or for this session only — never in project or settings files.',
                  wraplength=520).grid(row=0, column=0, columnspan=3, sticky='w')
        cap = tk.StringVar(value=str(s['monthly_cap_usd'])); fb = tk.BooleanVar(value=s['fallbacks'])
        ttk.Label(f, text='Monthly cap (USD)').grid(row=1, column=0, sticky='w'); ttk.Entry(f, textvariable=cap, width=10).grid(row=1, column=1, sticky='w')
        ttk.Label(f, text=f'Spent this month: ${cloud.spent_this_month(s):.4f}').grid(row=1, column=2, sticky='w')
        ttk.Checkbutton(f, text='Claude: let the API retry a declined request on a fallback model (counted at 1.25× in the cost estimate)', variable=fb).grid(row=2, column=0, columnspan=3, sticky='w')
        prov = tk.StringVar(value='anthropic')
        ttk.Label(f, text='Provider').grid(row=3, column=0, sticky='w')
        ttk.Combobox(f, textvariable=prov, values=list(cloud.PROVIDERS), state='readonly', width=12).grid(row=3, column=1, sticky='w')
        fields = {k: tk.StringVar() for k in ('model', 'price_in', 'price_out', 'max_output_tokens')}
        labels = {'model': 'Model name', 'price_in': 'USD per 1M input tokens', 'price_out': 'USD per 1M output tokens', 'max_output_tokens': 'Max output tokens'}
        for i, k in enumerate(fields):
            ttk.Label(f, text=labels[k]).grid(row=4 + i, column=0, sticky='w'); ttk.Entry(f, textvariable=fields[k], width=30).grid(row=4 + i, column=1, columnspan=2, sticky='w')
        note = tk.StringVar(); keyst = tk.StringVar()
        ttk.Label(f, textvariable=note, wraplength=520, foreground='#55756a').grid(row=8, column=0, columnspan=3, sticky='w')
        ttk.Label(f, textvariable=keyst).grid(row=9, column=0, columnspan=3, sticky='w')
        cur = {'p': 'anthropic'}

        def stash():
            c = s['providers'][cur['p']]
            c['model'] = fields['model'].get().strip()
            for k in ('price_in', 'price_out'):
                v = fields[k].get().strip(); c[k] = float(v) if v not in ('', 'None') else None
            c['max_output_tokens'] = max(256, int(fields['max_output_tokens'].get() or 16000))

        def load(*_):
            if cur['p'] != prov.get():
                try: stash()
                except ValueError as e: return self.error(e)
            cur['p'] = prov.get(); c = s['providers'][cur['p']]
            for k in fields: fields[k].set('' if c.get(k) is None else str(c[k]))
            note.set(cloud.PROVIDERS[cur['p']]['price_note'] + ' Keys: ' + cloud.PROVIDERS[cur['p']]['keys_url'])
            keyst.set('Key: ' + cloud.get_key(cur['p'], self.session_keys)[1] + ('' if cloud.keyring_backend() else ' • OS credential store not available'))
        prov.trace_add('write', load)

        def set_key(store):
            k = simpledialog.askstring('API key', f"{cloud.PROVIDERS[cur['p']]['label']} API key:", show='•', parent=w)
            if not k: return
            try:
                if store: cloud.store_key(cur['p'], k)
                else: self.session_keys[cur['p']] = k.strip()
            except Exception as e: return self.error(e)
            load()

        def remove_key():
            cloud.delete_key(cur['p']); self.session_keys.pop(cur['p'], None); load()

        def save():
            try:
                stash(); s['monthly_cap_usd'] = max(0.0, float(cap.get() or 0)); s['fallbacks'] = fb.get(); cloud.save_settings(s)
            except Exception as e: return self.error(e)
            w.destroy(); self.status.set('Cloud AI settings saved')
        row = ttk.Frame(f); row.grid(row=10, column=0, columnspan=3, sticky='we', pady=6)
        ttk.Button(row, text='Save key in OS credential store…', command=lambda: set_key(True)).pack(side='left')
        ttk.Button(row, text='Use key for this session…', command=lambda: set_key(False)).pack(side='left', padx=4)
        ttk.Button(row, text='Remove key', command=remove_key).pack(side='left')
        row = ttk.Frame(f); row.grid(row=11, column=0, columnspan=3, sticky='e')
        ttk.Button(row, text='Save', command=save).pack(side='left', padx=4); ttk.Button(row, text='Cancel', command=w.destroy).pack(side='left')
        load()
        return {'save': save, 'fields': fields, 'cap': cap, 'prov': prov}

    # --- analysis, diagnosis and reports ---------------------------------------
    def run_analysis(self):
        a = analysis.analyse(self.p)
        self.an_text.delete('1.0', 'end'); self.an_text.insert('1.0', analysis.summary_text(a))
        return a

    def save_report(self):
        f = filedialog.asksaveasfilename(title='Save engineering report', defaultextension='.html',
                                         filetypes=[('HTML (print to PDF from a browser)', '*.html'), ('Markdown', '*.md')])
        if not f: return
        try:
            text, _ = report.build(self.p, 'md' if f.lower().endswith('.md') else 'html')
            core._atomic_write(Path(f), text)
        except Exception as e:
            return self.error(e)
        core.log(self.p, 'report', Path(f).name); self.dirty = True
        self.status.set(f'Report saved: {f}')

    def refresh_diagnosis(self):
        if not hasattr(self, 'diag_tree'): return
        self.diag_tree.delete(*self.diag_tree.get_children())
        for d in self.p.get('diagnosis', []):
            self.diag_tree.insert('', 'end', iid=d['id'], text=d['symptom'][:60], values=(d['hazard'], d['status']))

    def show_diagnosis(self):
        s = self.diag_tree.selection()
        if not s: return
        d = next(x for x in self.p['diagnosis'] if x['id'] == s[0])
        meas = {m['id']: m for m in self.p['measurements']}
        obs = [f"{meas[i]['a']}–{meas[i]['b']} {meas[i]['mode']} {meas[i]['value']} {meas[i]['unit']} ({meas[i]['power_state']})" for i in d['observations'] if i in meas]
        txt = (f"Symptom: {d['symptom']}\nHazard: {d['hazard']}" + (f"\n{core.SAFETY_GATE}" if d['hazard'] != 'low-voltage' else '')
               + '\nObserved readings:\n  ' + ('\n  '.join(obs) or 'none linked') + '\nAlternative causes:\n  ' + ('\n  '.join(d['hypotheses']) or 'none recorded')
               + f"\nNext safe check: {d['next_check'] or '—'}\nStatus: {d['status']}\nVerified outcome: {d['outcome'] or '—'}")
        self.an_text.delete('1.0', 'end'); self.an_text.insert('1.0', txt)

    def diagnosis_dialog(self):
        w = tk.Toplevel(self); w.title('New diagnosis entry'); w.transient(self); self._last_dialog = w
        f = ttk.Frame(w, padding=8); f.pack(fill='both', expand=True)
        sym = tk.StringVar(); haz = tk.StringVar(value='low-voltage'); nxt = tk.StringVar(); ack = tk.BooleanVar(value=False)
        ttk.Label(f, text='Symptom (what is observed, not the presumed cause)').pack(anchor='w'); ttk.Entry(f, textvariable=sym, width=70).pack(fill='x')
        ttk.Label(f, text='Equipment hazard class').pack(anchor='w'); ttk.Combobox(f, textvariable=haz, values=core.HAZARDS, state='readonly').pack(anchor='w')
        gate = ttk.Label(f, text='', wraplength=520, foreground='#a33'); gate.pack(anchor='w')
        ackb = ttk.Checkbutton(f, text='I will work only under qualified procedures for this hazard', variable=ack)
        def hz(*_):
            hazardous = haz.get() != 'low-voltage'
            gate.configure(text=core.SAFETY_GATE if hazardous else '')
            (ackb.pack(anchor='w') if hazardous else ackb.pack_forget())
        haz.trace_add('write', hz)
        ttk.Label(f, text='Linked readings (select any that were observed)').pack(anchor='w')
        lb = tk.Listbox(f, selectmode='multiple', height=5, exportselection=False); lb.pack(fill='x')
        mids = [m['id'] for m in self.p['measurements']]
        for m in self.p['measurements']: lb.insert('end', f"{m['a']}–{m['b']} {m['mode']} {m['value']} {m['unit']} ({m['power_state']})")
        ttk.Label(f, text='Alternative causes (one per line; hypotheses, not conclusions)').pack(anchor='w')
        hyp = tk.Text(f, height=4, width=70); hyp.pack(fill='x')
        ttk.Label(f, text='Next SAFE check (prefer unpowered measurements)').pack(anchor='w'); ttk.Entry(f, textvariable=nxt, width=70).pack(fill='x')
        def ok():
            if self.mutate('add diagnosis', core.add_diagnosis, sym.get(), haz.get(), [mids[i] for i in lb.curselection()],
                           hyp.get('1.0', 'end').splitlines(), nxt.get(), ack.get()) is None:
                return  # refused (error shown); keep the dialog open
            w.destroy()
        ttk.Button(f, text='Add entry', command=ok).pack(anchor='e', pady=4)
        return {'symptom': sym, 'hazard': haz, 'ack': ack, 'ok': ok, 'next': nxt}

    def diagnosis_outcome(self):
        s = self.diag_tree.selection()
        if not s: return self.error('Select a diagnosis entry first')
        out = self.askstr('Verified outcome', 'Outcome with before/after readings and the functional test (leave empty to keep it open):', '')
        if out is None: return
        if out.strip(): self.mutate('resolve diagnosis', core.update_diagnosis, s[0], 'resolved', out)
        else:
            nxt = self.askstr('Next safe check', 'Next safe check:', '')
            if nxt is not None: self.mutate('update diagnosis', core.update_diagnosis, s[0], None, None, nxt)

    # --- training studio ----------------------------------------------------------
    def training_studio(self):
        from . import training
        w = tk.Toplevel(self); w.title('Training studio'); w.geometry('900x560'); self._last_dialog = w
        f = ttk.Frame(w, padding=8); f.pack(fill='both', expand=True)
        ttk.Label(f, text='Datasets are built only from reviewed annotations of boards you are licensed to use, split by board family. '
                          'Model versions need held-out test results; activation and rollback are logged.', wraplength=860).pack(anchor='w')
        tree = ttk.Treeview(f, columns=('f1', 'p', 'r', 'dataset', 'licence', 'active'), show='tree headings', height=8)
        for c, t, wd in (('#0', 'Model version', 230), ('f1', 'Test F1', 70), ('p', 'Precision', 70), ('r', 'Recall', 70), ('dataset', 'Dataset', 170), ('licence', 'Licence', 120), ('active', 'Active', 60)):
            tree.heading(c, text=t); tree.column(c, width=wd)
        tree.pack(fill='x', pady=4)
        info = tk.Text(f, height=12, wrap='word'); info.pack(fill='both', expand=True)

        def refresh():
            tree.delete(*tree.get_children()); r = training.load_registry(); act = r['active'].get('detector', 'builtin')
            tree.insert('', 'end', iid='builtin', text='builtin (classical-baseline-v1)', values=('', '', '', '', 'MIT', '✓' if act == 'builtin' else ''))
            for m in r['models']:
                mt = m['metrics']
                tree.insert('', 'end', iid=m['id'], text=m['id'], values=(mt.get('f1', ''), mt.get('precision', ''), mt.get('recall', ''),
                                                                         f"{m['dataset']['name']} v{m['dataset']['version']}", m['licence'], '✓' if act == m['id'] else ''))

        def show(text):
            info.delete('1.0', 'end'); info.insert('1.0', text)

        def activate():
            sel = tree.selection()
            if not sel: return self.error('Select a model version')
            try: training.activate('detector', sel[0])
            except PermissionError as e:
                reason = self.askstr('Override', f'{e}\nReason for activating anyway:', '')
                if not reason: return
                try: training.activate('detector', sel[0], True, reason)
                except Exception as e2: return self.error(e2)
            except Exception as e: return self.error(e)
            refresh(); show(f'Active detector: {training.active_detector()[0]}')

        def rollback():
            try: show(f'Rolled back to {training.rollback("detector")}')
            except Exception as e: return self.error(e)
            refresh()

        def tune(folder=None):
            folder = folder or filedialog.askdirectory(title='Dataset folder (contains dataset.json)', parent=w)
            if not folder: return
            try: ds = training.load_dataset(folder)
            except Exception as e: return self.error(e)
            show(f"Tuning on {ds['name']} (train: {', '.join(ds['splits']['train'])}; held-out test: {', '.join(ds['splits']['test'])})…")
            res = {}

            def run():
                try: res['r'] = training.tune_detector(ds)
                except Exception as e: res['e'] = e
                self.after(0, done)

            def done():
                if 'e' in res: return self.error(res['e'])
                r = res['r']; t, b = r['test'], r['baseline_test']
                show(f"Best parameters (chosen on train): {r['params']}\nTrain F1 {r['train']['f1']}"
                     + (f", val F1 {r['val']['f1']}" if r['val'] else '') + f"\nHeld-out test: precision {t['precision']}, recall {t['recall']}, F1 {t['f1']} "
                     f"({t['images']} images)\nBuilt-in baseline on the same test split: precision {b['precision']}, recall {b['recall']}, F1 {b['f1']}")
                lic_default = ds['licences'][0] if len(ds['licences']) == 1 else 'authorized-private'
                lic = self.askstr('Register model version', f"Licence for this version ({', '.join(training.LICENCES)}):", lic_default)
                if not lic: return
                try: mid = training.register('detector', 'tuned-baseline', t, ds, lic.strip(), params=r['params'], notes=f"grid {r['grid_size']}")
                except Exception as e: return self.error(e)
                refresh(); info.insert('end', f'\nRegistered {mid}. Activate it to use it for Detect.')
            threading.Thread(target=run, daemon=True).start()
            return res

        row = ttk.Frame(f); row.pack(fill='x', pady=4)
        for t, fn in (('Build dataset from projects…', lambda: self.dataset_builder(w)), ('Tune detector on dataset…', tune),
                      ('Activate selected', activate), ('Roll back', rollback)):
            ttk.Button(row, text=t, command=fn).pack(side='left', padx=2)
        refresh(); show(f'Active detector: {training.active_detector()[0]}. Registry: {training.registry_dir()}')
        return {'tree': tree, 'tune': tune, 'activate': activate, 'rollback': rollback, 'refresh': refresh, 'info': info}

    def dataset_builder(self, parent):
        from . import training
        w = tk.Toplevel(parent); w.title('Build dataset'); self._last_dialog = w
        f = ttk.Frame(w, padding=8); f.pack(fill='both', expand=True)
        ttk.Label(f, text='Add Studio project folders you are licensed to use. Family = boards of the same design/revision (kept in one split).', wraplength=640).pack(anchor='w')
        tree = ttk.Treeview(f, columns=('licence', 'family', 'source'), show='tree headings', height=6)
        for c, t in (('#0', 'Project'), ('licence', 'Licence'), ('family', 'Family'), ('source', 'Source')): tree.heading(c, text=t)
        tree.pack(fill='both', expand=True)
        boards = []
        lic = tk.StringVar(value='own-work'); fam = tk.StringVar(); src = tk.StringVar(); name = tk.StringVar(value='my-boards')
        row = ttk.Frame(f); row.pack(fill='x', pady=3)
        ttk.Label(row, text='Licence').pack(side='left'); ttk.Combobox(row, textvariable=lic, values=training.LICENCES, state='readonly', width=18).pack(side='left')
        ttk.Label(row, text='Family').pack(side='left'); ttk.Entry(row, textvariable=fam, width=14).pack(side='left')
        ttk.Label(row, text='Source').pack(side='left'); ttk.Entry(row, textvariable=src, width=18).pack(side='left')

        def add(folder=None):
            folder = folder or filedialog.askdirectory(title='Studio project folder', parent=w)
            if not folder: return
            if not fam.get().strip() or not src.get().strip(): return self.error('Enter the board family and source first')
            boards.append({'folder': folder, 'licence': lic.get(), 'family': fam.get().strip(), 'source': src.get().strip()})
            tree.insert('', 'end', text=Path(folder).name, values=(lic.get(), fam.get().strip(), src.get().strip()))

        def build(out=None):
            out = out or filedialog.askdirectory(title='Empty folder for the dataset', parent=w)
            if not out: return
            try: ds = training.build_dataset(boards, out, name.get().strip() or 'dataset')
            except Exception as e: return self.error(e)
            messagebox.showinfo('Dataset', f"{len(ds['boards'])} boards; train {ds['splits']['train']}, val {ds['splits']['val']}, test {ds['splits']['test']}.\n"
                                f"{'Open licences only.' if ds['shareable'] else 'Contains private licences: do not publish.'}", parent=w)
            w.destroy()
        row = ttk.Frame(f); row.pack(fill='x')
        ttk.Label(row, text='Dataset name').pack(side='left'); ttk.Entry(row, textvariable=name, width=20).pack(side='left')
        ttk.Button(row, text='Add project…', command=add).pack(side='left', padx=4); ttk.Button(row, text='Create dataset…', command=build).pack(side='left')
        return {'add': add, 'build': build, 'family': fam, 'source': src, 'licence': lic, 'boards': boards}

    def handover(self):
        f = filedialog.askdirectory(title='Export context for external agent')
        if not f: return
        if not messagebox.askyesno('Agent handover', 'Export project context, including notes and measurements, for manual review before sharing?', parent=self): return
        try:
            ai.handover(self.p, f, self.question.get('1.0', 'end').strip(), self.kb_references())
            messagebox.showinfo('Exported', 'Review AGENT_TASK.md and project-context.json before sharing. Photos are not copied automatically.', parent=self)
        except Exception as e:
            self.error(e)

    def import_review(self):
        f = filedialog.askopenfilename(filetypes=[('Text/JSON', '*.txt *.md *.json'), ('All files', '*')])
        if not f: return
        try:
            if Path(f).stat().st_size > 2_000_000: raise ValueError('Agent response too large')
            res = Path(f).read_text(encoding='utf-8')
        except Exception as e:
            return self.error(e)
        self.finish_ai(res, 'external agent', Path(f).name, 'agent')

    def help(self):
        messagebox.showinfo('Workflow', '1. New project, then import front/back photos (File → Stitch for overlapping shots).\n'
                            '2. Rotate/mirror each side for viewing; place 4+ landmarks on both sides and compute registration. Calibrate scale.\n'
                            '3. Click to add parts, select a part and locate pins. Components on the other side are shown projected (dashed).\n'
                            '4. Record candidate connections and measurements. Mark verified (electrical) only after verification.\n'
                            '5. Export verified nets, connectivity report and SVG. Ctrl+Z / Ctrl+Y undo/redo.\n'
                            '6. Optional local Ollama or external agent handover.\nSee Setup & Downloads, README.md and docs/AI_ENGINEERING_PROTOCOL.md.', parent=self)


def main():
    from .cli import main as cli_main
    raise SystemExit(cli_main())


if __name__ == '__main__': main()
