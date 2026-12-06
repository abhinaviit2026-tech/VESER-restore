"""Gemini-assisted query planning and visual selection over license-safe Sketchfab assets."""
from __future__ import annotations

import concurrent.futures
import io
import json
import os
import re
import urllib.request


class GeminiAssetSelector:
    def __init__(self):
        self.enabled=os.getenv("DESIGNFORGE_GEMINI_SELECT","true").lower() in ("1","true","yes")
        self.key=os.getenv("GEMINI_API_KEY","").strip()
        self.model=os.getenv("DESIGNFORGE_GEMINI_MODEL",os.getenv("GEMINI_MODEL","gemini-2.5-flash"))

    @property
    def available(self):return self.enabled and len(self.key)>20

    def _generate_json(self, system_instruction: str, contents: list, timeout_ms: int = 25000, fast_think: bool = False) -> dict:
        from google import genai
        from google.genai import types

        client=genai.Client(api_key=self.key,http_options=types.HttpOptions(timeout=timeout_ms))
        cfg_kwargs={
            "temperature":0.1,
            "response_mime_type":"application/json",
            "system_instruction":system_instruction,
        }
        if fast_think and "2.5" in self.model:
            cfg_kwargs["thinking_config"]=types.ThinkingConfig(thinking_budget=0)
        response=client.models.generate_content(
            model=self.model,
            contents=contents,
            config=types.GenerateContentConfig(**cfg_kwargs),
        )
        raw=getattr(response,"text","") or ""
        match=re.search(r"\{.*\}",raw,re.S)
        return json.loads(match.group(0) if match else raw)

    def plan_search(self, prompt: str, extra_queries: list[str] | None = None) -> dict:
        """Use Gemini's model knowledge to identify the canonical subject and search terms."""
        seed_queries=[str(q).strip() for q in (extra_queries or []) if isinstance(q,str) and str(q).strip()]
        fallback={"canonical_model":prompt,"visual_signature":"","avoid":"","search_queries":list(dict.fromkeys(seed_queries))}
        if not self.available or not (prompt or "").strip():
            return fallback
        system_instruction=(
            "You are VESPER's 3D asset director, aligned with Gemini Live's knowledge of iconic "
            "real-world and pop-culture models. Identify the exact canonical model that signifies "
            "what the user requested, what it looks like visually, what wrong/weird variants to avoid, "
            "and 3-4 concise Sketchfab search queries (2-4 words each)."
        )
        user_prompt=(
            f"User request: {prompt!r}\n"
            f"Seed search queries: {seed_queries!r}\n"
            "Rules:\n"
            "1. Use your knowledge of the requested subject to identify the exact canonical, iconic version. "
            "For example, if the user asks broadly for 'Iron Man suit', canonical_model should be the iconic "
            "red-and-gold sleek MCU armor (Mark 85 / Mark 50 / Mark 7), NOT the cave scrap Mark 1, NOT obscure "
            "comic/game skins (Mysterium, Extrembiote, Darkhold), NOT Lego/chibi toys, and NOT a detached helmet/reactor.\n"
            "2. If the user specifies a movie, edition, or variant (e.g. 'Infinity War Iron Man suit' -> Mark 50 / Mark L; "
            "'Endgame' / 'latest Iron Man suit' -> Mark 85; 'Mark 1' or 'Hulkbuster' or 'helmet'), target that exact edition.\n"
            "3. Keep search_queries short and high-precision for Sketchfab search, and include 1 broader iconic fallback query (e.g. 'Iron Man Mark 85' or 'Iron Man armor').\n"
            'Return strict JSON only: {"canonical_model": string, "visual_signature": string, '
            '"avoid": string, "search_queries": [string, ...]}'
        )
        try:
            plan=self._generate_json(system_instruction,[user_prompt],timeout_ms=18000,fast_think=True)
            planned_queries=[str(q).strip() for q in (plan.get("search_queries") or []) if isinstance(q,str) and str(q).strip()]
            merged=list(dict.fromkeys(seed_queries+planned_queries))[:6]
            return {
                "canonical_model":str(plan.get("canonical_model") or prompt)[:300],
                "visual_signature":str(plan.get("visual_signature") or "")[:400],
                "avoid":str(plan.get("avoid") or "")[:400],
                "search_queries":merged,
            }
        except Exception:
            return fallback

    @staticmethod
    def _dedupe_shortlist(candidates, limit=8):
        ranked=sorted(
            candidates,
            key=lambda item:(item.get("quality_score",item.get("score",0)),item.get("score",0)),
            reverse=True,
        )
        shortlist=[];seen_keys=set()
        for item in ranked:
            norm_name=re.sub(r"[^a-z0-9]+"," ",str(item.get("name") or "").lower()).strip()
            author=str(item.get("author") or "").strip().lower()
            dedupe_key=(item.get("source"),norm_name,author)
            if norm_name and dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            shortlist.append(item)
            if len(shortlist)>=limit:
                break
        return shortlist

    @staticmethod
    def _fetch_thumbnail(url: str):
        from PIL import Image

        request=urllib.request.Request(url,headers={"User-Agent":"VESPER-DesignForge/1.0"})
        with urllib.request.urlopen(request,timeout=5) as response:
            image=Image.open(io.BytesIO(response.read(6*1024*1024))).convert("RGB")
        image.thumbnail((512,512))
        return image

    def choose(self,prompt,candidates,plan=None,allow_re_search=False):
        shortlist=self._dedupe_shortlist(candidates,limit=8)
        if not shortlist:raise ValueError("Gemini selector received an empty shortlist")
        if not self.available or (len(shortlist)<2 and not allow_re_search):
            return shortlist[0],{"method":"local_rank","reason":"Gemini unavailable or only one candidate"}
        try:
            # Only fetch detail metadata for candidates that were not already enriched.
            unenriched=[
                item for item in shortlist
                if item.get("source")=="sketchfab" and item.get("id") and not item.get("_enriched") and not item.get("texture_count")
            ]
            if unenriched:
                def _fill_detail(item):
                    try:
                        request=urllib.request.Request(f"https://api.sketchfab.com/v3/models/{item['id']}",headers={"User-Agent":"VESPER-DesignForge/1.0"})
                        with urllib.request.urlopen(request,timeout=5) as response:detail=json.loads(response.read())
                        item["texture_count"]=detail.get("textureCount",item.get("texture_count",0))
                        item["animation_count"]=detail.get("animationCount",item.get("animation_count",0))
                        item["face_count"]=detail.get("faceCount",item.get("face_count",0))
                        item["description"]=detail.get("description",item.get("description","")) or ""
                    except Exception:pass
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(4,len(unenriched)),thread_name_prefix="sf-meta") as pool:
                    list(pool.map(_fill_detail,unenriched))

            thumbs={}
            thumb_jobs={index:item.get("thumbnail","") for index,item in enumerate(shortlist) if item.get("thumbnail")}
            if thumb_jobs:
                with concurrent.futures.ThreadPoolExecutor(max_workers=min(6,len(thumb_jobs)),thread_name_prefix="sf-thumb") as pool:
                    future_map={pool.submit(self._fetch_thumbnail,url):idx for idx,url in thumb_jobs.items()}
                    for future in concurrent.futures.as_completed(future_map,timeout=8):
                        idx=future_map[future]
                        try:thumbs[idx]=future.result()
                        except Exception:pass

            metadata=[];content=[]
            for index,item in enumerate(shortlist):
                desc=re.sub(r"\s+"," ",str(item.get("description") or "")).strip()[:240]
                metadata.append({
                    "index":index,
                    "name":item.get("name"),
                    "description":desc,
                    "tags":list(item.get("tags") or [])[:12],
                    "source":item.get("source"),
                    "license":item.get("license"),
                    "faces":item.get("face_count",0),
                    "textures":item.get("texture_count",0),
                    "likes":item.get("like_count",0),
                    "author":item.get("author"),
                    "relevance_score":item.get("score",0),
                    "quality_score":item.get("quality_score",item.get("score",0)),
                })
                if index in thumbs:
                    content.extend([f"Candidate {index} ({item.get('name')}):",thumbs[index]])

            plan_block=""
            if plan:
                plan_block=(
                    f"\nCanonical target model (from model knowledge): {plan.get('canonical_model','')}\n"
                    f"Expected visual signature: {plan.get('visual_signature','')}\n"
                    f"Avoid wrong variants: {plan.get('avoid','')}\n"
                )
            system_instruction=(
                "You are VESPER's 3D asset art director, operating with Gemini Live's full knowledge of "
                "what iconic real-world and fictional models look like. Always choose the single model "
                "that truly SIGNIFIES the exact requested model according to your knowledge of it."
            )
            instruction=(
                f"Select the single best Sketchfab candidate for user request: {prompt!r}.{plan_block}\n"
                "CRITICAL SELECTION RULES:\n"
                "1. Use your own knowledge of the requested model (canonical design, iconic colors, silhouette, "
                "edition/Mark, proportions) and inspect BOTH the candidate thumbnails AND title/description/tags.\n"
                "2. Prefer the faithful, iconic, complete canonical model over weird/obscure alternate skins, "
                "crossovers, game variants, cave prototypes (e.g. Mark 1 when standard Iron Man is asked), "
                "horror/zombie versions, Lego/minifig/chibi/Funko/Fortnite toys, AI-generated blobs, grey "
                "untextured sculpts, or detached parts/props (e.g. Arc Reactor or helmet alone when a full suit is asked).\n"
                "3. Only pick a variant (e.g. Mark 1, Hulkbuster, Stealth, Symbiote, Lego, helmet-only) if the "
                "user explicitly asked for that variant.\n"
                "4. If none of the candidates reasonably match the exact requested model and a refinement search "
                "could find a much better match, set match_quality to 'mismatch' and provide 2-3 crisp "
                "suggested_queries (2-4 words each). Otherwise set match_quality to 'exact' or 'acceptable'.\n"
                f"Candidates: {json.dumps(metadata, ensure_ascii=False)}\n"
                'Return strict JSON only: {"index": integer, "match_quality": "exact"|"acceptable"|"mismatch", '
                '"suggested_queries": [string, ...], "reason": "short explanation"}.'
            )
            decision=self._generate_json(system_instruction,[instruction,*content],timeout_ms=28000)
            match_quality=str(decision.get("match_quality") or "acceptable").lower()
            suggested=[str(q).strip() for q in (decision.get("suggested_queries") or []) if isinstance(q,str) and str(q).strip()][:4]
            raw_index=decision.get("index")
            index=0 if raw_index is None else int(raw_index)
            if not 0<=index<len(shortlist):
                if match_quality=="mismatch" and allow_re_search and suggested:
                    index=0
                else:
                    raise ValueError("Gemini selected an invalid candidate")
            return shortlist[index],{
                "method":"gemini_visual",
                "model":self.model,
                "selected_index":index,
                "match_quality":match_quality,
                "suggested_queries":suggested,
                "reason":str(decision.get("reason",""))[:500],
                "shortlist":metadata,
            }
        except Exception as exc:
            return shortlist[0],{"method":"local_rank_fallback","reason":f"Gemini selector unavailable: {type(exc).__name__}"}
