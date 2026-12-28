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

# Advanced local research extension

The new **Advanced research** sidebar and research chat action connect multiple
methods in a single reviewed plan. This is a private, local experimental overlay
for the public SDK; do not publish it as a production capability. Existing
legacy modeling, poststack Kirchhoff imaging, AVO, interpretation and benchmarks
remain available. Install SciPy in the same Python environment:

```bash
python -m pip install -e '.[demo,dev]' 'scipy>=1.10'
python -m geoworld_open.local_assistant
```

Start Ollama (if desired) and open http://127.0.0.1:8503. Select **Advanced
research > Full connected experiment > Prepare research example > Run approved
task**. No LLM is required for this manual example. A research plan is always
approved before execution, even if automatic execution of ordinary tasks is
enabled. Individual manual research steps require an existing research model
or an editable legacy model that can be resampled to a small isotropic 2-D grid.

## Chat examples

- "Create a stochastic 3D geological model with 48 x 12 x 40 cells (x,y,z),
  20 m spacing, two faults and seed 17. Then perform prestack Kirchhoff
  migration, RTM, LSRTM, prestack elastic inversion with UQ, crosswell tomography,
  acoustic FWI, ML interpretation and generate a PDF report. Use a research plan."
- "Build a stochastic 3D research model with three faults and seed 21."
- "Use the active research model, compare prestack Kirchhoff migration with the
  matched and smoothed heterogeneous pyekfmm traveltime models."
- "Run acoustic RTM and LSRTM using 12 Hz and four CGLS iterations."
- "Run prestack elastic contrast inversion with 3% RMS Gaussian noise and report
  conditional posterior standard deviations."
- "Run crosswell traveltime tomography and evaluate held-out ray-pair errors."
- "Start acoustic FWI from the tomography estimate, with 12 Hz and two iterations.
  Then run prestack migration using the FWI estimate and generate a PDF report."
- "Interpret the active research state with the synthetic-trained fault and
  facies classifiers, track horizons and make a PDF report."

Research plan JSON example (use as an instruction to Ollama, not direct Python):
```json
{"action":"research","message":"Connected workflow","research":{"steps":[
{"kind":"build3d","seed":17,"fault_count":2},
{"kind":"prestack"},
{"kind":"wave_imaging","iterations":3},
{"kind":"elastic","noise":0.02},
{"kind":"tomography"},
{"kind":"fwi","iterations":3},
{"kind":"interpret_ml"},
{"kind":"report"}]}}
```

## Headless reproduction and refinement
```bash
python -m geoworld_open.local_assistant.research_demo --output runs/local_research --refine
python -m pytest tests/test_local_assistant.py tests/test_local_applications.py tests/test_local_kirchhoff.py tests/test_local_research.py tests/test_open_core_boundary.py -q
```
The optional refinement creates a second verified run, starting FWI from
tomographic Vp and migrating using the FWI estimate. Repeated FWI steps otherwise
use the last accepted estimate. All synthetic truth and original models remain
unchanged. No arbitrary file paths or code are accepted from the LLM.

## Files introduced
- research_model.py: bounded stochastic 3-D layered, folded, multi-fault
  volumes with variable layer thickness, lenses and spatially correlated Vp,
  Vs, density, porosity; all arrays ordered (z,y,x).
- research_imaging.py: second-order pyekfmm eikonal fields through a
  heterogeneous Vp, distinct source/receiver travel times, diffraction
  scattering and direct prestack depth backprojection.
- fmm_backend.py: shared native pyekfmm adapter for isotropic first-arrival fields.
- research_traveltime.py: surface surveys, receiver interpolation and gradient raypaths.
- research_wave.py: constant-density 2-D acoustic FD pressure solver,
  exact discrete Born tangent and reverse recurrence; RTM as Born adjoint,
  CGLS LSRTM on controlled matched Born data, nonlinear crosswell FWI using
  line search. Surface acquisition for RTM, crosswell for FWI. Initial velocity
  can be explicit constant, truth-smoothed reference, or accepted FWI estimate;
  FWI can also import the tomography estimate.
- research_inversion.py: fixed-background linearized prestack angle reflectivity
  with depth-sample wavelet convolution, separable damped SVD inverse and
  conditional Gaussian posterior standard deviation; coarse straight-ray
  crosswell tomography with regularized slowness and ray-pair holdout.
