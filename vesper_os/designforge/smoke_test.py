import argparse, time
from .orchestrator import DesignForgeOrchestrator
def main():
    parser=argparse.ArgumentParser(description="Run a real DesignForge Blender generation")
    parser.add_argument("prompt",nargs="?",default="Create a futuristic mechanical hand")
    parser.add_argument("--image",help="Optional reference image for neural image-to-3D providers")
    args=parser.parse_args()
    forge=DesignForgeOrchestrator();job=forge.create(args.prompt,["glb","blend","stl"],source_image_path=args.image)
    while forge.get(job.id).state.value not in ("completed","failed","cancelled"): time.sleep(.5)
    done=forge.get(job.id);print(done.model_dump_json(indent=2));return 0 if done.state.value=="completed" else 1
if __name__=="__main__":raise SystemExit(main())
