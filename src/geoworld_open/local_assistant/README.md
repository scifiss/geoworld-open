# GeoWorld Local Assistant — four connected agentic applications

Local-only depth-imaging and protocol-repair update for GeoWorld Open (tested against commit b0e1073).
Unpublished experimental reference science, not production agent logic. Do not
commit this overlay to the public repository without reviewing AGENTS.md and
docs/public-private-boundary.md.

## Installation (macOS/Linux)
From the GeoWorld Open repository root, back up any existing
`src/geoworld_open/local_assistant/` before extracting the overlay. This ZIP
replaces the assistant's app.py and local_agent.py, adds applications.py, and
includes tests; it does not change Studio or the protected backend.

```bash
# From the repository root
python3 -m venv .venv     # only if you do not already have a virtual environment
source .venv/bin/activate
python -m pip install -e '.[demo,dev]'
```

Install Ollama from https://ollama.com if necessary. Start the Ollama desktop app,
or run `ollama serve` in a separate terminal if the server is not already running.
Then:

```bash
ollama pull qwen2.5:7b
ollama list
curl http://127.0.0.1:11434/api/tags
python -m geoworld_open.local_assistant
```

Open http://127.0.0.1:8503 in your browser. If Ollama is already running, do not
start a second server. Select a downloaded model in the sidebar and click
Refresh connection if necessary. No API keys or hosted GeoWorld service required.
All computations run on the local CPU; Ollama can use its own supported accelerator.
The local assistant requires the Python dependencies already declared by GeoWorld.

## Sequential chat examples
Enter each prompt in the SAME conversation and approve the proposed task
by clicking **Run approved task** in the scientific workspace. By default,
tasks are reviewed before execution; the optional auto-run toggle skips approval
only for bounded, validated tasks. The sidebar's manual application examples
exercise exactly the same numerical execution path without an LLM.

1. **Geological modeling**: Build a 2D three-layer shale–sand–shale model, each
   150 m thick, 160 x 90 cells, dx=10 m, dz=5 m, a 60 degree normal fault at
   x=800 m and reference depth 225 m, throw 40 m, right side down. Generate
   the scientific fields. Use default illustrative rock properties.
2. **Imaging**: Using the active model, generate a synthetic zero-offset
   Kirchhoff seismic section and compare migration at 3000 and 3600 m/s
   using a 25 Hz Ricker wavelet.
3. **Inversion**: Using the active model, invert the synthetic pre-wavelet
   AVO reflectivity for Vp, Vs and density fractional contrasts, using
   Vs/Vp=0.52, damping=0.02, and 2% RMS Gaussian noise.
4. **Interpretation**: Interpret the latest migrated image of the active
   model. Automatically pick candidate horizons within 65 m of reference
   seeds, and flag adjacent-trace offsets of at least 20 m. Explain the
   geological implications and limitations.
5. **Optional follow-up**: Compare the latest interpretation with the
   active model synthetic seismic (run interpretation again using the
   active_model source). Or change only the sandstone porosity to 0.30.
   A model revision invalidates the current migration context; re-run
   imaging before interpreting a migration of the revised model.
6. **Scientific Q&A**: Explain the last computed result, including its
   limitations. No computation is needed for conceptual questions.

If the LLM emits invalid structured output, the assistant reports the error
and preserves prior results. Try a simpler prompt or use the manual sidebar.
Run one scientific task per conversational turn; this is not an autonomous
multi-step planner. A new conversation does not delete saved results.

## Methods
- Modeling: public GeoWorld ScenarioSpec workflow, explicit layers, elastic
  properties, fault/fold, reflectivity, synthetic seismic and angle gather.
