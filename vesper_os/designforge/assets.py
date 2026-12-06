"""Curated local kitbash asset catalog with traversal-safe lookup."""
from __future__ import annotations
import json, os, re
from pathlib import Path

class AssetLibrary:
    ALLOWED={".glb",".gltf",".obj",".fbx",".blend"}
    def __init__(self,root=None):
        self.root=Path(root or os.getenv("DESIGNFORGE_ASSET_DIR","data/designforge/assets")).resolve();self.root.mkdir(parents=True,exist_ok=True)
        self.catalog=self.root/"catalog.json"
    def index(self):
        items=[]
        for path in self.root.rglob("*"):
            if path.is_file() and path.suffix.lower() in self.ALLOWED:
                rel=path.relative_to(self.root).as_posix();tags=re.findall(r"[a-z0-9]+",path.stem.lower().replace("_"," "))
                items.append({"id":rel,"name":path.stem,"tags":tags,"format":path.suffix[1:]})
        self.catalog.write_text(json.dumps(items,indent=2),encoding="utf-8");return items
    def search(self,text,limit=12):
        items=self.index();terms=set(re.findall(r"[a-z0-9]+",text.lower()))
        return sorted(items,key=lambda x:len(terms.intersection(x["tags"])),reverse=True)[:limit]
    def resolve(self,asset_id):
        path=(self.root/asset_id).resolve()
        if self.root not in path.parents or path.suffix.lower() not in self.ALLOWED:raise ValueError("invalid asset path")
        return path
