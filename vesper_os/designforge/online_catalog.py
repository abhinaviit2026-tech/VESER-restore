"""License-aware search/download adapters for public 3D catalogs."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import concurrent.futures
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


ALLOWED_LICENSES = {"CC0", "CC Attribution", "CC Attribution-NonCommercial", "CC Attribution-ShareAlike", "CC Attribution-NonCommercial-ShareAlike", "MIT", "Apache-2.0", "GPL-3.0"}
MAX_DOWNLOAD = int(os.getenv("DESIGNFORGE_ASSET_MAX_MB", "250")) * 1024 * 1024


def _json(url, headers=None, timeout=12):
    request=urllib.request.Request(url,headers={"User-Agent":"VESPER-DesignForge/1.0",**(headers or {})})
    with urllib.request.urlopen(request,timeout=timeout) as response:return json.loads(response.read())


STOPWORDS={
    "a","an","the","for","of","to","in","on","from","with","into","like",
    "search","find","get","download","downloadable","model","models","asset",
    "assets","3d","complete","online","best","free","high","quality",
    "textured","detailed","good","nice","full","body","version","assisted",
    "create","make","build","design","generate","show","load","open",
    "jaisa","jaisi","wala","wali","ka","ki","ke","ko","se","me","mein",
    "par","pe","ek","banao","bana","bnana","bna","banado","banwao","karo",
    "kro","de","do","dikha","dikhao",
}
def _terms(text):
    normalized=re.sub(r"\biron[\s\-]+man\b","ironman",text.lower())
    normalized=re.sub(r"\bspider[\s\-]+man\b","spiderman",normalized)
    normalized=re.sub(r"\bbat[\s\-]+man\b","batman",normalized)
    normalized=re.sub(r"\bsuper[\s\-]+man\b","superman",normalized)
    normalized=re.sub(r"\bant[\s\-]+man\b","antman",normalized)
    return {term for term in re.findall(r"[a-z0-9]+",normalized) if term not in STOPWORDS}


_LOW_QUALITY_MARKERS = {
    "blockout", "demo", "low poly", "low-poly", "lowpoly", "placeholder",
    "test", "wip", "no texture", "untextured", "greybox", "graybox",
}
_CHARACTER_MARKERS = {
    "antman", "armor", "armour", "batman", "character", "creature", "hero",
    "human", "ironman", "man", "person", "robot", "spiderman", "suit",
    "superhero", "superman",
}
_COMPONENT_MARKERS = {
    "arm", "boot", "bust", "chest", "face", "gauntlet", "glove", "gun",
    "hammer", "hand", "head", "helmet", "jetpack", "leg", "mask", "prop",
    "props", "reactor", "shield", "shoulder", "sword", "visor", "weapon",
    "wings", "blaster",
}
_STRONG_COMPONENT_ONLY_MARKERS = {
    "arc reactor", "bust", "helmet", "mask", "prop", "props", "reactor",
}
_NICHE_OR_TOY_MARKERS = {
    "bnh", "cave", "chibi", "createdwithai", "darkhold", "extrembiote",
    "fortnite", "funko", "gmnh", "lego", "mark 1", "mark i", "meshy",
    "minecraft", "minifig", "minifigure", "mk1", "mmdnh", "mysterium",
    "roblox", "sfmnh", "stealth", "symbionte", "symbiote", "voxel",
    "xpsnh", "zombie", "zombies",
}


def _has_marker(haystack: str, marker: str) -> bool:
    return bool(re.search(rf"\b{re.escape(marker)}\b", haystack))


def _unrequested_niche_penalty(candidate: dict, prompt: str) -> float:
    """Demote toy/AI/obscure variants when the user did not ask for them."""
    low_prompt = (prompt or "").lower()
    text = " ".join((
        str(candidate.get("name") or ""),
        str(candidate.get("description") or "")[:400],
        " ".join(candidate.get("tags") or []),
    )).lower()
    hits = 0
    for marker in _NICHE_OR_TOY_MARKERS:
        if _has_marker(text, marker) and not _has_marker(low_prompt, marker):
            hits += 1
    if not hits:
        return 0.0
    return min(28.0, 16.0 + (hits - 1) * 6.0)


def sketchfab_quality_gate(candidate, prompt):
    """Return ``(accepted, score, reason)`` for a polished Sketchfab asset.

    Search relevance alone is not sufficient: a small part, a blockout, or an
    untextured low-poly upload can rank above a complete studio-ready model.
    This gate intentionally refuses those assets rather than silently falling
    back to a simpler catalog source.
    """
    if candidate.get("source") != "sketchfab":
        return False, 0.0, "not a Sketchfab asset"
    if not candidate.get("can_download"):
        return False, 0.0, "Sketchfab download permission is unavailable"

    name = str(candidate.get("name") or "")
    low_name = name.lower()
    tags_text = " ".join(candidate.get("tags") or []).lower()
    haystack = " ".join((low_name, str(candidate.get("description") or "").lower(), tags_text))
    if any(_has_marker(haystack, marker) for marker in _LOW_QUALITY_MARKERS):
        return False, 0.0, "marked as a low-detail or incomplete asset"
    if _has_marker(f"{low_name} {tags_text}", "simple") and not _has_marker((prompt or "").lower(), "simple"):
        return False, 0.0, "marked as a low-detail or incomplete asset"
    if not candidate.get("thumbnail"):
        return False, 0.0, "no visual thumbnail for quality review"

    try:
        faces = int(candidate.get("face_count") or 0)
        textures = int(candidate.get("texture_count") or 0)
    except (TypeError, ValueError):
        return False, 0.0, "invalid mesh metadata"

    prompt_terms = _terms(prompt)
    wants_character = bool(prompt_terms & _CHARACTER_MARKERS)
    requested_parts = prompt_terms & _COMPONENT_MARKERS
    # Check component markers against the asset title (not full description,
    # where complete suits often mention "includes arc reactor / gauntlet").
    if wants_character and not requested_parts:
        title_is_full_suit = any(_has_marker(low_name, word) for word in ("suit", "armor", "armour", "character", "full body", "full-body"))
        has_strong_component = any(_has_marker(low_name, marker) for marker in _STRONG_COMPONENT_ONLY_MARKERS)
        has_any_component = any(_has_marker(low_name, marker) for marker in _COMPONENT_MARKERS)
        if has_strong_component or (has_any_component and not title_is_full_suit):
            return False, 0.0, "component-only result for a complete-character request"

    minimum_faces = 25_000 if wants_character else 8_000
    if faces < minimum_faces:
        return False, 0.0, f"only {faces:,} faces; need at least {minimum_faces:,}"
    if textures < 1:
        return False, 0.0, "no verified texture set"

    # The original relevance score is retained, but material richness,
    # popularity, and canonical match now decide ties.
    score = float(candidate.get("score") or 0)
    score += min(18.0, math.log10(max(faces, 1)) * 3.0)
    score += min(12.0, textures * 2.5)
    score += min(8.0, math.log10(1 + int(candidate.get("like_count") or 0)) * 2.2)
    score -= _unrequested_niche_penalty(candidate, prompt)
    return True, round(score, 3), "quality-approved Sketchfab asset"


class OnlineCatalog:
    def __init__(self):
        self.sketchfab_token=os.getenv("SKETCHFAB_API_TOKEN","")
        configured=os.getenv("DESIGNFORGE_CATALOG_SOURCES","sketchfab,polyhaven,blenderkit,opengameart,github,local")
        self.sources={item.strip().lower() for item in configured.split(",") if item.strip()}
        self.local_dir=Path(os.getenv("DESIGNFORGE_ASSET_DIR","data/designforge/assets"))

    def search(self,query,limit=12,progress=None,extra_queries=None):
        exact=re.search(r"sketchfab[:/ ]([a-f0-9]{32})",query.lower())
        if exact and "sketchfab" in self.sources:
            candidate=self._get_sketchfab(exact.group(1),query)
            return [candidate] if candidate else []
        queries=self.expand_queries(query,extra_queries=extra_queries);results=[]
        jobs=[]
        # Query useful source/phrase pairs concurrently and bound the complete
        # search phase so canonical Sketchfab variants are never starved.
        if "sketchfab" in self.sources:
            jobs += [(f"Sketchfab · {q}",self._search_sketchfab,q) for q in queries[:6]]
        if "polyhaven" in self.sources:
            jobs.append(("Poly Haven",self._search_polyhaven,query))
        if "blenderkit" in self.sources:
            jobs += [(f"BlenderKit · {q}",self._search_blenderkit,q) for q in queries[:2]]
        if "github" in self.sources:
            jobs.append(("GitHub",self._search_github,query))
        if "local" in self.sources:
            jobs.append(("Local library",self._search_local,query))
        if "opengameart" in self.sources:
            jobs.append(("OpenGameArt",self._search_opengameart,query))
        executor=concurrent.futures.ThreadPoolExecutor(max_workers=min(8,max(1,len(jobs))),thread_name_prefix="asset-search")
        pending={executor.submit(fn,item_query,limit):label for label,fn,item_query in jobs}
        deadline=time.monotonic()+20
        completed=0
        try:
            while pending and time.monotonic()<deadline:
                done,_=concurrent.futures.wait(
                    pending,timeout=min(.75,max(0,deadline-time.monotonic())),
                    return_when=concurrent.futures.FIRST_COMPLETED,
                )
                for future in done:
                    label=pending.pop(future);completed+=1
                    try:results+=future.result()
                    except Exception:pass
                    if progress:
                        progress(completed,len(jobs),label)
        finally:
            for future in pending:future.cancel()
            executor.shutdown(wait=False,cancel_futures=True)
        original=query.lower()
        prompt_terms=_terms(query)
        for item in results:
            name=item.get("name","").lower()
            if "iron man" in original and ("iron man" in name or "iron-man" in name or "ironman" in name):item["score"]+=18
            if any(word in original for word in ("complete","full body","full-body")) and item["source"]=="sketchfab":item["score"]+=8
            for part in ("helmet","gauntlet","chestplate","boot","shoulder"):
                if part in original and part in name:item["score"]+=30
            if item.get("source")=="sketchfab":
                item["score"]-=_unrequested_niche_penalty(item,query)
                title_overlap=len(prompt_terms&_terms(name))
                item["matched_terms"]=max(item.get("matched_terms",0),title_overlap)
        deduped={}
        for item in results:
            key=(item["source"],item["id"])
            if key not in deduped or item["score"]>deduped[key]["score"]:deduped[key]=item
        ranked=sorted(deduped.values(),key=lambda item:item["score"],reverse=True)
        # Preserve source diversity: a repository with many component files
        # must not crowd complete downloadable Sketchfab/Poly Haven models out
        # of the candidate window.
        per_source=max(3,limit//3);counts={};balanced=[]
        for item in ranked:
            source=item["source"]
            source_limit=limit if source=="sketchfab" else per_source
            if counts.get(source,0)>=source_limit:continue
            counts[source]=counts.get(source,0)+1;balanced.append(item)
        return sorted(balanced,key=lambda item:item["score"],reverse=True)[:limit]

    @staticmethod
    def expand_queries(query,extra_queries=None):
        low=query.lower();cleaned=" ".join(term for term in re.findall(r"[a-z0-9]+",low) if term not in STOPWORDS)
        queries=[]
        for q in (extra_queries or []):
            if isinstance(q,str) and q.strip():queries.append(q.strip())
        if "iron man" in low or "ironman" in low:
            if any(k in low for k in ("infinity war","mark 50","mark l","mk50","mk 50")):
                queries += ["Iron Man Mark 50","Iron Man Infinity","Iron Man Mark 85","Iron Man armor"]
            elif any(k in low for k in ("endgame","latest","mark 85","mk85","mk 85")):
                queries += ["Iron Man Mark 85","Iron Man Endgame"]
            elif "mark 1" in low or "mark i" in low:
                queries += ["Iron Man Mark 1"]
            elif "hulkbuster" in low:
                queries += ["Iron Man Hulkbuster"]
            elif "helmet" in low:
                queries += ["Iron Man helmet"]
            else:
                queries += ["Iron Man Mark 85","Iron Man Mark 7","Iron Man armor"]
        if cleaned:queries.append(cleaned)
        queries.append(query)
        if "helmet" in low and "iron man" not in low:queries += ["Iron Man helmet","powered armor helmet"]
        if "hand" in low:queries += ["mechanical hand","robot hand","robot finger joints","servo motor","arc reactor","armor plates"]
        elif any(word in low for word in ("suit","armor","armour","exoskeleton")) and "iron man" not in low and "ironman" not in low:
            queries += ["mech suit","robot armor","powered exoskeleton","robot joints","armor plates","servo motor"]
        elif "robot" in low:queries += ["robot body","robot joints","servo motor"]
        return list(dict.fromkeys(q for q in queries if q and q.strip()))

    def _search_sketchfab(self,query,limit):
        url="https://api.sketchfab.com/v3/search?"+urllib.parse.urlencode({"type":"models","q":query,"downloadable":"true","count":min(24,limit*2)})
        try:data=_json(url)
        except Exception:return []
        wanted=_terms(query);out=[]
        for model in data.get("results",[]):
            license_label=(model.get("license") or {}).get("label","")
            if not model.get("isDownloadable") or license_label not in ALLOWED_LICENSES:continue
            tags={tag.get("name","").lower() for tag in model.get("tags",[])};name=model.get("name","")
            title_terms=_terms(name);tag_terms=_terms(" ".join(tags))
            title_matched=len(wanted&title_terms)
            tag_matched=len((wanted&tag_terms)-title_terms)
            matched=title_matched+tag_matched
            faces=model.get("faceCount") or 0
            likes=model.get("likeCount",0) or 0
            views=model.get("viewCount",0) or 0
            score=title_matched*16+tag_matched*4+math.log10(1+likes)*4.5+min(4.0,math.log10(1+views))
            if 0<faces<10000:score-=15
            elif faces>1_500_000:score-=min(3.0,(faces-1_500_000)/1_000_000)
            images=(model.get("thumbnails") or {}).get("images",[]);thumb=max(images,key=lambda x:x.get("width",0)).get("url") if images else ""
            out.append({"source":"sketchfab","id":model["uid"],"name":name,"description":model.get("description","") or "","tags":sorted(tags),"score":round(score,3),"matched_terms":matched,"license":license_label,"author":(model.get("user") or {}).get("displayName",""),"viewer_url":model.get("viewerUrl",""),"thumbnail":thumb,"face_count":model.get("faceCount",0),"texture_count":model.get("textureCount",0),"like_count":likes,"view_count":views,"can_download":bool(self.sketchfab_token)})
        return out

    def _get_sketchfab(self,uid,query):
        try:model=_json(f"https://api.sketchfab.com/v3/models/{uid}")
        except Exception:return None
        license_label=(model.get("license") or {}).get("label","")
        if not model.get("isDownloadable") or license_label not in ALLOWED_LICENSES:return None
        images=(model.get("thumbnails") or {}).get("images",[]);thumb=max(images,key=lambda x:x.get("width",0)).get("url") if images else ""
        tags=sorted(tag.get("name","").lower() for tag in model.get("tags",[]) if tag.get("name"))
        return {"source":"sketchfab","id":uid,"name":model.get("name",uid),"description":model.get("description","") or "","tags":tags,"score":999,"matched_terms":max(2,len(_terms(query)&_terms(model.get("name","")+" "+" ".join(tags)))),"license":license_label,"author":(model.get("user") or {}).get("displayName",""),"viewer_url":model.get("viewerUrl",""),"thumbnail":thumb,"face_count":model.get("faceCount",0),"texture_count":model.get("textureCount",0),"like_count":model.get("likeCount",0),"view_count":model.get("viewCount",0),"can_download":bool(self.sketchfab_token)}

    def enrich_sketchfab_candidates(self, candidates, limit=14):
        """Fetch authoritative detail metadata concurrently before quality gating."""
        target=candidates[:max(1, limit)]
        def _enrich_one(candidate):
            item=dict(candidate)
            if item.get("source") != "sketchfab" or not item.get("id"):
                return item
            try:
                detail=_json(f"https://api.sketchfab.com/v3/models/{item['id']}",timeout=8)
                item.update({
                    "description":detail.get("description",item.get("description", "")) or "",
                    "tags":sorted(tag.get("name","").lower() for tag in detail.get("tags",[]) if tag.get("name")),
                    "face_count":detail.get("faceCount",item.get("face_count",0)),
                    "texture_count":detail.get("textureCount",item.get("texture_count",0)),
                    "like_count":detail.get("likeCount",item.get("like_count",0)),
                    "view_count":detail.get("viewCount",item.get("view_count",0)),
                    "_enriched":True,
                })
            except Exception:
                # Unknown texture/mesh metadata must fail the quality gate; do
                # not downgrade to a potentially poor asset on a failed lookup.
                item["texture_count"] = item.get("texture_count", 0)
            return item
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(6,max(1,len(target))),thread_name_prefix="sf-enrich") as pool:
            return list(pool.map(_enrich_one,target))

    def _search_polyhaven(self,query,limit):
        try:data=_json("https://api.polyhaven.com/assets?t=models")
        except Exception:return []
        wanted=_terms(query);out=[]
        for asset_id,item in data.items():
            haystack=" ".join([item.get("name",""),*item.get("tags",[]),*item.get("categories",[])])
            matched=len(wanted&_terms(haystack))
            if not matched:continue
            out.append({"source":"polyhaven","id":asset_id,"name":item.get("name",asset_id),"score":round(matched*10+min(5,float(item.get("download_count",0) or 0)/10000),3),"matched_terms":matched,"license":"CC0","author":"Poly Haven contributors","viewer_url":f"https://polyhaven.com/a/{asset_id}","thumbnail":f"https://cdn.polyhaven.com/asset_img/thumbs/{asset_id}.png?height=256","face_count":0,"can_download":True})
        return sorted(out,key=lambda x:x["score"],reverse=True)[:limit]

    def _search_blenderkit(self,query,limit):
        url="https://www.blenderkit.com/api/v1/search/?"+urllib.parse.urlencode({"query":query,"asset_type":"model","is_free":"true"})
        try:data=_json(url)
        except Exception:return []
        wanted=_terms(query);out=[]
        for item in data.get("results",[]):
            if item.get("isFree") is not True:continue
            name=item.get("name","");matched=len(wanted&_terms(name+" "+item.get("description","")))
            if not matched:continue
            thumbs=item.get("thumbnailSmallUrl") or item.get("thumbnailMiddleUrl") or ""
            out.append({"source":"blenderkit","id":item.get("id"),"name":name,"score":matched*10,"matched_terms":matched,"license":item.get("license","Royalty Free"),"author":(item.get("author") or {}).get("fullName",""),"viewer_url":f"https://www.blenderkit.com/asset-gallery-detail/{item.get('id')}/","thumbnail":thumbs,"face_count":item.get("faceCount",0),"can_download":False})
        return out[:limit]

    def _search_opengameart(self,query,limit):
        # OpenGameArt has no stable JSON asset API. Expose its free search page,
        # but never claim a downloadable model without verified per-item licensing.
        return []

    def _search_github(self,query,limit):
        focused=query
        if "iron" in query.lower():focused="iron man 3d model"
        url="https://api.github.com/search/repositories?"+urllib.parse.urlencode({"q":focused,"sort":"stars","per_page":4})
        try:data=_json(url,{"Accept":"application/vnd.github+json"})
        except Exception:return []
        wanted=_terms(query);out=[]
        for repo in data.get("items",[]):
            license_id=(repo.get("license") or {}).get("spdx_id","")
            if license_id not in ALLOWED_LICENSES:continue
            try:tree=_json(f"https://api.github.com/repos/{repo['full_name']}/git/trees/{repo['default_branch']}?recursive=1",{"Accept":"application/vnd.github+json"},timeout=6)
            except Exception:continue
            for entry in tree.get("tree",[]):
                path=entry.get("path","");ext=Path(path).suffix.lower()
                if entry.get("type")!="blob" or ext not in {".glb",".gltf",".obj",".fbx",".ply",".stl",".blend"}:continue
                haystack=f"{repo['name']} {repo.get('description') or ''} {path}";matched=len(wanted&_terms(haystack))
                if not matched:continue
                supported=ext in {".glb",".gltf",".obj",".ply"}
                score=matched*10+(5 if supported else 0)+math.log10(1+repo.get("stargazers_count",0))
                raw=f"https://raw.githubusercontent.com/{repo['full_name']}/{repo['default_branch']}/{urllib.parse.quote(path)}"
                out.append({"source":"github","id":f"{repo['full_name']}:{path}","name":Path(path).stem,"score":round(score,3),"matched_terms":matched,"license":license_id,"author":repo['owner']['login'],"viewer_url":f"https://github.com/{repo['full_name']}/blob/{repo['default_branch']}/{urllib.parse.quote(path)}","thumbnail":"","face_count":0,"can_download":supported,"download_url":raw,"filename":Path(path).name})
        return sorted(out,key=lambda x:x["score"],reverse=True)[:limit]

    def _search_local(self,query,limit):
        if not self.local_dir.exists():return []
        wanted=_terms(query);out=[]
        for path in self.local_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".glb",".gltf",".obj",".ply"}:continue
            matched=len(wanted&_terms(str(path.relative_to(self.local_dir))))
            if matched:out.append({"source":"local","id":str(path.resolve()),"name":path.stem,"score":matched*10+6,"matched_terms":matched,"license":"Local cache","author":"Local","viewer_url":"","thumbnail":"","face_count":0,"can_download":True})
        return sorted(out,key=lambda x:x["score"],reverse=True)[:limit]

    def download(self,candidate,target):
        target=Path(target);target.mkdir(parents=True,exist_ok=True)
        if candidate["source"]=="polyhaven":
            files=_json(f"https://api.polyhaven.com/files/{urllib.parse.quote(candidate['id'])}");entry=files["gltf"]["1k"]["gltf"];main=target/(candidate["id"]+".gltf");self._download(entry["url"],main)
            for relative,include in entry.get("include",{}).items():self._download(include["url"],target/relative)
        elif candidate["source"]=="sketchfab":
            if not self.sketchfab_token:raise RuntimeError("Set SKETCHFAB_API_TOKEN locally to download Sketchfab assets")
            data=_json(f"https://api.sketchfab.com/v3/models/{candidate['id']}/download",{"Authorization":f"Token {self.sketchfab_token}"})
            if data.get("glb"):
                main=target/"model.glb";self._download(data["glb"]["url"],main)
            else:
                archive=data.get("gltf") or data.get("source")
                if not archive:raise RuntimeError("Sketchfab returned no GLB or glTF download")
                zip_path=target/"asset.zip";self._download(archive["url"],zip_path);main=self._extract_archive(zip_path,target)
        elif candidate["source"]=="github":
            main=target/candidate["filename"];self._download(candidate["download_url"],main)
        elif candidate["source"]=="local":
            source=Path(candidate["id"]);main=target/source.name;main.write_bytes(source.read_bytes())
        else:raise ValueError("unsupported catalog")
        manifest={**candidate,"downloaded_file":main.name,"sha256":hashlib.sha256(main.read_bytes()).hexdigest()};(target/"asset_manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8");return main,manifest

    def _download(self,url,path):
        request=urllib.request.Request(url,headers={"User-Agent":"VESPER-DesignForge/1.0"})
        timeout=int(os.getenv("DESIGNFORGE_ASSET_DOWNLOAD_TIMEOUT_SECONDS","60"))
        with urllib.request.urlopen(request,timeout=timeout) as response:
            length=int(response.headers.get("Content-Length",0) or 0)
            if length>MAX_DOWNLOAD:raise RuntimeError("asset exceeds download limit")
            data=response.read(MAX_DOWNLOAD+1)
        if len(data)>MAX_DOWNLOAD:raise RuntimeError("asset exceeds download limit")
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)

    def _extract_archive(self,archive,target):
        with zipfile.ZipFile(archive) as bundle:
            for info in bundle.infolist():
                resolved=(target/info.filename).resolve()
                if target.resolve() not in resolved.parents:raise RuntimeError("unsafe asset archive")
            bundle.extractall(target)
        candidates=list(target.rglob("*.glb"))+list(target.rglob("*.gltf"))+list(target.rglob("*.obj"))+list(target.rglob("*.fbx"))
        if not candidates:raise RuntimeError("downloaded archive has no supported model")
        return candidates[0]
