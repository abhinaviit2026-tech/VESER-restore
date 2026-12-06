"""Persistent file discovery, intelligence, graph and transactional workspace engine."""
from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
import wave
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

PROJECT_MARKERS = {".git", "package.json", "pyproject.toml", "requirements.txt", "build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts", "pom.xml", "Cargo.toml"}
TEXT_EXTS = {".txt", ".md", ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".kts", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".html", ".css", ".xml", ".sql", ".sh", ".ps1"}
IGNORED = {".git", "node_modules", "venv", ".venv", "__pycache__", ".gradle", "dist", "build", ".cache", "runtime", "tools", "models"}


class WorkspaceBrain:
    def __init__(self, workspace: Path, data_dir: Path | None = None):
        self.workspace = workspace.resolve(); self.data = data_dir or self.workspace / "data" / "workspace_brain"
        self.data.mkdir(parents=True, exist_ok=True); self.trash = self.data / ".vesper_trash"; self.trash.mkdir(exist_ok=True)
        self.db_path = self.data / "files.db"; self.lock = threading.RLock(); self.stop_event = threading.Event(); self.watcher = None
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=20); conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL"); conn.execute("PRAGMA foreign_keys=ON"); return conn

    def _init_db(self):
        with self._connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,name TEXT,ext TEXT,size INTEGER,mtime REAL,ctime REAL,mime TEXT,sha256 TEXT,root TEXT,is_project INTEGER DEFAULT 0,project_root TEXT,summary TEXT DEFAULT '',metadata TEXT DEFAULT '{}',indexed_at REAL);
            CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5(path,name,summary,content,tokenize='porter unicode61');
            CREATE TABLE IF NOT EXISTS relationships(source TEXT,target TEXT,kind TEXT,weight REAL DEFAULT 1,PRIMARY KEY(source,target,kind));
            CREATE TABLE IF NOT EXISTS transactions(id TEXT PRIMARY KEY,status TEXT,kind TEXT,payload TEXT,undo_payload TEXT,created_at REAL,completed_at REAL,error TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS access_log(path TEXT,action TEXT,at REAL);
            CREATE INDEX IF NOT EXISTS idx_files_name ON files(name); CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime DESC); CREATE INDEX IF NOT EXISTS idx_files_hash ON files(sha256);
            """)

    def scan(self, roots=None, max_files=50000) -> dict:
        with self.lock:
            roots = [Path(x).expanduser().resolve() for x in (roots or [self.workspace])]
            count = skipped = 0; started = time.time(); seen = set()
            with self._connect() as db:
                for root in roots:
                    if not root.exists(): continue
                    for dirpath, dirnames, filenames in os.walk(root):
                        current = Path(dirpath).resolve()
                        if current in {self.data.resolve(), self.trash.resolve()}:
                            dirnames[:] = []
                            continue
                        dirnames[:] = [
                            d for d in dirnames
                            if d not in IGNORED
                            and not d.startswith(".cache")
                            and (current / d).resolve() not in {self.data.resolve(), self.trash.resolve()}
                        ]
                        project_root = self._find_project_root(Path(dirpath), root)
                        for filename in filenames:
                            if count >= max_files: break
                            path = Path(dirpath) / filename
                            try:
                                stat = path.stat(); seen.add(str(path)); self._index_one(db, path, root, stat, project_root); count += 1
                            except (OSError, PermissionError): skipped += 1
                        if count >= max_files: break
                db.commit()
            return {"indexed": count, "skipped": skipped, "roots": [str(x) for x in roots], "seconds": round(time.time()-started, 2), "database": str(self.db_path)}

    def _index_one(self, db, path, root, stat, project_root=None):
        old = db.execute("SELECT mtime,size FROM files WHERE path=?", (str(path),)).fetchone()
        if old and old["mtime"] == stat.st_mtime and old["size"] == stat.st_size: return
        content, summary, metadata = self.extract(path); digest = self._hash(path) if stat.st_size <= 8*1024*1024 else ""
        project = project_root or self._find_project_root(path.parent, root)
        db.execute("""INSERT OR REPLACE INTO files(
            path,name,ext,size,mtime,ctime,mime,sha256,root,is_project,
            project_root,summary,metadata,indexed_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (str(path),path.name,path.suffix.lower(),stat.st_size,stat.st_mtime,stat.st_ctime,mimetypes.guess_type(path.name)[0] or "",digest,str(root),int(bool(project)),str(project or ""),summary,json.dumps(metadata,ensure_ascii=False),time.time()))
        db.execute("DELETE FROM file_fts WHERE path=?", (str(path),)); db.execute("INSERT INTO file_fts(path,name,summary,content) VALUES(?,?,?,?)", (str(path),path.name,summary,content[:200000]))
        self._index_relationships(db, path, content, project)

    def extract(self, path: Path) -> tuple[str,str,dict]:
        ext = path.suffix.lower(); file_size = path.stat().st_size; meta = {"extension": ext, "size": file_size}
        try:
            if file_size > 8*1024*1024:
                meta["content_deferred"] = True
                return "", f"Large {ext.lstrip('.') or 'binary'} file {path.name} ({file_size/1048576:.1f} MB); content extraction deferred", meta
            if ext in TEXT_EXTS:
                text = path.read_text(encoding="utf-8", errors="replace")[:300000]
                meta.update(self._code_metadata(path, text)); return text, self._summarize(text), meta
            if ext == ".pdf":
                from pypdf import PdfReader
                reader = PdfReader(str(path)); text = "\n".join((p.extract_text() or "") for p in reader.pages[:100])
                meta["pages"] = len(reader.pages); return text, self._summarize(text), meta
            if ext == ".docx":
                from docx import Document
                doc = Document(str(path)); text = "\n".join(p.text for p in doc.paragraphs)
                meta["paragraphs"] = len(doc.paragraphs); return text, self._summarize(text), meta
            if ext in {".xlsx", ".xlsm"}:
                text = self._xlsx_text(path); meta["format"] = "xlsx"; return text, self._summarize(text), meta
            if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}:
                from PIL import Image
                with Image.open(path) as image: meta.update(width=image.width,height=image.height,mode=image.mode,format=image.format)
                return "", f"Image {path.name}: {meta['width']}x{meta['height']} {meta['format']}", meta
            if ext == ".wav":
                with wave.open(str(path), "rb") as audio: meta.update(channels=audio.getnchannels(),rate=audio.getframerate(),seconds=round(audio.getnframes()/audio.getframerate(),2))
                return "", f"Audio {path.name}: {meta['seconds']} seconds", meta
            meta["binary"] = True
        except Exception as exc: meta["extract_error"] = str(exc)[:300]
        return "", self._fallback_summary(path, meta), meta

    def _xlsx_text(self, path):
        rows=[]
        with zipfile.ZipFile(path) as archive:
            shared=[]
            if "xl/sharedStrings.xml" in archive.namelist():
                root=ET.fromstring(archive.read("xl/sharedStrings.xml"))
                shared=["".join(node.text or "" for node in item.iter() if node.tag.endswith("}t") or node.tag=="t") for item in root.iter() if item.tag.endswith("}si") or item.tag=="si"]
            for name in sorted(x for x in archive.namelist() if x.startswith("xl/worksheets/sheet"))[:20]:
                sheet=ET.fromstring(archive.read(name))
                for cell in (node for node in sheet.iter() if node.tag.endswith("}c") or node.tag=="c"):
                    value=next((node.text or "" for node in cell if node.tag.endswith("}v") or node.tag=="v"),"")
                    if cell.attrib.get("t")=="s" and value.isdigit() and int(value)<len(shared): rows.append(shared[int(value)])
                    elif value: rows.append(value)
        return "\n".join(rows[:10000])

    def _code_metadata(self, path, text):
        imports=[]
        for pattern in (r"^\s*(?:from|import)\s+([\w.]+)", r"(?:import|require)\s*\(?[\"']([^\"']+)", r"^\s*import\s+([\w.]+)"):
            imports += re.findall(pattern,text,re.M)
        symbols = re.findall(r"^\s*(?:class|def|function|interface)\s+([A-Za-z_$][\w$]*)",text,re.M)
        return {"language": path.suffix.lstrip("."), "imports": list(dict.fromkeys(imports))[:100], "symbols": symbols[:100], "lines": text.count("\n")+1}

    def _index_relationships(self, db, path, content, project):
        db.execute("DELETE FROM relationships WHERE source=?", (str(path),))
        meta=self._code_metadata(path,content)
        for imported in meta.get("imports",[]): db.execute("INSERT OR REPLACE INTO relationships VALUES(?,?,?,?)",(str(path),imported,"imports",1.0))
        if project: db.execute("INSERT OR REPLACE INTO relationships VALUES(?,?,?,?)",(str(path),str(project),"belongs_to",1.0))

    def search(self, query, limit=50, project=None):
        q=query.strip(); params=[]; where=[]
        if project: where.append("project_root=?"); params.append(str(Path(project).resolve()))
        clause=(" WHERE "+" AND ".join(where)) if where else ""
        with self._connect() as db:
            rows=db.execute(f"SELECT * FROM files{clause} AND (name LIKE ? OR path LIKE ?) ORDER BY mtime DESC LIMIT ?" if where else "SELECT * FROM files WHERE name LIKE ? OR path LIKE ? ORDER BY mtime DESC LIMIT ?", (*params,f"%{q}%",f"%{q}%",limit)).fetchall()
            if not rows:
                terms=" OR ".join(re.findall(r"[\w-]+",q)[:12])
                try: rows=db.execute("SELECT files.* FROM file_fts JOIN files USING(path) WHERE file_fts MATCH ? ORDER BY bm25(file_fts) LIMIT ?",(terms,limit)).fetchall()
                except sqlite3.OperationalError: rows=[]
        return [dict(x) for x in rows]

    def recent(self, limit=30):
        with self._connect() as db: return [dict(x) for x in db.execute("SELECT * FROM files ORDER BY mtime DESC LIMIT ?",(limit,))]

    def duplicates(self, limit=100):
        with self._connect() as db:
            rows=db.execute("SELECT sha256,size,COUNT(*) count,GROUP_CONCAT(path,'|') paths FROM files WHERE sha256<>'' GROUP BY sha256,size HAVING COUNT(*)>1 ORDER BY size*COUNT(*) DESC LIMIT ?",(limit,)).fetchall()
        return [{**dict(x),"paths":x["paths"].split("|")} for x in rows]

    def projects(self):
        with self._connect() as db: rows=db.execute("SELECT project_root,COUNT(*) files,SUM(size) size,MAX(mtime) modified FROM files WHERE project_root<>'' GROUP BY project_root ORDER BY modified DESC").fetchall()
        return [dict(x) for x in rows]

    def graph(self, path=None, limit=300):
        with self._connect() as db:
            if path: rows=db.execute("SELECT * FROM relationships WHERE source=? OR target=? LIMIT ?",(str(Path(path).resolve()),str(Path(path).resolve()),limit)).fetchall()
            else: rows=db.execute("SELECT * FROM relationships LIMIT ?",(limit,)).fetchall()
        return [dict(x) for x in rows]

    def similar(self, path, limit=20):
        """Return explainable similarity candidates without requiring a vector service."""
        target=Path(path).resolve()
        with self._connect() as db:
            row=db.execute("SELECT * FROM files WHERE path=?",(str(target),)).fetchone()
            if not row: return []
            candidates=db.execute("SELECT * FROM files WHERE path<>? AND (ext=? OR sha256=?) LIMIT 500",(str(target),row["ext"],row["sha256"] or "__none__")).fetchall()
        words=set(re.findall(r"[a-z0-9]+",target.stem.lower()))
        ranked=[]
        for item in candidates:
            other=set(re.findall(r"[a-z0-9]+",Path(item["name"]).stem.lower()))
            name_score=len(words & other)/max(1,len(words | other))
            hash_match=bool(row["sha256"] and row["sha256"]==item["sha256"])
            size_score=1-min(1,abs(row["size"]-item["size"])/max(1,row["size"]))
            score=1.0 if hash_match else round(.65*name_score+.35*size_score,3)
            if score >= .25: ranked.append({**dict(item),"similarity":score,"reason":"identical content" if hash_match else "name, type and size"})
        return sorted(ranked,key=lambda x:x["similarity"],reverse=True)[:limit]

    def git_context(self, project):
        root=Path(project).resolve()
        def run(*args):
            result=subprocess.run(["git",*args],cwd=root,text=True,capture_output=True,timeout=15)
            return result.stdout.strip() if result.returncode==0 else ""
        return {"project":str(root),"branch":run("branch","--show-current"),"status":run("status","--short").splitlines()[:200],"history":run("log","-10","--pretty=format:%h|%ad|%s","--date=iso-strict").splitlines()}

    def resolve_apk_source(self, apk_path):
        apk=Path(apk_path).resolve(); stem=re.sub(r"[-_.]?(debug|release|signed|unsigned)$","",apk.stem.lower())
        matches=[]
        for project in self.projects():
            root=Path(project["project_root"])
            if not any((root/name).exists() for name in ("build.gradle","build.gradle.kts","settings.gradle","settings.gradle.kts")): continue
            score=0
            if root.name.lower() in stem or stem in root.name.lower(): score+=3
            try:
                if apk in root.parents: score+=5
                text="\n".join(p.read_text("utf-8",errors="ignore")[:100000] for p in list(root.glob("*.gradle*"))+list(root.glob("app/*.gradle*")))
                if any(token in text.lower() for token in re.findall(r"[a-z0-9]+",stem) if len(token)>3): score+=2
            except OSError: pass
            if score: matches.append({**project,"score":score})
        return sorted(matches,key=lambda x:x["score"],reverse=True)

    def android_mission_plan(self, project):
        root=Path(project).resolve(); wrapper=root/("gradlew.bat" if os.name=="nt" else "gradlew")
        if not wrapper.exists(): raise ValueError("Gradle wrapper was not found in this project")
        return {"project":str(root),"platform":"android","steps":["Inspect project and Git state","Resolve Gradle dependencies","Compile and run tests","Build debug APK","Locate APK and report"],"command":[str(wrapper),"--stacktrace","assembleDebug"],"risk":"risky","requires_confirmation":True}

    def preview(self, kind, payload):
        tid=uuid.uuid4().hex[:12]; normalized=self._validate_operation(kind,payload)
        with self._connect() as db: db.execute("INSERT INTO transactions VALUES(?,?,?,?,?,?,?,?)",(tid,"pending",kind,json.dumps(normalized),"{}",time.time(),None,""))
        return {"id":tid,"status":"pending","kind":kind,"payload":normalized,"preview":self._preview_text(kind,normalized)}

    def commit(self, tid, confirmation=""):
        with self._connect() as db:
            row=db.execute("SELECT * FROM transactions WHERE id=?",(tid,)).fetchone()
            if not row or row["status"]!="pending": raise ValueError("Pending transaction not found")
            if row["kind"] in {"delete","android_mission"} and confirmation != f"CONFIRM {tid}":
                raise PermissionError(f"Risky action requires exact confirmation: CONFIRM {tid}")
            kind,payload=row["kind"],json.loads(row["payload"]); undo=self._apply(kind,payload,tid)
            db.execute("UPDATE transactions SET status='completed',undo_payload=?,completed_at=? WHERE id=?",(json.dumps(undo),time.time(),tid))
        return {"id":tid,"status":"completed","kind":kind,"undo":undo}

    def undo(self, tid):
        with self._connect() as db:
            row=db.execute("SELECT * FROM transactions WHERE id=?",(tid,)).fetchone()
            if not row or row["status"]!="completed": raise ValueError("Completed transaction not found")
            undo=json.loads(row["undo_payload"]); self._apply_undo(undo); db.execute("UPDATE transactions SET status='undone',completed_at=? WHERE id=?",(time.time(),tid))
        return {"id":tid,"status":"undone"}

    def health(self, project):
        from vesper_os.project.scanners import ProjectScanner
        root=Path(project).resolve(); scan=ProjectScanner(max_files=3000).scan(root).to_dict()
        broken=[]
        with self._connect() as db:
            known={x[0] for x in db.execute("SELECT path FROM files WHERE project_root=?",(str(root),))}
        for edge in self.graph(limit=2000):
            if edge["kind"]=="imports" and edge["source"] in known and edge["target"].startswith(("./","../")): broken.append(edge)
        recommendations=list(scan.get("problems",[])); duplicates=self.duplicates(30)
        waste=sum(x["size"]*(x["count"]-1) for x in duplicates)
        if waste: recommendations.append(f"Duplicate files could reclaim about {waste/1048576:.1f} MB.")
        return {"project":str(root),"scan":scan,"broken_links":broken[:100],"duplicate_groups":duplicates,"recommendations":recommendations}

    def recommendations(self):
        projects=self.projects(); duplicates=self.duplicates(50); large=[]
        with self._connect() as db: large=[dict(x) for x in db.execute("SELECT path,size,mtime FROM files ORDER BY size DESC LIMIT 30")]
        return {"projects":projects[:20],"duplicate_waste_bytes":sum(x["size"]*(x["count"]-1) for x in duplicates),"duplicate_groups":duplicates,"large_files":large,"next_files":self._predict_next()}

    def _predict_next(self):
        with self._connect() as db: rows=db.execute("SELECT path,COUNT(*) uses,MAX(at) last FROM access_log GROUP BY path ORDER BY uses DESC,last DESC LIMIT 10").fetchall()
        return [dict(x) for x in rows]

    def record_access(self,path,action="open"):
        with self._connect() as db: db.execute("INSERT INTO access_log VALUES(?,?,?)",(str(Path(path).resolve()),action,time.time()))

    def _validate_operation(self,kind,payload):
        if kind not in {"copy","move","rename","delete","batch_rename","organize","android_mission"}: raise ValueError("Unsupported operation")
        result=dict(payload)
        for key in ("src","path","dst","directory"):
            if key in result and result[key]: result[key]=str(Path(result[key]).expanduser().resolve())
        return result

    def _apply(self,kind,p,tid):
        if kind=="android_mission":
            plan=self.android_mission_plan(p["project"]); root=Path(plan["project"]); attempts=[]
            commands=[plan["command"], [str(root/("gradlew.bat" if os.name=="nt" else "gradlew")),"--stacktrace","clean","assembleDebug"]]
            for command in commands:
                started=time.time()
                try:
                    result=subprocess.run(command,cwd=root,text=True,capture_output=True,timeout=900)
                    output=(result.stdout+"\n"+result.stderr)[-30000:]
                    attempts.append({"command":command,"exit_code":result.returncode,"seconds":round(time.time()-started,2),"output":output})
                    if result.returncode==0: break
                except subprocess.TimeoutExpired as exc:
                    attempts.append({"command":command,"exit_code":-1,"seconds":900,"output":f"Timed out: {exc}"})
            apks=[str(x) for x in root.rglob("*.apk") if "build" in x.parts]
            success=bool(attempts and attempts[-1]["exit_code"]==0 and apks)
            return {"kind":"mission_report","success":success,"attempts":attempts,"apks":apks[-20:],"note":"Build outputs are generated artifacts and are not rolled back."}
        if kind in {"copy","move","rename"}:
            src=Path(p["src"]); dst=Path(p["dst"]); dst.parent.mkdir(parents=True,exist_ok=True)
            if dst.exists(): raise FileExistsError(dst)
            if kind=="copy": shutil.copy2(src,dst); return {"kind":"delete_created","path":str(dst)}
            shutil.move(src,dst); return {"kind":"move_back","src":str(dst),"dst":str(src)}
        if kind=="delete":
            src=Path(p["path"]); target=self.trash/f"{tid}_{src.name}"; shutil.move(src,target); return {"kind":"move_back","src":str(target),"dst":str(src)}
        if kind=="batch_rename":
            changes=[]
            for item in p.get("items",[]):
                src=Path(item["src"]).resolve(); dst=Path(item["dst"]).resolve(); shutil.move(src,dst); changes.append({"src":str(dst),"dst":str(src)})
            return {"kind":"batch_move_back","items":changes}
        if kind=="organize":
            directory=Path(p["directory"]); changes=[]; categories={"Images":{".png",".jpg",".jpeg",".webp",".gif"},"Documents":{".pdf",".docx",".txt",".xlsx",".pptx"},"Archives":{".zip",".rar",".7z"},"Code":TEXT_EXTS}
            for src in directory.iterdir():
                if not src.is_file(): continue
                category=next((name for name,exts in categories.items() if src.suffix.lower() in exts),"Other")
                dst=directory/category/src.name
                if dst.exists(): continue
                dst.parent.mkdir(exist_ok=True); shutil.move(src,dst); changes.append({"src":str(dst),"dst":str(src)})
            return {"kind":"batch_move_back","items":changes}
        raise ValueError(kind)

    def _apply_undo(self,u):
        if u["kind"]=="delete_created":
            path=Path(u["path"]); path.unlink() if path.is_file() else shutil.rmtree(path)
        elif u["kind"]=="move_back": Path(u["dst"]).parent.mkdir(parents=True,exist_ok=True); shutil.move(u["src"],u["dst"])
        elif u["kind"]=="batch_move_back":
            for item in reversed(u["items"]):
                if Path(item["src"]).exists(): Path(item["dst"]).parent.mkdir(parents=True,exist_ok=True); shutil.move(item["src"],item["dst"])
        elif u["kind"]=="mission_report":
            return

    def _preview_text(self,k,p):
        return {"delete":f"Move {p.get('path')} to Vesper trash","organize":f"Organize files inside {p.get('directory')}","batch_rename":f"Rename {len(p.get('items',[]))} files","android_mission":f"Resolve dependencies, test and build Android APK for {p.get('project')} (may run clean retry)"}.get(k,f"{k.title()} {p.get('src')} -> {p.get('dst')}")

    def _find_project_root(self,start,boundary):
        current=start
        while True:
            try:
                if any((current/m).exists() for m in PROJECT_MARKERS): return current
            except OSError: pass
            if current==boundary or current.parent==current: return None
            current=current.parent

    def _hash(self,path):
        h=hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
        return h.hexdigest()

    def _summarize(self,text):
        clean=re.sub(r"\s+"," ",text).strip(); sentences=re.split(r"(?<=[.!?])\s+",clean)
        return " ".join(sentences[:4])[:1200]

    def _fallback_summary(self,path,meta): return f"{path.suffix.lstrip('.').upper() or 'File'} {path.name}, {path.stat().st_size} bytes"