- research_interpretation.py: balanced logistic fault-interface classifier
  trained on five independent synthetic depth-convolved sections, elastic
  property nearest-centroid facies classifier, dynamic-programming horizon
  tracking using available prestack or LSRTM image.
- research.py: typed bounded plans, method selection by declared goal, data
  dependencies, self-evaluation, persistent research state, PDF report.
- research_demo.py: complete reproducible headless demonstration.
- app.py and local_agent.py: integrated plan approval, status, shared state,
  verified local carry-over, figures, result ZIP and PDF download.

Each run contains research_state.npz (numeric-only named arrays), PNG figures,
receipt and local SHA-256 inventory. Use numpy.load(..., allow_pickle=False).
Coordinates x_m/y_m/z_m and spacing_m are saved. Figure axes marked index are
grid indices, not physical metres. Data and numerical limits are explicit
in local-receipt.json. Research state is independent of the legacy editable
GeoSpec model. Starting a new legacy model clears the current research pointer;
starting a new research volume intentionally resets the research state while
preserving previous run folders. A research operation can import a legacy model
if no research state exists. No session rehydration after browser/server restart.

## Scientific limitations (important)
- Full 3-D geology is generated, but propagation, inversion and interpretation
  are 2-D central inline. No full 3-D computation or arbitrary user-defined geometry.
- Prestack and surface first-arrival modeling use pyekfmm (install with
  python -m pip install pyekfmm==0.0.9.0). The eikonal approximation is
  isotropic and high-frequency; representative rays use PyEKFMM stream2d
  with endpoint and slowness-integral checks. Virtual diagnostic paths in
  traveltime-field plots are separate from surface survey pairs.
  Imaging is kinematic; no true amplitude, free-surface multiples or anti-aliasing.
- RTM/LSRTM use a controlled matched Born experiment; a nonlinear residual is
  exported separately. FWI minimizes full acoustic waveform residual; no elastic
  or production FWI. Model error can worsen even when data fit improves.
- FWI and RTM/LSRTM defaults use highly informative smooth truth-derived
  backgrounds; tomography default constant is derived from synthetic median.
  These are reference experiments, not independent field validation.
- Angle-convolved elastic contrast inversion is depth-sample convolution, not
  time-domain field prestack seismic or absolute elastic inversion. UQ is
  conditional on fixed forward operator, damping/prior and assumed noise.
- Straight-ray crosswell tomography uses random ray holdout, not independent
  survey/well holdout. Estimate is coarse.
- Machine learning models are fitted from scratch on five synthetic realizations,
  not trained on real labeled seismic. Fault probabilities are balanced-model
  scores, not calibrated probabilities, and can give many false positives.
  Facies uses elastic properties; high synthetic accuracy is not seismic-only
  discrimination. Horizons are candidate tracks without guaranteed topology.
- Method selection is explicit goal-based routing. The bounded executor does
  not autonomously invent algorithms, use the web, or silently modify objectives.
  One approved multi-step plan runs sequentially; objective checks and accepted
  FWI line-search updates are deterministic. A failed task leaves the previous
  successful run active.
- No live Ollama was available in the development test environment. Chat and
  approval tests use mock Ollama structured output; numerical runs are actual.

## Model setup and missing prerequisites

On a fresh Scientific assistant session, use **Prepare starter geological
model** and approve the explicit reference configuration. Missing active-model
messages include a runnable starter prompt and resume instructions. For a
blocked documented first-arrival command, the session retains the original
request so it can be prepared after the model is verified, without retyping
survey parameters. See MODEL_SETUP_UPDATE.md.

## Deepwave wavefield forward modeling

The new `wavefield_forward` research operation calls the real
`deepwave.scalar` propagator (tested with Deepwave 0.0.22), generating
2-D acoustic pressure snapshots and full source-receiver-time gathers.
Install PyTorch and Deepwave separately when needed. See
DEEPWAVE_FORWARD_UPDATE.md for the exact manuscript commands, numerical
assumptions, outputs and tests.

## Real 3-D FaultViTNet interpretation

Select **3D seismic fault interpretation (FaultViTNet)** in the sidebar. Supply local checkpoint and raw seismic file paths, survey dimensions, inference parameters and slice coordinates. The local Ollama planner produces a validated plan; approve execution or use the manual options. See [FAULTVITNET_UPDATE.md](FAULTVITNET_UPDATE.md) for the complete Kerry notebook-compatible workflow, installation, trust considerations and output conventions.
