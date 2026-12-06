from __future__ import annotations
import os
from .external import ExternalAIProvider, LocalImage3DProvider
from .pixal3d import Pixal3DProvider
from .hf_pixal3d import HuggingFacePixal3DProvider
from .triposr import TripoSRProvider
from .hunyuan_remote import HunyuanRemoteProvider
from .catalog import CatalogModelProvider
from .kaggle_worker import Kaggle3DWorker

class ProviderRouter:
    def __init__(self,procedural,storage,runner):
        self.procedural=procedural
        self.catalog=CatalogModelProvider(storage,runner)
        self.kaggle=Kaggle3DWorker(storage,runner)
        self.hunyuan_remote=HunyuanRemoteProvider(storage,runner)
        self.triposr=TripoSRProvider(storage,runner)
        self.pixal3d=Pixal3DProvider(storage,runner)
        self.hf_pixal3d=HuggingFacePixal3DProvider(storage,runner)
        self.local_image=LocalImage3DProvider("local_image_3d",os.getenv("LOCAL_IMAGE3D_ROOT"),os.getenv("LOCAL_IMAGE3D_ENTRYPOINT","inference.py"),storage,runner,"image")
        self.hunyuan=ExternalAIProvider("hunyuan3d",os.getenv("HUNYUAN3D_ROOT"),os.getenv("HUNYUAN3D_ENTRYPOINT","minimal_demo.py"),storage,runner)
        self.sf3d=ExternalAIProvider("sf3d",os.getenv("SF3D_ROOT"),os.getenv("SF3D_ENTRYPOINT","run.py"),storage,runner,"image")
    def select(self,spec,source_image=None):
        requested=os.getenv("DESIGNFORGE_PROVIDER","auto").lower()
        if requested=="procedural":return self.procedural
        if requested=="auto" and spec.object_type=="mobius_strip":return self.procedural
        if not source_image and requested in ("auto","catalog","asset_catalog") and self.catalog.available:return self.catalog
        if source_image and requested in ("auto","kaggle","kaggle_hunyuan3d_2mv","hunyuan3d","image") and self.kaggle.available:return self.kaggle
        if source_image and requested in ("auto","hunyuan3d_remote","hunyuan3d","image") and self.hunyuan_remote.healthy:return self.hunyuan_remote
        if source_image and requested in ("auto","triposr","image") and self.triposr.available:return self.triposr
        if requested in ("auto","pixal3d") and self.pixal3d.available and source_image:return self.pixal3d
        if source_image and requested in ("auto","pixal3d","huggingface_pixal3d","image") and self.hf_pixal3d.available:return self.hf_pixal3d
        if source_image and requested in ("auto","pixal3d","image") and self.local_image.available:return self.local_image
        if requested in ("auto","hunyuan3d") and self.hunyuan.available:return self.hunyuan
        if source_image and requested in ("auto","sf3d") and self.sf3d.available:return self.sf3d
        if requested not in ("auto","procedural"):
            raise RuntimeError(f"Requested DesignForge provider '{requested}' is unavailable")
        allow_blocks=os.getenv("DESIGNFORGE_ALLOW_PROCEDURAL_FALLBACK","false").lower() in ("1","true","yes")
        if requested=="auto" and not allow_blocks:
            raise RuntimeError(
                "Neural quality mode needs a reference image. Upload a clean front/three-quarter image; "
                "VESPER will use local TripoSR and Blender cleanup. Set DESIGNFORGE_PROVIDER=procedural "
                "only when a fast blockout is intentionally wanted."
            )
        return self.procedural
    def status(self):
        quality="kaggle_hunyuan3d_2mv" if self.kaggle.available else "hunyuan_remote" if self.hunyuan_remote.healthy else "local_triposr"
        return {"selected":os.getenv("DESIGNFORGE_PROVIDER","auto"),"quality_mode":quality,"kaggle_hunyuan3d_2mv":self.kaggle.available,"asset_catalog":self.catalog.available,"sketchfab_downloads":bool(self.catalog.catalog.sketchfab_token),"hunyuan3d_remote":self.hunyuan_remote.healthy,"triposr":self.triposr.available,"pixal3d":self.pixal3d.available,"huggingface_pixal3d":self.hf_pixal3d.available,"local_image":self.local_image.available,"hunyuan3d":self.hunyuan.available,"sf3d":self.sf3d.available,"procedural":True}
