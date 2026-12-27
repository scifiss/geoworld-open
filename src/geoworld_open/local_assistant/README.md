# GeoWorld local assistant (unpublished experimental extension)

This folder is an optional local extension for a user's GeoWorld Open checkout.
It uses only public reference science and the Ollama loopback API. It is not the
protected GeoWorld production agent; no protected implementation or credentials
are included. Keep this overlay local unless its publication is explicitly
reviewed. No hosted service, cloud API key, or private backend is needed.

## Install in your existing checkout

Extract the overlay archive at the **root** of your existing geoworld-open
checkout, not inside src/geoworld_open. It adds the folder
src/geoworld_open/local_assistant plus tests/test_local_assistant.py.
It does not overwrite other existing GeoWorld files.

On macOS, install and open Ollama first. Then run:

    ollama pull qwen2.5:7b
    ollama list
    curl http://localhost:11434/api/tags

If Ollama is not running, open the app or run ollama serve in another terminal.

From your GeoWorld repo root:

    source .venv/bin/activate
    python -m pip install -e '.[demo,dev]'
    python -m geoworld_open.local_assistant

Create the venv first with python3 -m venv .venv if needed.
Open http://localhost:8503. Use --port 8504 to change the port.
Equivalent explicit launch:

    python -m streamlit run src/geoworld_open/local_assistant/app.py --server.address 127.0.0.1 --server.port 8503

Select the downloaded model in the sidebar. Ask questions in Message GeoWorld.
Review the validated task and click Run approved task, or enable automatic
execution for bounded tasks. Manual benchmark buttons work without Ollama.

Outputs are saved to runs/local_assistant/ relative to your launch directory,
or the directory named by GEOWORLD_LOCAL_RUNS. No output is written inside the
installed package.

## Example prompts

- What is acoustic impedance?
- Build a three-layer shale-sand-shale model with 150 m thick layers and a
  60-degree normal fault at x=800 m and reference depth=225 m, throw 40 m, right side down.
- Change only the sand porosity to 0.30 and P-wave velocity to 2500 m/s;
  compare the revised seismic response.
- Run the public co2-monitoring benchmark.
- Run the faulted synthetic horizon tracking case.

## Limits

All simulations are bounded, illustrative public reference computations.
No field inversion, RTM, FWI, pressure diffusion, real seismic uploads,
arbitrary generated code, private reasoning services or advanced interpretation.
Porosity and elastic constants are explicit independent inputs, not calibrated
rock physics. The LLM can misunderstand requests; review the GeoSpec. Chat and
active model are session-local; verified artifacts persist on disk.

Run tests at the repository root:
    python -m pytest -q tests/test_local_assistant.py

Tests use simulated Ollama responses to validate communication and execution;
a real downloaded model must be tested on your Mac.
