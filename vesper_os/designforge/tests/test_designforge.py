from pathlib import Path
import pytest
from vesper_os.designforge.schemas import ModelSpec
from vesper_os.designforge.schemas import GenerationJob, JobState
from vesper_os.designforge.storage import JobStorage
from vesper_os.designforge.planner import default_spec,modify_spec,is_generate_intent
from vesper_os.designforge.online_catalog import sketchfab_quality_gate
from vesper_os.designforge.blender_runner import discover_blender
from vesper_os.designforge.assets import AssetLibrary
from vesper_os.designforge.providers.router import ProviderRouter
from vesper_os.designforge.orchestrator import DesignForgeOrchestrator
from vesper_os.designforge.providers.hunyuan_remote import HunyuanRemoteProvider
from vesper_os.designforge.providers.kaggle_worker import Kaggle3DWorker

def test_spec_rejects_path():
    with pytest.raises(ValueError): default_spec("create model").model_copy(update={"project_name":"../bad"}).model_validate({**default_spec("create model").model_dump(),"project_name":"../bad"})
def test_storage_path_security(tmp_path):
    s=JobStorage(tmp_path); pytest.raises(ValueError,lambda:s.file("bad","../../x"))
def test_intent_distinction():
    assert is_generate_intent("create a futuristic mechanical hand")
    assert is_generate_intent("3d model banao Iron Man jaisa")
    assert is_generate_intent("robot suit bnane do")
    assert not is_generate_intent("how do I create a 3d model?")


def test_sketchfab_quality_gate_rejects_low_detail_component_for_character():
    poor = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man helmet low poly",
        "thumbnail": "https://example.test/thumb.png", "face_count": 4_000,
        "texture_count": 0, "score": 80,
    }
    ok, _score, reason = sketchfab_quality_gate(poor, "Create a complete Iron Man armor character")
    assert ok is False
    assert "low-detail" in reason


def test_sketchfab_quality_gate_accepts_complete_textured_character():
    asset = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man Mark 46 complete armor",
        "tags": ["iron man", "full body", "character"],
        "thumbnail": "https://example.test/thumb.png", "face_count": 92_000,
        "texture_count": 5, "score": 30, "like_count": 120,
    }
    ok, score, _reason = sketchfab_quality_gate(asset, "Create a complete Iron Man armor character")
    assert ok is True
    assert score > asset["score"]


def test_sketchfab_quality_gate_allows_full_suit_mentioning_gauntlet_in_description_and_rejects_arc_reactor():
    full_suit = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man Mark 85",
        "description": "Contains hammer hands, infinity gauntlet, and glowing arc reactor.",
        "tags": ["iron", "man", "mark", "85", "marvel"],
        "thumbnail": "https://example.test/thumb.png", "face_count": 2_245_392,
        "texture_count": 3, "score": 65, "like_count": 1455,
    }
    ok, _score, _reason = sketchfab_quality_gate(full_suit, "a 3D model of Iron Man suit")
    assert ok is True

    reactor_only = {
        "source": "sketchfab", "can_download": True,
        "name": "Iron-Man Mark 85 | Nano-Tech Arc Reactor | Free",
        "tags": ["iron", "man", "reactor"],
        "thumbnail": "https://example.test/thumb2.png", "face_count": 43_224,
        "texture_count": 4, "score": 60, "like_count": 163,
    }
    ok_reactor, _score_r, reason_r = sketchfab_quality_gate(reactor_only, "a 3D model of Iron Man suit")
    assert ok_reactor is False
    assert "component-only" in reason_r


