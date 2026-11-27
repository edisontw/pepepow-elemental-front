# Vanguard Blender pipeline

**Experimental, development-only.** Reconciled with GitHub main on 2026-11-27.
Standard units now use the accepted WebP impostor production path. This explicitly
requested Blender experiment does not replace that path, the runtime GLB fallback,
or the asset manifest. Its candidate is stored outside `public/` and is not shipped.

Requires Blender 5.2.x (tested with 5.2.2 LTS); no external add-ons, reconstruction
service, or paid generation jobs. Use factory startup for reproducible defaults.

```powershell
$blender = 'C:\Users\yench\blender-5.2.2-windows-x64\blender.exe'
& $blender --background --factory-startup --python-exit-code 1 --python tools/blender/build_vanguard.py -- --render
python tools/blender/validate_vanguard.py
```

Run from the repository root. `--output PATH` changes the output directory;
`--render` adds five pose previews. Outputs are ignored under `build/vanguard/`:
editable `vanguard.blend`, self-contained `unit-vanguard.glb`, packed source
textures, provenance, and optional pose PNGs. The checked-in script and canonical
reference images are sufficient to rebuild the asset; the binary `.blend` is local.

## Source and construction

`media/unit-production/reference-manifest.json` is the English-path manifest of
the authoritative unit art package. Both original Vanguard PNGs are now committed
under `media/unit-production/canonical/vanguard/`; their MD5 checksums must match
before modeling begins. Package README/MANIFEST were read and verified during
import. Alternates are not modeling inputs. The derived modeling plate is useful
context, but the canonical turnaround resolves silhouette/equipment differences.

The script authors fitted cross-section topology, inset armor shells, the asymmetric
shield and compact sword. It recalculates normals and creates face-local UV islands
in a guttered material atlas. Canonical steel/brass/leather/cloth swatches supply
the surface texture. The team swatch is neutralized for runtime faction tinting.
There is no baked elemental glow, image-to-mesh claim, or modification of the
old rigid-node fallback generator.

One compact 20-joint humanoid skin uses blended soft-joint weights with rigid armor
weights. Sword and shield follow hand attachment joints; `WeaponTip` is retained.
The output has one identity `ModelRoot`, one skin, two material primitives and
embedded `Idle`, `Move`, `Attack`, `Hit`, `Death` clips. Blender Z-up/-Y-forward is
converted by the exporter to runtime Y-up/+Z-forward, in metres.

Move uses a two-link leg solve and a 0.4-second in-place jog: 0.68m of stance-foot
travel over 0.2 seconds matches the existing 3.4m/s nominal playback calibration.
Pelvis motion is local and vertical only; the skeleton root never moves. Attack
has a short wind-up, strike at 0.2 seconds, and recovery. Damage still occurs on
the authoritative tick; this slice does not delay it to match the visual strike.
Death completes in 0.7 seconds to fit the existing renderer cleanup window.

## Candidate export and review

After inspecting the export and passing validation, update only the experiment:

```powershell
Copy-Item build/vanguard/unit-vanguard.glb media/unit-production/vanguard/skinned-candidate.glb
python tools/blender/validate_vanguard.py media/unit-production/vanguard/skinned-candidate.glb
npx tsc -p tools/blender/tsconfig.json
npx vitest run tests/rendering/unit-animation-profile.test.ts tests/rendering/unit-animation-controller.test.ts
```

The preview uses `unit.vanguard` solely to exercise the existing controller profile.
It loads the development candidate directly, without modifying the production
manifest. A future runtime replacement requires an explicit product decision and
fresh visual acceptance against the current gameplay build.

For a local review, run `npx vite --host 127.0.0.1`, then open
`http://127.0.0.1:5173/tools/blender/preview.html`. This development-only page uses
the actual PlayCanvas container loader and production animation controller. It
offers all clips, one/100 instances, RTS zoom and enemy tint. It is excluded from
the production entry point. The preview is not a replacement for gameplay testing.

The validator checks skin/weights, identity root, fixed root animation, vertical-only
pelvis translation, loop seams, clip names/durations, embedded resources, neutral
TEAM material, and geometry/file budgets. It does not certify visual fidelity.

## Acceptance status

This is a reference-led skinned experiment, not an artist-approved final.
The September session passed Blender pose review, GLB contract checks, seven
animation tests, TypeScript and production bundling. Its local WebGL preview
reported approximately 60 FPS with 100 instances before the last gait timing
adjustment. That observation is historical, not current full-game acceptance.

On 2026-11-27, after reconciling with main `a608442`, the candidate GLB validator,
preview TypeScript check, seven targeted animation tests and complete `npm run build`
passed, including pixel verification of 55 production atlases. The local build used
bundled Pillow 13.0.0; CI remains pinned to 11.3.0. No new browser/FPS acceptance
is claimed for this resumed session.

Remaining: user art-direction approval and full-game normal/low-quality acceptance
for locomotion contact, melee timing, Wet/Freeze, fog, selection/health readability,
and 100-unit performance with the battlefield and VFX present if runtime adoption
is later authorized. Do not propagate this experiment to the roster. No simulation,
navigation, replay or world-generation code is changed.
