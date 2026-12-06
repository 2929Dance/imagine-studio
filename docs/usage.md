# Usage

## Browser launcher

The launcher manages ComfyUI, llama.cpp, the FastAPI backend and the Vite frontend. Open `start.bat` on Windows or `./start.sh` on Linux to use the browser control panel.

It supports:

- Start, stop and restart for the complete mode or individual services
- Idle waits before stopping active generation
- Terminal and browser control with process ownership checks
- Foreground operation or `--daemon` / `-Daemon`
- Local or network listen addresses
- A token-bearing control-panel URL for remote access

## Run modes

- **Everything:** run Studio, ComfyUI and llama.cpp on one computer.
- **Rendering only:** expose ComfyUI and llama.cpp to a trusted web backend.
- **Web only:** run the gallery/backend/frontend without local model engines.

Web-only setup requires the rendering URLs in **Settings > Rendering servers**.

## Split-host setup

On the rendering computer:

1. Run rendering-only setup.
2. Choose Rendering only in the launcher.
3. Allow trusted network access.
4. Start ComfyUI and llama.cpp.

On the web computer:

1. Run web-only setup.
2. Open **Settings > Rendering servers**.
3. Enter full ComfyUI and llama.cpp URLs.
4. Enter the same optional bearer token on both protected proxies.

## Network security

The Studio and generation services have no application sign-in. Keep launcher and service ports behind a trusted LAN, VPN or reverse proxy. The control panel uses a bearer-like access token but plain HTTP. Do not expose it directly to the public internet.