def test_sketchfab_quality_gate_prefers_iconic_suit_over_unrequested_niche_variants():
    canonical = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man Mark 85",
        "tags": ["iron", "man", "mark", "85"],
        "thumbnail": "https://example.test/mk85.png", "face_count": 200_000,
        "texture_count": 5, "score": 55, "like_count": 500,
    }
    mysterium = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man Mysterium Armor MR",
        "tags": ["ironman", "marvelrivals"],
        "thumbnail": "https://example.test/mys.png", "face_count": 166_000,
        "texture_count": 17, "score": 55, "like_count": 38,
    }
    mark1 = {
        "source": "sketchfab", "can_download": True, "name": "Iron Man - Mark 1",
        "description": "first Iron Man suit created in a cave",
        "tags": ["iron", "man", "mark", "1", "suit"],
        "thumbnail": "https://example.test/mk1.png", "face_count": 69_000,
        "texture_count": 20, "score": 55, "like_count": 500,
    }
    _, s_can, _ = sketchfab_quality_gate(canonical, "Iron Man suit")
    _, s_mys, _ = sketchfab_quality_gate(mysterium, "Iron Man suit")
    _, s_mk1, _ = sketchfab_quality_gate(mark1, "Iron Man suit")
    assert s_can > s_mys
    assert s_can > s_mk1

    # Explicitly requesting Mark 1 must not penalize Mark 1.
    _, s_mk1_explicit, _ = sketchfab_quality_gate(mark1, "Iron Man Mark 1 suit")
    assert s_mk1_explicit > s_mk1


def test_online_catalog_expand_queries_canonical_and_extra():
    from vesper_os.designforge.online_catalog import OnlineCatalog, _terms

    assert not (_terms("Iron Man suit from Infinity War") & _terms("Spider-Man: Brand New Day (MFF)"))

    q_inf = OnlineCatalog.expand_queries("Iron Man suit from Infinity War")
    assert "Iron Man Mark 50" in q_inf[:3]

    q_custom = OnlineCatalog.expand_queries("Iron Man suit", extra_queries=["Iron Man Mark 85", "Iron Man Endgame"])
    assert q_custom[0] == "Iron Man Mark 85"
    assert q_custom[1] == "Iron Man Endgame"


def test_gemini_selector_dedupes_and_catalog_refines_on_mismatch(tmp_path, monkeypatch):
    from vesper_os.designforge.gemini_asset_selector import GeminiAssetSelector
    from vesper_os.designforge.providers.catalog import CatalogModelProvider
    from vesper_os.designforge.blender_runner import BlenderRunner

    selector = GeminiAssetSelector()
    deduped = selector._dedupe_shortlist([
        {"source": "sketchfab", "id": "1", "name": "Iron Man Mysterium Armor MR", "author": "a", "quality_score": 85, "score": 55},
        {"source": "sketchfab", "id": "2", "name": "Iron Man Mysterium Armor MR", "author": "a", "quality_score": 84, "score": 54},
        {"source": "sketchfab", "id": "3", "name": "Iron Man Mark 85", "author": "b", "quality_score": 83, "score": 53},
    ], limit=4)
    assert [d["id"] for d in deduped] == ["1", "3"]

    storage = JobStorage(tmp_path)
    provider = CatalogModelProvider(storage, BlenderRunner())
    monkeypatch.setenv("DESIGNFORGE_CATALOG_DIRECT", "true")
    monkeypatch.setattr(provider.selector, "plan_search", lambda prompt, extra=None: {
        "canonical_model": "Iron Man Mark 50", "visual_signature": "red gold", "avoid": "Mysterium",
        "search_queries": ["Iron Man Mark 50"],
    })

    calls = []
    bad = {"source": "sketchfab", "id": "bad1", "name": "Iron Man Mysterium Armor MR", "thumbnail": "https://t/1.png",
           "face_count": 100_000, "texture_count": 5, "score": 50, "matched_terms": 2, "can_download": True}
    good = {"source": "sketchfab", "id": "good1", "name": "Iron Man Mark 50", "thumbnail": "https://t/2.png",
            "face_count": 120_000, "texture_count": 8, "score": 60, "matched_terms": 3, "can_download": True}

    def fake_search(query, limit=12, progress=None, extra_queries=None):
        calls.append(extra_queries)
        return [good] if extra_queries and "Iron Man Mark L" in extra_queries else [bad]

    monkeypatch.setattr(provider.catalog, "search", fake_search)
    monkeypatch.setattr(provider.catalog, "enrich_sketchfab_candidates", lambda items, limit=14: items)

    choose_calls = []
    def fake_choose(prompt, candidates, plan=None, allow_re_search=False):
        choose_calls.append((len(candidates), allow_re_search))
        if allow_re_search:
            return candidates[0], {"method": "gemini_visual", "match_quality": "mismatch", "suggested_queries": ["Iron Man Mark L"]}
        picked = next(c for c in candidates if c["id"] == "good1")
        return picked, {"method": "gemini_visual", "match_quality": "exact", "reason": "exact match"}

    monkeypatch.setattr(provider.selector, "choose", fake_choose)

    def fake_download(cand, target):
        target.mkdir(parents=True, exist_ok=True)
        out = target / "model.glb"
        out.write_bytes(b"glTF" + b"\x00" * 2048)
        return out, {"id": cand["id"]}

    monkeypatch.setattr(provider.catalog, "download", fake_download)

    job = GenerationJob(id="c" * 32, original_prompt="Iron Man suit from Infinity War")
    storage.create(job)
    spec = default_spec(job.original_prompt)
    result = provider.generate(spec, job, lambda *args: None)
    assert "model.glb" in result.files
    assert len(choose_calls) == 2
    assert any(eq and "Iron Man Mark L" in eq for eq in calls)
