import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
import shutil, uuid, threading, json
from PIL import Image, ImageTk, ImageOps
from . import core, ai
from .setup import show_setup

class Studio(tk.Tk):
    def __init__(self):
        super().__init__();self.title('PCB Reverse Engineering Studio | 0.2.0 Alpha');self.geometry('1350x840');self.minsize(1000,620)
        self.p=core.new_project();self.folder=None;self.side=tk.StringVar(value='front');self.zoom=1.;self.photo=None;self.click_mode='part';self.dirty=False;self.busy=False
        self.protocol('WM_DELETE_WINDOW',self.close_app)
        self.style=ttk.Style(self);self.style.theme_use('clam');self.style.configure('TButton',padding=6);self.style.configure('Header.TLabel',font=('TkDefaultFont',18,'bold'),foreground='#155c42');self.style.configure('Treeview',rowheight=25)
        menu=tk.Menu(self);help_menu=tk.Menu(menu,tearoff=False);help_menu.add_command(label='Setup & Downloads',command=lambda:show_setup(self));help_menu.add_command(label='Workflow',command=self.help);menu.add_cascade(label='Help',menu=help_menu);self.config(menu=menu)
        top=ttk.Frame(self,padding=10);top.pack(fill='x');ttk.Label(top,text='PCB REVERSE ENGINEERING STUDIO',style='Header.TLabel').pack(side='left');ttk.Label(top,text='OPEN SOURCE / LOCAL FIRST',foreground='#55756a').pack(side='right')
        bar=ttk.Frame(self,padding=(10,0,10,8));bar.pack(fill='x')
        for t,f in [('New',self.new),('Open project',self.open),('Save',self.save),('Import photo',self.import_image),('Export',self.export),('Setup',lambda:show_setup(self)),('Help',self.help)]:ttk.Button(bar,text=t,command=f).pack(side='left',padx=2)
        ttk.Label(bar,text='Side:').pack(side='left',padx=(20,5));cb=ttk.Combobox(bar,textvariable=self.side,values=['front','back'],state='readonly',width=8);cb.pack(side='left');cb.bind('<<ComboboxSelected>>',lambda e:self.redraw())
        for t,f in [('−',lambda:self.scale(.8)),('+',lambda:self.scale(1.25)),('Fit',lambda:self.fit()),('OCR crop',self.ocr),('Trace candidates',self.trace_candidates)]:ttk.Button(bar,text=t,command=f).pack(side='left',padx=2)
        pan=ttk.Panedwindow(self,orient='horizontal');pan.pack(fill='both',expand=True,padx=10,pady=(0,6));left=ttk.Frame(pan,padding=5);middle=ttk.Frame(pan);right=ttk.Frame(pan,padding=5);pan.add(left,weight=1);pan.add(middle,weight=4);pan.add(right,weight=2)
        ttk.Label(left,text='PROJECT / COMPONENTS',font=('TkDefaultFont',11,'bold')).pack(anchor='w',pady=5)
        self.title_label=ttk.Label(left,text='Untitled');self.title_label.pack(anchor='w')
        self.parts=ttk.Treeview(left,columns=('kind','mark'),show='tree headings',selectmode='browse',height=14);self.parts.heading('#0',text='Ref');self.parts.heading('kind',text='Type');self.parts.heading('mark',text='Marking');self.parts.column('#0',width=55);self.parts.column('kind',width=83);self.parts.column('mark',width=100);self.parts.pack(fill='both',expand=True);self.parts.bind('<<TreeviewSelect>>',lambda e:self.redraw())
        ttk.Button(left,text='Add component (click image)',command=lambda:self.set_mode('part')).pack(fill='x',pady=3);ttk.Button(left,text='Locate pin (click image)',command=lambda:self.set_mode('pin')).pack(fill='x',pady=3);ttk.Button(left,text='Delete selected component',command=self.delete_part).pack(fill='x',pady=3)
        self.mode_label=ttk.Label(middle,text='Click PCB to add component',padding=5);self.mode_label.pack(fill='x')
        cf=ttk.Frame(middle);cf.pack(fill='both',expand=True);self.canvas=tk.Canvas(cf,bg='#14251f',highlightthickness=0);xs=ttk.Scrollbar(cf,orient='horizontal',command=self.canvas.xview);ys=ttk.Scrollbar(cf,orient='vertical',command=self.canvas.yview);self.canvas.configure(xscrollcommand=xs.set,yscrollcommand=ys.set);xs.pack(side='bottom',fill='x');ys.pack(side='right',fill='y');self.canvas.pack(fill='both',expand=True);self.canvas.bind('<Button-1>',self.click);self.canvas.bind('<ButtonPress-2>',lambda e:self.canvas.scan_mark(e.x,e.y));self.canvas.bind('<B2-Motion>',lambda e:self.canvas.scan_dragto(e.x,e.y,gain=1));self.canvas.bind('<Configure>',lambda e:self.redraw())
        nb=ttk.Notebook(right);nb.pack(fill='both',expand=True);nt=ttk.Frame(nb,padding=7);mt=ttk.Frame(nb,padding=7);at=ttk.Frame(nb,padding=7);nb.add(nt,text='Nets');nb.add(mt,text='Measurements');nb.add(at,text='AI assistant')
        self.net_tree=ttk.Treeview(nt,columns=('state',),show='tree headings',height=12);self.net_tree.heading('#0',text='Connection');self.net_tree.heading('state',text='Evidence');self.net_tree.column('#0',width=190);self.net_tree.column('state',width=90);self.net_tree.pack(fill='both',expand=True)
        for t,f in [('Add connection',self.connection),('Change evidence state…',self.change_state),('Delete selected connection',self.delete_connection),('View verified nets',self.show_nets),('Connectivity report',self.show_report)]:ttk.Button(nt,text=t,command=f).pack(fill='x',pady=3)
        ttk.Label(nt,text='Only verified (electrical) links merge nets.\nVisual, inferred and unknown records stay separate; AI links remain candidates.',wraplength=280).pack(pady=5)
        self.meas=ttk.Treeview(mt,columns=('value',),show='tree headings',height=12);self.meas.heading('#0',text='Test');self.meas.heading('value',text='Reading');self.meas.column('#0',width=180);self.meas.column('value',width=100);self.meas.pack(fill='both',expand=True);ttk.Button(mt,text='Add measurement',command=self.measure).pack(fill='x',pady=4);ttk.Button(mt,text='View conditions',command=self.show_measure).pack(fill='x')
        ttk.Label(at,text='Local Ollama model').pack(anchor='w');self.model=tk.StringVar(value='');ttk.Entry(at,textvariable=self.model).pack(fill='x',pady=3);ttk.Button(at,text='Download & configure AI',command=lambda:show_setup(self)).pack(fill='x',pady=3);ttk.Label(at,text='Question / engineering task').pack(anchor='w');self.question=tk.Text(at,height=5,wrap='word');self.question.insert('1.0','Review the components and propose the next safe verification checks.');self.question.pack(fill='x');self.include=tk.BooleanVar(value=False);ttk.Checkbutton(at,text='Include PCB photos (local only)',variable=self.include).pack(anchor='w');ttk.Button(at,text='Ask local model',command=self.ask).pack(fill='x',pady=3);ttk.Button(at,text='Export external agent task',command=self.handover).pack(fill='x',pady=3);ttk.Button(at,text='Import agent findings as notes',command=self.import_review).pack(fill='x',pady=3);self.ai_text=tk.Text(at,height=15,wrap='word');self.ai_text.pack(fill='both',expand=True);ttk.Label(at,text='AI output is never merged into verified nets automatically.',wraplength=280).pack(pady=4)
        self.status=tk.StringVar(value='Ready • no network calls unless explicitly requested');ttk.Label(self,textvariable=self.status,padding=8).pack(fill='x');self.refresh()
    def error(self,e):messagebox.showerror('PCB Studio',str(e),parent=self)
    def askstr(self,t,p,initial=''):return simpledialog.askstring(t,p,initialvalue=initial,parent=self)
    def guard(self):return not self.dirty or messagebox.askyesno('Unsaved edits','Discard unsaved edits?',parent=self)
    def new(self):
        if self.busy or not self.guard():return
        n=self.askstr('New project','Board/project name:','Untitled');
        if n is None:return
        f=filedialog.askdirectory(title='Select an empty project folder');
        if not f:return
        if (Path(f)/'project.json').exists():return self.error('Project already exists in this folder')
        self.p=core.new_project(n);self.folder=Path(f);self.dirty=True;self.save();self.refresh()
    def open(self):
        if self.busy or not self.guard():return
        f=filedialog.askdirectory(title='Open project folder');
        if f:
            try:
                self.p=core.load(f);self.folder=Path(f);self.dirty=False;self.zoom=1;self.refresh()
                problems=core.verify_images(self.p,self.folder)
                if problems:messagebox.showwarning('Source image check','Annotations may not match the stored photographs:\n'+'\n'.join(problems),parent=self)
            except Exception as e:self.error(e)
    def save(self):
        if not self.folder:
            f=filedialog.askdirectory(title='Choose project folder');
            if not f:return False
            if (Path(f)/'project.json').exists():self.error('Existing project: choose another folder');return False
            self.folder=Path(f)
        try:core.save(self.p,self.folder);self.dirty=False;self.status.set('Project saved locally');return True
        except Exception as e:self.error(e);return False
    def close_app(self):
        if self.guard():self.destroy()
    def import_image(self):
        if not self.folder and not self.save():return
        f=filedialog.askopenfilename(filetypes=[('Images','*.jpg *.jpeg *.png *.webp *.tif *.tiff *.bmp'),('All files','*')]);
        if not f:return
        try:
            with Image.open(f) as im:
                if im.width*im.height>80_000_000:raise ValueError('Image exceeds 80 megapixels; use a cropped image')
                if self.side.get() in self.p['images'] and any(c['side']==self.side.get() for c in self.p['parts'].values()):
                    if not messagebox.askyesno('Replace image','Existing normalized component coordinates may be wrong on a new image. Replace anyway?',parent=self):return
                im=ImageOps.exif_transpose(im).convert('RGB');name=self.side.get()+'-'+uuid.uuid4().hex[:8]+'.png';im.save(self.folder/name);size=im.size
            core.record_image(self.p,self.side.get(),self.folder,name,size[0],size[1],f);self.dirty=True;self.zoom=1.;self.redraw();self.save()
        except Exception as e:self.error(e)
    def image_path(self):
        name=self.p['images'].get(self.side.get());return self.folder/name if self.folder and name else None
    def redraw(self):
        self.canvas.delete('all');p=self.image_path();self.iw=self.ih=0
        if not p or not p.exists():self.canvas.create_text(20,20,text='Import front or back PCB photograph',anchor='nw',fill='#c6e0d4',font=('TkDefaultFont',14));return
        try:
            with Image.open(p) as im:
                base=min(max(100,self.canvas.winfo_width())/im.width,max(100,self.canvas.winfo_height())/im.height);s=min(base*self.zoom,6500/max(im.size));self.iw=max(1,int(im.width*s));self.ih=max(1,int(im.height*s));self.photo=ImageTk.PhotoImage(im.resize((self.iw,self.ih),Image.Resampling.LANCZOS))
            self.canvas.create_image(0,0,anchor='nw',image=self.photo);self.canvas.configure(scrollregion=(0,0,self.iw,self.ih))
            positions={}
            for r,c in self.p['parts'].items():
                if c['side']!=self.side.get():continue
                x,y=c['x']*self.iw,c['y']*self.ih;self.canvas.create_rectangle(x-7,y-7,x+7,y+7,outline='#71ffbb' if r in self.parts.selection() else '#ffc857',width=2);self.canvas.create_text(x+10,y-10,text=r,anchor='w',fill='white',font=('TkDefaultFont',11,'bold'))
                for pin,pos in c['pins'].items():
                    if pos:
                        px,py=pos[0]*self.iw,pos[1]*self.ih;positions[f'{r}:{pin}']=(px,py);self.canvas.create_oval(px-3,py-3,px+3,py+3,fill='#ffcc66',outline='');self.canvas.create_text(px+5,py,text=pin,anchor='w',fill='white')
            for e in self.p['connections']:
                if e['state']!='rejected' and e['a'] in positions and e['b'] in positions:self.canvas.create_line(*positions[e['a']],*positions[e['b']],fill='#53e59a' if e['state']=='electrical' else '#efb74f',dash=() if e['state']=='electrical' else (5,4),width=2)
        except Exception as e:self.status.set(str(e))
    def scale(self,v):self.zoom=max(.2,min(20,self.zoom*v));self.redraw()
    def fit(self):self.zoom=1.;self.redraw()
    def set_mode(self,m):self.click_mode=m;self.mode_label.configure(text='Click image to '+('add component' if m=='part' else 'locate a pin of selected component'))
    def click(self,e):
        if not self.iw or not self.ih:return
        x=self.canvas.canvasx(e.x)/self.iw;y=self.canvas.canvasy(e.y)/self.ih
        if not 0<=x<=1 or not 0<=y<=1:return
        if self.click_mode=='pin':
            s=self.parts.selection();
            if not s:return self.error('Select component first')
            r=s[0];c=self.p['parts'][r]
            if c['side']!=self.side.get():return self.error('Component is on another side')
            pin=self.askstr('Pin location','Pin: '+', '.join(c['pins']));
            if pin is None:return
            if pin not in c['pins']:return self.error('Unknown pin')
            c['pins'][pin]=[x,y];self.dirty=True;self.redraw();return
        r=self.askstr('Component','Reference (e.g. U1, R12):');
        if not r:return
        k=self.askstr('Component','Type (IC, resistor, capacitor, connector...)','unknown');
        if k is None:return
        m=self.askstr('Component','Visible marking / verified part number:','');
        if m is None:return
        pins=self.askstr('Component','Pin numbers separated by commas (e.g. 1,2):','1,2');
        if pins is None:return
        try:core.add_part(self.p,r,k,m,self.side.get(),x,y,pins.split(','));self.changed()
        except Exception as ex:self.error(ex)
    def changed(self):self.dirty=True;self.refresh()
    def refresh(self):
        sel=self.parts.selection();self.parts.delete(*self.parts.get_children());self.net_tree.delete(*self.net_tree.get_children());self.meas.delete(*self.meas.get_children());self.title_label.config(text=self.p['name'])
        for r,c in self.p['parts'].items():self.parts.insert('','end',iid=r,text=r,values=(c['kind'],c['mark']))
        if sel and self.parts.exists(sel[0]):self.parts.selection_set(sel[0])
        for e in self.p['connections']:self.net_tree.insert('','end',iid=e['id'],text=e['a']+' ↔ '+e['b'],values=(core.STATE_LABELS[e['state']]+('' if e['source']=='manual' else f" [{e['source']}]"),))
        for i,m in enumerate(self.p['measurements']):self.meas.insert('','end',iid=str(i),text=m['a']+' ↔ '+m['b'],values=(f'{m["value"]} {m["unit"]}',))
        self.redraw();self.status.set(f'{len(self.p["parts"])} components • {len(self.p["connections"])} connection records • {len(self.p["measurements"])} readings'+(' • unsaved' if self.dirty else ''))
    def delete_part(self):
        s=self.parts.selection()
        if not s:return
        r=s[0]
        if messagebox.askyesno('Delete component','Delete component and related connections and measurements?',parent=self):
            core.delete_part(self.p,r);self.changed()
    def endpoint_dialog(self,title,fields,callback):
        ends=core.endpoints(self.p)
        if len(ends)<2:return self.error('Add at least two pins first')
        w=tk.Toplevel(self);w.title(title);w.transient(self);w.grab_set();fr=ttk.Frame(w,padding=14);fr.pack(fill='both',expand=True);vars=[]
        for i,(label,choices,default) in enumerate([('Endpoint A',ends,ends[0]),('Endpoint B',ends,ends[1])]+fields):
            ttk.Label(fr,text=label).grid(row=i,column=0,sticky='w',pady=5);v=tk.StringVar(value=default);vars.append(v);widget=ttk.Combobox(fr,textvariable=v,values=choices,state='readonly',width=40) if choices else ttk.Entry(fr,textvariable=v,width=42);widget.grid(row=i,column=1,padx=5,pady=5)
        def commit():
            try:callback(*[v.get() for v in vars]);w.destroy();self.changed()
            except Exception as e:self.error(e)
        ttk.Button(fr,text='Record',command=commit).grid(row=len(vars),column=1,sticky='e',pady=8)
    def connection(self):self.endpoint_dialog('Record connection',[('Evidence state',core.STATES,'inferred'),('Evidence / conditions',None,'')],lambda a,b,s,e:core.add_connection(self.p,a,b,s,e))
    def delete_connection(self):
        s=self.net_tree.selection()
        if s and messagebox.askyesno('Delete connection','Delete this connection record? The audit trail keeps a note of the deletion.',parent=self):core.delete_connection(self.p,s[0]);self.changed()
    def change_state(self):
        s=self.net_tree.selection()
        if not s:return self.error('Select a connection record first')
        e=core.find_connection(self.p,s[0]);w=tk.Toplevel(self);w.title('Change evidence state');w.transient(self);w.grab_set();fr=ttk.Frame(w,padding=14);fr.pack(fill='both',expand=True)
        ttk.Label(fr,text=f"{e['a']} ↔ {e['b']}  (currently {core.STATE_LABELS[e['state']]}, source {e['source']})").grid(row=0,column=0,columnspan=2,sticky='w')
        st=tk.StringVar(value=e['state']);ev=tk.StringVar()
        ttk.Label(fr,text='New state').grid(row=1,column=0,sticky='w',pady=5);ttk.Combobox(fr,textvariable=st,values=core.STATES,state='readonly',width=40).grid(row=1,column=1,pady=5)
        ttk.Label(fr,text='Evidence for change').grid(row=2,column=0,sticky='w',pady=5);ttk.Entry(fr,textvariable=ev,width=42).grid(row=2,column=1,pady=5)
        ttk.Label(fr,text='Verified (electrical) requires direct equivalence confirmed by measurement AND inspection/documentation.\nA continuity beep alone is not sufficient.',wraplength=460,foreground='#8a4b00').grid(row=3,column=0,columnspan=2,pady=5)
        def commit():
            try:
                if st.get()=='electrical' and e['state']!='electrical' and not messagebox.askyesno('Confirm verification','Mark this link as verified electrical connectivity?',parent=w):return
                core.set_connection_state(self.p,e['id'],st.get(),ev.get());w.destroy();self.changed()
            except Exception as ex:self.error(ex)
        ttk.Button(fr,text='Apply',command=commit).grid(row=4,column=1,sticky='e',pady=8)
    def show_report(self):
        try:r=core.connectivity_report(self.p)
        except Exception as e:return self.error(e)
        lines=[f"Verified nets: {len(r['verified_nets'])}"]+[f"{core.STATE_LABELS[k]}: {len(v)}" for k,v in r['candidates_and_unknowns'].items()]+[f"Unresolved endpoints: {len(r['unresolved_endpoints'])}"]
        messagebox.showinfo('Connectivity report','\n'.join(lines),parent=self)
    def measure(self):self.endpoint_dialog('Record measurement',[('Mode',list(core.MEASUREMENT_MODES),'resistance'),('Numeric value',None,''),('Unit',None,'ohm'),('Power state / instrument / polarity',None,'Unpowered; meter: ')],lambda *a:core.add_measurement(self.p,*a))
    def show_measure(self):
        s=self.meas.selection()
        if s:messagebox.showinfo('Measurement',json.dumps(self.p['measurements'][int(s[0])],indent=2),parent=self)
    def show_nets(self):
        try:messagebox.showinfo('Verified nets',json.dumps(core.graph(self.p),indent=2),parent=self)
        except Exception as e:self.error(e)
    def export(self):
        f=filedialog.askdirectory(title='Select export folder');
        if f:
            try:
                try:ns=core.export(self.p,f)
                except FileExistsError as fe:
                    if not messagebox.askyesno('Overwrite export',str(fe)+'\n\nOverwrite these files?',parent=self):return
                    ns=core.export(self.p,f,overwrite=True)
                messagebox.showinfo('Export complete',f'{len(ns)} verified nets exported. SVG, CSV, JSON and KiCad XML netlist saved.',parent=self)
            except Exception as e:self.error(e)
    def ocr(self):
        p=self.image_path()
        if not p:return self.error('Import photo first')
        sel=self.parts.selection()
        if not sel:return self.error('Select a component first; OCR uses a crop around its marker')
        c=self.p['parts'][sel[0]]
        if c['side']!=self.side.get():return self.error('Select correct board side')
        try:
            import subprocess,tempfile
            rad=simpledialog.askfloat('OCR','Crop radius as fraction of image width (0.01–0.4)',initialvalue=.04,minvalue=.01,maxvalue=.4,parent=self)
            if rad is None:return
            with Image.open(p) as im, tempfile.TemporaryDirectory() as td:
                x,y=c['x']*im.width,c['y']*im.height;r=rad*im.width;crop=im.crop((max(0,int(x-r)),max(0,int(y-r)),min(im.width,int(x+r)),min(im.height,int(y+r))));crop=ImageOps.autocontrast(crop.convert('L'));crop.thumbnail((1600,1600));fn=Path(td)/'crop.png';crop.save(fn);out=subprocess.run(['tesseract',str(fn),'stdout','--psm','6'],capture_output=True,text=True,timeout=30,check=True).stdout.strip()
            messagebox.showinfo('OCR candidates — verify manually',out or 'No text recognized',parent=self)
        except Exception as e:self.error('OCR requires Tesseract installed on PATH. '+str(e))
    def trace_candidates(self):
        p=self.image_path()
        if not p:return self.error('Import photo first')
        try:
            import cv2,numpy as np
            with Image.open(p) as im:im.thumbnail((2000,2000));a=np.array(im.convert('RGB'))
            gray=cv2.cvtColor(a,cv2.COLOR_RGB2GRAY);edges=cv2.Canny(cv2.GaussianBlur(gray,(5,5),0),50,130);lines=cv2.HoughLinesP(edges,1,np.pi/180,45,minLineLength=25,maxLineGap=7);overlay=a.copy()
            for line in ([] if lines is None else lines[:3000]):x1,y1,x2,y2=map(int,line[0]);cv2.line(overlay,(x1,y1),(x2,y2),(255,80,0),1)
            w=tk.Toplevel(self);w.title('Visual line candidates — NOT electrical connectivity');img=Image.fromarray(overlay);img.thumbnail((1000,720));ph=ImageTk.PhotoImage(img);lbl=ttk.Label(w,image=ph);lbl.image=ph;lbl.pack();ttk.Label(w,text='Edges include silkscreen, pads, components and reflections. Do not treat as copper nets.').pack(pady=8)
        except Exception as e:self.error('Install optional OpenCV dependency. '+str(e))
    def ask(self):
        if self.busy:return
        m=self.model.get().strip();q=self.question.get('1.0','end').strip();p=json.loads(json.dumps(self.p));imgs=[self.folder/n for n in p['images'].values()] if self.include.get() and self.folder else []
        if not m or not q:return self.error('Enter installed model name and task')
        self.busy=True;self.status.set('Waiting for local Ollama (up to 180 seconds)…')
        def run():
            try:res=ai.ask_local(m,q,p,imgs);self.after(0,lambda:self.finish_ai(res))
            except Exception as e:self.after(0,lambda msg=str(e):self.finish_ai('ERROR: '+msg,False))
        threading.Thread(target=run,daemon=True).start()
    def finish_ai(self,res,ok=True):
        self.busy=False;self.ai_text.delete('1.0','end');self.ai_text.insert('1.0',res)
        if ok:self.p['ai_reviews'].append({'source':'local Ollama','text':res});self.dirty=True
        self.status.set('AI response received — review manually' if ok else 'Local AI unavailable')
    def handover(self):
        f=filedialog.askdirectory(title='Export context for external agent');
        if not f:return
        if not messagebox.askyesno('Agent handover','Export project context, including notes and measurements, for manual review before sharing?',parent=self):return
        try:ai.handover(self.p,f,self.question.get('1.0','end').strip());messagebox.showinfo('Exported','Review AGENT_TASK.md and project-context.json before sharing. Photos are not copied automatically.',parent=self)
        except Exception as e:self.error(e)
    def import_review(self):
        f=filedialog.askopenfilename(filetypes=[('Text/JSON','*.txt *.md *.json'),('All files','*')]);
        if f:
            try:
                if Path(f).stat().st_size>2_000_000:raise ValueError('Agent response too large')
                res=Path(f).read_text(encoding='utf-8');self.p['ai_reviews'].append({'source':'external agent / unverified','text':res});self.ai_text.delete('1.0','end');self.ai_text.insert('1.0',res);self.dirty=True
            except Exception as e:self.error(e)
    def help(self):messagebox.showinfo('Workflow','1. New project, then import front/back photos.\n2. Click to add parts, select part and locate pins.\n3. Record candidate connections and measurements.\n4. Mark electrical connections only after verification.\n5. Export verified nets and SVG.\n6. Optional local Ollama or external agent handover.\nSee Setup & Downloads, README.md and docs/AI_ENGINEERING_PROTOCOL.md.',parent=self)

def main():Studio().mainloop()
if __name__=='__main__':main()
