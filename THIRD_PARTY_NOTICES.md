# Third-party components

Namma Space is our own orchestration, capture SOP, quality checks, backup/resume and viewer integration
around the open-source components below. We do not claim their algorithms. Every component used by the
pipeline allows commercial use.

## Reconstruction pipeline (`namma/`, run on Molab)

| Component | Role | Licence |
| --- | --- | --- |
| [gsplat](https://github.com/nerfstudio-project/gsplat) (commit `512d366`, patched in `env/patches/`) | Differentiable Gaussian splat rendering, MCMC training | Apache-2.0 |
| [COLMAP / pycolmap](https://github.com/colmap/colmap) 4.2.1, CPU build | SIFT features (fallback), matching, geometric verification, camera poses, undistortion | BSD-3-Clause (GPU SiftGPU is never used) |
| [LightGlue](https://github.com/cvg/LightGlue) (commit `5a650c4`) code and ALIKED-LightGlue weights | Learned feature matching on the GPU for the camera solve | Apache-2.0 |
| [ALIKED](https://github.com/Shiaoming/ALIKED) code (via LightGlue) and aliked-n16 weights | Learned keypoints and descriptors | BSD-3-Clause |
| [Kornia](https://github.com/kornia/kornia) 0.8.2, kornia-rs | Image utilities used by LightGlue's ALIKED | Apache-2.0 |
| [OWLv2](https://huggingface.co/google/owlv2-base-patch16-ensemble) weights via [transformers](https://github.com/huggingface/transformers) | Finding places automatically (namma/places.py) | Apache-2.0 / Apache-2.0 |
| [SigLIP Base 224](https://huggingface.co/google/siglip-base-patch16-224) weights and tokenizer via transformers and [tokenizers](https://huggingface.co/docs/tokenizers/) | Checking proposed names on original views (namma/place_check.py) | Apache-2.0 |
| [DINOv2](https://github.com/facebookresearch/dinov2) ViT-S/14 weights via [timm](https://github.com/huggingface/pytorch-image-models) | Finding look-alike frames (revisits, loops) for matching | Apache-2.0 / Apache-2.0 |
| [LPIPS](https://github.com/richzhang/PerceptualSimilarity) with torchvision AlexNet weights | Perceptual score of held-out views (evaluation only) | BSD-2-Clause / BSD-3-Clause |
| [PPISP](https://github.com/nv-tlabs/ppisp) (commit `a247368`, optional: `train.ppisp`) | Per-frame exposure, vignetting, colour and camera-response correction during training | Apache-2.0 |
| [Depth Anything V2 Small](https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf) weights via transformers | Monocular depth and normal priors (the default since 11 Dec 2026) | Apache-2.0 / Apache-2.0 |
| [MoGe-2](https://github.com/microsoft/MoGe) code and [moge-2-vitl-normal](https://huggingface.co/Ruicheng/moge-2-vitl-normal) weights | Monocular depth and normal priors (earlier builds; no longer the default) | MIT |
| [utils3d](https://github.com/EasternJournalist/utils3d) (MoGe dependency) | Geometry utilities | MIT |
| [Open3D](https://github.com/isl-org/Open3D) 0.19 | TSDF fusion of rendered depth into the collision mesh | MIT |
| [PyTorch](https://github.com/pytorch/pytorch) 2.11 | Training runtime | BSD-3-Clause |
| [OpenCV](https://github.com/opencv/opencv), [PyAV](https://github.com/PyAV-Org/PyAV), [trimesh](https://github.com/mikedh/trimesh), NumPy, SciPy | Images, video decoding, GLB export, maths | Apache-2.0 / BSD-3-Clause / MIT / BSD-3-Clause / BSD-3-Clause |
| [marimo](https://github.com/marimo-team/marimo), [gdrive-fsspec](https://github.com/marimo-team/gdrive-fsspec) | Cloud notebook (the studio), Google Drive backup | Apache-2.0 / BSD-3-Clause |
| [Node.js](https://nodejs.org) 24 via [nodejs-wheel](https://github.com/njzjz/nodejs-wheel) | Builds the web viewer and runs the website stage's packaging tools | MIT / MIT |

The COLMAP vocabulary tree used for loop detection is downloaded from COLMAP's release page; its licence is
not stated (set `sfm.loop_detection` to false to avoid it). MoGe's MIT weights were trained partly on
research datasets; that is a general uncertainty, not a stated restriction.

## Capture app (`capture-app/`)

AndroidX and Jetpack Compose, Apache-2.0; JUnit 4 (EPL-1.0) for its tests only, never in the app. No native libraries, no
model weights, no network.

## Viewer (`viewer/`)

See [`viewer/THIRD_PARTY_NOTICES.md`](viewer/THIRD_PARTY_NOTICES.md): Aholo Viewer, Three.js, recast-navigation,
PlayCanvas splat-transform and Vite, all MIT; wrangler (MIT or Apache-2.0) publishes the site to Cloudflare Pages.

## Methods

3D Gaussian Splatting (Kerbl et al., SIGGRAPH 2023); 3D Gaussian Splatting as MCMC (Kheradmand et al.,
NeurIPS 2024); MoGe-2 (Wang et al., 2025); Structure-from-Motion Revisited (Schönberger and Frahm, CVPR 2016);
KinectFusion-style TSDF fusion (Newcombe et al., 2011).

An earlier prototype of this project used PlanarGS (Mayan-101/NammaPlanarGS); that code is not part of this
repository.