def test_edit_inherits_and_removes_blue():
    edited=modify_spec(default_spec("create mechanical hand with blue lights"),"Remove the blue lights")
    assert not any(m.emissive for m in edited.materials)
def test_category_templates_and_quality():
    assert default_spec("build a surveillance drone").object_type=="drone"
    assert default_spec("design a robotic arm").object_type=="robotic_arm"
    assert default_spec("create a sci-fi helmet").object_type=="helmet"
    assert default_spec("make a phone stand").object_type=="stand"
    assert modify_spec(default_spec("create a hand"),"Add more detail and visible cables").quality=="high"
def test_discovery_override(monkeypatch,tmp_path):
    exe=tmp_path/"blender";exe.write_text("");monkeypatch.setenv("BLENDER_EXECUTABLE",str(exe));assert discover_blender()==str(exe.resolve())
def test_asset_library_is_traversal_safe(tmp_path):
    library=AssetLibrary(tmp_path);(tmp_path/"robot_hinge.glb").write_bytes(b"glTF")
    assert library.search("robot hinge")[0]["name"]=="robot_hinge"
    with pytest.raises(ValueError):library.resolve("../secret.glb")

def test_kaggle_hunyuan_has_priority_for_reference_jobs(monkeypatch,tmp_path):
    monkeypatch.setenv("HUNYUAN3D_REMOTE_URL","https://worker.example")
    monkeypatch.setenv("HUNYUAN3D_REMOTE_TOKEN","a-secure-test-token-value")
    monkeypatch.setattr(Kaggle3DWorker,"available",property(lambda self:False))
    monkeypatch.setattr(HunyuanRemoteProvider,"healthy",property(lambda self:True))
    orchestrator=DesignForgeOrchestrator(storage=JobStorage(tmp_path))
    selected=orchestrator.providers.select(default_spec("create a mechanical hand"),True)
    assert selected.name=="hunyuan3d_remote"

def test_batch_worker_has_priority_when_configured(monkeypatch,tmp_path):
    monkeypatch.setattr(Kaggle3DWorker,"available",property(lambda self:True))
    orchestrator=DesignForgeOrchestrator(storage=JobStorage(tmp_path))
    assert orchestrator.providers.select(default_spec("create armor"),True).name=="kaggle_hunyuan3d_2mv"

def test_batch_bundle_contains_parts_and_references(monkeypatch,tmp_path):
    image=tmp_path/"front.png";image.write_bytes(b"image")
    storage=JobStorage(tmp_path/"store")
    job=__import__("vesper_os.designforge.schemas",fromlist=["GenerationJob"]).GenerationJob(id="a"*32,original_prompt="create powered armor suit",source_image_path=str(image),source_image_paths=[str(image)])
    storage.create(job);worker=Kaggle3DWorker(storage)
    bundle,payload=worker._create_bundle(default_spec(job.original_prompt),job)
    assert (bundle/"job.json").exists() and payload["required_views"]==["front","back","left","right"]
    assert "helmet" in payload["parts"] and payload["settings"]["low_vram"] is True

def test_restart_marks_orphaned_generation_retryable(tmp_path):
    storage=JobStorage(tmp_path)
    job=GenerationJob(id="b"*32,original_prompt="create a test model",state=JobState.generating_geometry,progress=22)
    storage.create(job)
    DesignForgeOrchestrator(storage=storage)
    recovered=storage.load(job.id)
    assert recovered.state==JobState.failed
    assert "Retry" in recovered.message
