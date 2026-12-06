"""Automatic best-model retrieval provider with mandatory license metadata."""
from __future__ import annotations

import json
import os
import shutil
import urllib.request

from ..online_catalog import OnlineCatalog, _terms, sketchfab_quality_gate
from ..schemas import GenerationResult, ValidationResult
from ..gemini_asset_selector import GeminiAssetSelector
from .pbr_cleanup import _cleanup_script


class CatalogModelProvider:
    name="asset_catalog"
    def __init__(self,storage,runner):self.storage=storage;self.runner=runner;self.catalog=OnlineCatalog();self.selector=GeminiAssetSelector()
    @property
    def available(self):return os.getenv("DESIGNFORGE_ASSET_SEARCH","true").lower() in ("1","true","yes")

    def _quality_sketchfab_candidates(self, prompt, candidates):
        """Keep normal text-to-3D requests on polished Sketchfab assets.

        A no-reference request cannot reliably invent the visual quality the user
        expects. With configured Sketchfab access, a downloadable textured asset
        is therefore safer than silently generating a primitive or grabbing a
        loosely matched model from another source.
        """
        source_items=[item for item in candidates if item.get("source")=="sketchfab"]
        source_items=self.catalog.enrich_sketchfab_candidates(source_items,limit=14)
        approved=[];rejected=[]
        for item in source_items:
            ok,quality_score,reason=sketchfab_quality_gate(item,prompt)
            item["quality_score"]=quality_score
            item["quality_review"]=reason
            if ok:approved.append(item)
            else:rejected.append({"name":item.get("name","unknown"),"reason":reason})
        approved.sort(key=lambda item:(item.get("quality_score",0),item.get("score",0)),reverse=True)
        return approved,rejected

    def generate(self,spec,job,emit):
        directory=self.storage.directory(job.id);emit("planning",22,"VESPER is shaping your model workspace")
        plan=self.selector.plan_search(spec.description,getattr(spec,"search_queries",None))
        candidates=self.catalog.search(
            spec.description,
            24,
            progress=lambda done,total,label: emit(
                "planning",
                min(30,22+round(8*done/max(1,total))),
                f"Checked {label} ({done}/{total} sources)",
            ),
            extra_queries=plan.get("search_queries"),
        )
        requested_part=(getattr(job,"part_name",None) or "").strip().lower()
        if requested_part:
            part_matches=[item for item in candidates if requested_part in item.get("name","").lower()]
            if part_matches:candidates=part_matches
        significant=list(_terms(spec.description))
        required_matches=1 if len(significant)<=2 else 2

        prefer_sketchfab=os.getenv("DESIGNFORGE_PREFER_SKETCHFAB","true").lower() in ("1","true","yes")
        if prefer_sketchfab:
            downloadable,rejected=self._quality_sketchfab_candidates(spec.description,candidates)
            (directory/"asset_search.json").write_text(json.dumps({"plan":plan,"candidates":candidates,"rejected":rejected,"approved":downloadable},indent=2),encoding="utf-8")
            if not downloadable:
                top=", ".join(f"{item['name']} ({item['source']})" for item in candidates[:3]) or "none"
                raise RuntimeError(
                    "No quality-approved downloadable Sketchfab model matched this request. "
                    f"I refused to substitute a simple/low-detail model. Top results: {top}"
                )
            job.provider="sketchfab_catalog";self.storage.save(job)
            emit("planning",32,"VESPER is refining the model details")
        else:
            (directory/"asset_search.json").write_text(json.dumps(candidates,indent=2),encoding="utf-8")
            downloadable=[item for item in candidates if item.get("can_download") and item.get("score",0)>=8 and item.get("matched_terms",0)>=required_matches]
        if not downloadable:
            top=", ".join(f"{item['name']} ({item['source']})" for item in candidates[:3]) or "none"
            if any(item.get("source")=="sketchfab" and not item.get("can_download") for item in candidates):raise RuntimeError(f"Matching downloadable models were found but Sketchfab downloads need SKETCHFAB_API_TOKEN. Top results: {top}")
            raise RuntimeError(f"No sufficiently matching open/downloadable complete model found. Top results: {top}")
        # Preserve prompt relevance after quality filtering; keep >=1 match fallback
        # only if strict >=2 overlap leaves nothing despite canonical search hits.
        strict_matches=[item for item in downloadable if item.get("matched_terms",0)>=required_matches]
        if strict_matches:
            downloadable=strict_matches
        else:
            downloadable=[item for item in downloadable if item.get("matched_terms",0)>=1]
        if not downloadable:
            raise RuntimeError("Quality Sketchfab candidates did not match the requested subject closely enough.")
        emit("planning",35,"VESPER is selecting the best complete model")
        selected,selection=self.selector.choose(spec.description,downloadable,plan=plan,allow_re_search=prefer_sketchfab)
        if prefer_sketchfab and selection.get("match_quality")=="mismatch" and selection.get("suggested_queries"):
            emit("planning",36,"VESPER is refining Sketchfab search for a closer model match")
            refined=self.catalog.search(spec.description,20,extra_queries=selection["suggested_queries"])
            if requested_part:
                part_matches=[item for item in refined if requested_part in item.get("name","").lower()]
                if part_matches:refined=part_matches
            refined_ok,_refined_rej=self._quality_sketchfab_candidates(spec.description,refined)
            refined_ok=[item for item in refined_ok if item.get("matched_terms",0)>=1]
            if refined_ok:
                selected,selection=self.selector.choose(spec.description,refined_ok,plan=plan,allow_re_search=False)
                selection["re_searched"]=True
        (directory/"selection_manifest.json").write_text(json.dumps({"plan":plan,"selected":selected,"decision":selection},indent=2),encoding="utf-8")
        emit("generating_geometry",38,f"VESPER is preparing {selected['name']} for your scene")
        source,manifest=self.catalog.download(selected,directory/"catalog_asset");(directory/"asset_manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
        direct=os.getenv("DESIGNFORGE_CATALOG_DIRECT","true").lower() in ("1","true","yes")
        if direct and source.suffix.lower()==".glb":
            emit("finalizing_glb",90,"VESPER is preparing your 3D preview")
            target=directory/"model.glb";shutil.copy2(source,target)
            preview=directory/"preview.png";thumbnail=selected.get("thumbnail","")
            if thumbnail:
                try:
                    request=urllib.request.Request(thumbnail,headers={"User-Agent":"VESPER-DesignForge/1.0"})
                    with urllib.request.urlopen(request,timeout=30) as response:preview.write_bytes(response.read(8*1024*1024))
                except Exception:pass
            if not preview.exists():
                # UI requests a preview together with the GLB; a tiny valid PNG
                # keeps direct imports independent from Blender rendering.
                preview.write_bytes(__import__("base64").b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScLJXQAAAABJRU5ErkJggg=="))
            validation=ValidationResult(valid=target.stat().st_size>1024,mesh_count=1,polygon_count=int(selected.get("face_count",0)),warnings=["Original catalog GLB preserved; Blender cleanup skipped"])
            return GenerationResult(files={"model.glb":"model.glb","preview.png":"preview.png"},validation=validation)
        emit("correcting",65,"Normalizing catalog model in Blender")
        script=directory/"generated_script.py";script.write_text(_cleanup_script(source,directory,spec.target_polycount or 80000),encoding="utf-8")
        ok,error=self.runner.run(job.id,script,directory/"generation.log",lambda event:emit(event["state"],event["progress"],event["message"]))
        if not ok:raise RuntimeError(error)
        files={path.name:path.name for path in directory.iterdir() if path.name in ("model.glb","model.blend","model.stl","preview.png") and path.stat().st_size}
        validation=ValidationResult.model_validate(json.loads((directory/"validation.json").read_text(encoding="utf-8")))
        return GenerationResult(files=files,validation=validation)
