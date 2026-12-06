from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()

class JobState(str, Enum):
    queued="queued"; planning="planning"; building_script="building_script"
    preparing_references="preparing_references"; uploading_job="uploading_job"
    waiting_for_gpu="waiting_for_gpu"; assembling_parts="assembling_parts"
    finalizing_glb="finalizing_glb"
    generating_geometry="generating_geometry"; applying_materials="applying_materials"
    rendering_preview="rendering_preview"; validating="validating"; correcting="correcting"
    exporting="exporting"; completed="completed"; failed="failed"; cancelled="cancelled"

class MaterialSpec(BaseModel):
    name: str = Field(max_length=80)
    color: str = Field(default="#777777", pattern=r"^#[0-9a-fA-F]{6}$")
    metallic: float = Field(default=.7, ge=0, le=1)
    roughness: float = Field(default=.28, ge=0, le=1)
    emissive: bool = False

class JointSpec(BaseModel):
    name: str = Field(max_length=80); joint_type: Literal["hinge","ball","fixed"]="hinge"

class ComponentSpec(BaseModel):
    name: str = Field(max_length=80); kind: str = Field(default="panel", max_length=60)
    count: int = Field(default=1, ge=1, le=100)
    joints: list[JointSpec] = []

class ExportSpec(BaseModel):
    formats: list[Literal["glb","blend","stl"]] = ["glb","blend"]

class RenderSpec(BaseModel):
    engine: Literal["BLENDER_EEVEE_NEXT","BLENDER_EEVEE"]="BLENDER_EEVEE_NEXT"
    resolution: int = Field(default=640, ge=256, le=1920)

class ModelSpec(BaseModel):
    project_name: str = Field(min_length=1, max_length=100)
    object_type: str = Field(default="product_object", max_length=80)
    description: str = Field(min_length=1, max_length=2000)
    style: str = Field(default="futuristic hard-surface", max_length=120)
    dimensions: dict[str, float] | None = None
    units: Literal["mm","cm","m"]="cm"
    materials: list[MaterialSpec] = []
    components: list[ComponentSpec] = []
    symmetry: Literal["x","y","z","none"] | None = "x"
    articulation: bool = False
    target_polycount: int | None = Field(default=80000, ge=100, le=300000)
    output_formats: list[Literal["glb","blend","stl"]] = ["glb","blend"]
    color_palette: list[str] = []
    special_features: list[str] = []
    negative_constraints: list[str] = []
    search_queries: list[str] = []
    quality: Literal["draft","standard","high"] = "high"

    @field_validator("project_name")
    @classmethod
    def safe_name(cls, value):
        if any(x in value for x in ("/","\\","..","\0")): raise ValueError("project name may not contain paths")
        return value.strip()

class ValidationResult(BaseModel):
    valid: bool; mesh_count: int=0; polygon_count: int=0; errors: list[str]=[]; warnings: list[str]=[]

class GenerationResult(BaseModel):
    files: dict[str,str]={}; validation: ValidationResult | None=None

class ProgressEvent(BaseModel):
    job_id: str; state: JobState; progress: int=Field(ge=0,le=100); message: str; timestamp: str=Field(default_factory=now_iso)

class GenerationJob(BaseModel):
    model_config = ConfigDict(protected_namespaces=())
    id: str; user_id: str="local"; original_prompt: str; state: JobState=JobState.queued
    progress: int=0; message: str="Queued"; created_at: str=Field(default_factory=now_iso)
    updated_at: str=Field(default_factory=now_iso); model_spec: ModelSpec | None=None
    errors: list[str]=[]; files: dict[str,str]={}; parent_job_id: str | None=None
    source_image_path: str | None=None
    source_image_paths: list[str]=[]
    part_name: str | None=None
    quality_preset: Literal["draft","standard","high"]="high"
    provider: str | None=None
