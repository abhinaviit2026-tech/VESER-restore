# Free fine-tuned DesignForge route

The realistic free path for this laptop is a free Colab/Kaggle GPU, not local
RTX 3050 inference. Pixal3D's official training is a three-stage latent training
pipeline; Hunyuan/Pixal3D full inference also exceeds this laptop's VRAM. Use
the included notebook to generate a high-quality reference-to-GLB asset in a
free GPU session, then import it into Vesper's Blender cleanup pipeline.

## How to use

1. Open `notebooks/designforge_free_hunyuan.ipynb` in Google Colab.
2. Select a T4 GPU runtime.
3. Upload 1–8 clean concept/reference images (transparent or plain background,
   one object per image). For a repeatable suit style, use your own armour
   renders and keep the camera/lighting consistent.
4. Run all cells. The notebook uses the free Hunyuan3D-2mini turbo shape model,
   low-memory settings, exports `designforge_model.glb`, and downloads it.
5. Put the GLB in `data/designforge/assets/` or use DesignForge's import hook.

This is a few-shot visual adapter workflow: it makes the generated shape follow
your reference style without pretending that a full 3D foundation-model
fine-tune completed on a free session. Full Pixal3D fine-tuning requires staged
latent datasets (`ss_latent`, `shape_latent`, `pbr_latent`) and substantially
more compute; its official training commands are documented upstream.

## Dataset quality rules

- Use 12–50 consistent renders for a style adapter; 4–8 images are enough for
  one-off reconstruction.
- Include front, three-quarter, side and back views when possible.
- Avoid copyrighted character assets unless you have rights to train on them.
- Keep the object centred and remove floor/background clutter.

The resulting GLB should still be treated as a concept asset: Blender's
DesignForge post-processing validates transforms, bounds, polygon count, and
exports preview/BLEND/STL files, but it does not make the mesh manufacturing
ready.
