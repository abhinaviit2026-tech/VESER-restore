from __future__ import annotations
import re
from .schemas import ModelSpec, MaterialSpec, ComponentSpec

# Prefer specific parts over broad assemblies. Word-boundary matching below
# prevents "arm" inside "armor" and "suit" inside unrelated words.
SUPPORTED=("mobius","hand","arm","helmet","drone","suit","armor","armour","chair","table","lamp","stand","device","vehicle","prop","component")
def is_generate_intent(text: str) -> bool:
    t=text.lower()
    if re.search(r"\b(how|what|why|tutorial|explain)\b",t): return False
    create=r"(?:create|make|design|generate|build|forge|bana(?:o|do|de|na|ne)?|banwa(?:o|do)?|bna(?:o|do|de|na|ne)?)"
    subject=r"(?:3d|3-d|model|blender|hand|arm|drone|helmet|chair|lamp|stand|prop|suit|armor|armour|character|robot)"
    return bool(re.search(rf"\b{create}\b",t) and re.search(rf"\b{subject}\b",t))

def default_spec(prompt: str, formats=None) -> ModelSpec:
    p=prompt.lower(); kind=next((x for x in SUPPORTED if re.search(rf"\b{re.escape(x)}\b",p)),"product_object")
    aliases={"mobius":"mobius_strip","suit":"exosuit","armor":"exosuit","armour":"exosuit","hand":"mechanical_hand","arm":"robotic_arm","device":"product_object","prop":"product_object","component":"product_object"}
    kind=aliases.get(kind,kind)
    name=re.sub(r"[^a-zA-Z0-9 ]+","",prompt).strip()[:60] or "Vesper Model"
    emissive=not any(x in p for x in ("remove blue","no blue","without blue"))
    materials=[MaterialSpec(name="Brushed Silver",color="#88929e"),MaterialSpec(name="Matte Black",color="#111318",metallic=.35,roughness=.62)]
    if emissive: materials.append(MaterialSpec(name="Blue Emissive",color="#00aaff",metallic=.1,roughness=.2,emissive=True))
    component_map={
      "mechanical_hand":["palm","fingers","joints","wrist","forearm","cables","fasteners"],
      "robotic_arm":["base","shoulder","upper_arm","elbow","forearm","gripper"],
      "drone":["fuselage","arms","rotors","camera","landing_gear"],
      "helmet":["shell","visor","vents","ear_modules","neck_ring"],
      "exosuit":["helmet","torso","reactor","shoulders","arms","gauntlets","pelvis","legs","boots"],
    }
    comps=[ComponentSpec(name=x,kind=x) for x in component_map.get(kind,["body","panels","controls","fasteners"])]
    features=[]
    if any(x in p for x in ("cable","wire","hose")):features.append("visible cables")
    if any(x in p for x in ("battle","worn","weathered")):features.append("weathered")
    if any(x in p for x in ("thin","slim","sleek")):features.append("slim profile")
    return ModelSpec(project_name=name,object_type=kind,description=prompt,articulation=kind in ("mechanical_hand","robotic_arm"),materials=materials,components=comps,output_formats=formats or ["glb","blend"],special_features=features)

def modify_spec(spec: ModelSpec,instruction: str) -> ModelSpec:
    data=spec.model_dump(); low=instruction.lower(); data["description"] += " Modification: "+instruction
    if "remove" in low and "blue" in low:
        data["materials"]=[m for m in data["materials"] if not (m.get("emissive") or "blue" in m.get("name","").lower())]
        data["negative_constraints"].append("no blue emissive details")
    if "thin" in low and "finger" in low: data["special_features"].append("thin fingers")
    if "wrist" in low and ("long" in low or "extend" in low): data["special_features"].append("extended wrist")
    if any(x in low for x in ("more detail","more detailed","high quality")): data["quality"]="high";data["special_features"].append("extra mechanical detail")
    if "cable" in low and any(x in low for x in ("add","more","visible")): data["special_features"].append("visible cables")
    if "matte black" in low or "black metal" in low:
        for material in data["materials"]:
            if not material.get("emissive"): material.update(color="#111318",roughness=.58)
    if "silver" in low:
        for material in data["materials"]:
            if "silver" in material.get("name","").lower(): material.update(color="#9aa5b1",metallic=.9,roughness=.2)
    return ModelSpec.model_validate(data)