- Imaging: direct poststack zero-offset Kirchhoff depth migration following
  [the course-FWI-basics lab](https://github.com/aaspip/course-FWI-basics/blob/main/lab-migration/Lab-Migration-Poststack_Kirchhoff_Depth_Migration.ipynb).
  Uses signed impedance reflectivity on the native active-model grid, weighted
  linear scatter, one centered Ricker convolution, and unweighted coherent
  interpolation directly onto depth. Propagation and migration each use
  explicit surface velocity and vertical gradient v(z)=v0+gz*z, with bounded
  half aperture. The geological model supplies reflectivity, not heterogeneous
  ray propagation. A separate exact adjoint test verifies the weighted forward
  operator; actual imaging does not convolve a second time. Truth overlays and
  depth MAE, RMSE, bias and window-edge fractions evaluate reflector location.
  Not RTM, full-wave propagation, heterogeneous eikonal KDM or true-amplitude
  imaging.
- Inversion: damped three-term Aki–Richards least squares for relative elastic
  contrasts from synthetic pre-wavelet angle reflectivity. Fixed Vs/Vp;
  synthetic generation uses spatially varying ratios. Damping and angle
  coverage limit resolution; not absolute elastic-model inversion or FWI.
- Interpretation: same-polarity amplitude extrema in seed-centered depth
  windows, no interpolation for missing picks, adjacent-trace jump screening.
  No truth or fault geometry used for picking. Candidate offsets are not
  verified faults. Supports either active-model depth convolution or its latest
  migrated section. Markdown report contains computed observations and limits.

## Code and results
- `app.py`: chat, manual examples, approval, context, figures, downloads.
- `local_agent.py`: typed plan, loopback Ollama adapter, validation, dispatch,
  provenance, model persistence during a conversation.
- `kirchhoff_depth.py`: SI-unit analytical gradient traveltimes, scatter, direct depth migration and depth metrics.
- `applications.py`: numerical workflows and parameter contracts;
  modeling uses the existing GeoWorld SDK.
- `__main__.py`: loopback launch on port 8503.

Runs are stored under `runs/local_assistant/` relative to the launch directory
(or set GEOWORLD_LOCAL_RUNS). Each has arrays, PNG figures, local-receipt.json
and SHA-256 local-manifest.json. Model runs also retain the official public
manifest. Derived runs record the source and model run IDs. Inputs are integrity
checked before derived execution; these local manifests detect accidental
corruption, not adversarial modification by a user who can rewrite manifests.
The workspace keeps prior successful results selectable and preserves the active
editable model while running other applications. Download results from Evidence
& data. Context is session-scoped; saved run files remain after restart, but
automatic restoration of a prior session is not implemented.

## Tests
```bash
python -m pytest tests/test_local_assistant.py tests/test_local_applications.py tests/test_local_kirchhoff.py tests/test_open_core_boundary.py -q
```

Development verification: 14 assistant tests, 4 applications tests, 6 new Kirchhoff and protocol tests, and 5 public boundary tests passed. Tests cover actual numerical executions, exact adjoint
check, point reflector focus, known AVO inversion, tamper detection, structured
mock Ollama transport and full Streamlit chat/approval workflow. A real Ollama
model was not available in the test environment; real model selection and
structured-output adherence need to be checked on the user's machine.

## Reproduce the worked example without a browser or LLM
```bash
python -m geoworld_open.local_assistant.demo --output runs/local_assistant_demo
```
This builds one model, images it, inverts its AVO reflectivity, and interprets
both its depth-convolved section and its migrated image. The separately supplied
example-results ZIP contains the exact files from this headless execution.

## Imaging update: repair of mixed LLM plans

If the model emits an image action with a valid imaging configuration plus
redundant build/edit arguments, the local adapter discards those irrelevant
arguments, records a protocol note and forces user approval even with auto-run
enabled. The active model is not changed. Invalid imaging settings are never
silently corrected; the adapter attempts one schema-repair response and requires
approval. Always inspect the plan. If Ollama still fails, choose Seismic imaging
in Manual examples and use the explicit surface velocity, gradient, aperture
and frequency inputs. No LLM is needed for numerical execution.

Use the original prompt, or this more explicit equivalent:
"Image the active model using zero-offset poststack Kirchhoff depth migration.
Generate data at 3000 m/s, gradient 0, 25 Hz Ricker; compare migration at
3000 and 3600 m/s, both zero gradient. Keep the active geological model unchanged."

Gradient experiment:
"Use the active geological model and generate zero-offset data with a surface
velocity of 1500 m/s, vertical gradient 0.25 (m/s)/m, and a 25 Hz Ricker wavelet.
Migrate at 1500 m/s surface velocity with gradients 0.25 and 0.35 (m/s)/m.
Use 600 m half aperture. Compare reflector depth errors."

The actual notebook's four-reflector original data were migrated both with the
notebook's summation and GeoWorld's independent SI-unit implementation. With
the same aperture membership (excluding exactly-at-boundary traces with
2.99999999 km), maximum normalized image difference was 2.31e-13.
With nominal 3 km apertures, floating-point boundary membership differs between
km and SI coordinates; maximum normalized difference was 0.0697. The output
package includes the full validation summary and gradient error measurements.
The numerical forward model adapts the notebook to the active geological grid
and signed impedance contrasts instead of the notebook's fixed positive
reflector curves; it is not claimed to reproduce the notebook's forward data
sample for sample.

After restarting, create the active model again (saved runs are not automatically
restored). Existing run directories remain untouched by installation.
