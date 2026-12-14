"""Embed Civitai-readable generation metadata (A1111 "parameters" text) in generated media.

Images: a `parameters` PNG text chunk, next to the ComfyUI `prompt` chunk that is already there.
Videos: the same text in the MP4 comment atom (Civitai does not read video tags yet, but other tools do).
"""
import json
import re
import struct
import zlib
from pathlib import Path

SAMPLER_NAMES = {"euler": "Euler", "euler_ancestral": "Euler a", "dpmpp_2m": "DPM++ 2M", "dpmpp_sde": "DPM++ SDE"}
LOADERS = {"UNETLoader": "unet_name", "CheckpointLoaderSimple": "ckpt_name"}
LORA_LOADERS = {"LoraLoader", "LoraLoaderModelOnly"}

# Civitai resources embedded for linking: the AIR's "@<id>" is the model version id, "+<n>" is ignored.
IMAGE_RESOURCES = ["urn:air:mossimage:checkpoint:civitai:3007871@3486581+3394729"]
_AIR = re.compile(r"urn:air:[\w/-]+:([\w/-]+):civitai:(\d+)@(\d+)")


def civitai_resources(airs: list) -> list[dict]:
    """AIRs, or (AIR, LoRA weight) pairs."""
    out = []
    for item in airs:
        air, weight = item if isinstance(item, tuple) else (item, 1.0)
        m = _AIR.match(air)
        if m:
            out.append({"modelVersionId": int(m[3]), "type": m[1], "weight": weight, "air": air} if m[1] == "lora"
                       else {"modelVersionId": int(m[3]), "type": m[1], "air": air})
    return out


def _stem(name: str) -> str:
    return Path(name.replace("\\", "/")).stem


def _quote(v: str) -> str:
    return json.dumps(v, ensure_ascii=False) if any(c in v for c in ',:"\n') else v


def graph_details(graph: dict) -> dict:
    """Model, LoRAs and sampler settings found in a ComfyUI API graph."""
    d: dict = {}
    loras: list[str] = []
    for node in graph.values():
        t, i = node.get("class_type"), node.get("inputs", {})
        if t in LOADERS and isinstance(i.get(LOADERS[t]), str):
            d["Model"] = _stem(i[LOADERS[t]])
        elif t in LORA_LOADERS and isinstance(i.get("lora_name"), str):
            loras.append(f"{_stem(i['lora_name'])}:{i.get('strength_model', 1)}")
        elif t == "KSampler":
            d["Steps"] = i.get("steps")
            d["Sampler"] = SAMPLER_NAMES.get(i.get("sampler_name"), i.get("sampler_name"))
            d["Schedule type"] = i.get("scheduler")
            d["CFG scale"] = i.get("cfg")
        elif t == "KSamplerSelect":
            d["Sampler"] = SAMPLER_NAMES.get(i.get("sampler_name"), i.get("sampler_name"))
        elif t == "BasicScheduler":
            d["Steps"] = i.get("steps")
            d["Schedule type"] = i.get("scheduler")
    if loras:
        d["Loras"] = ", ".join(loras)
    return d


def parameters_text(prompt: str, original: str | None, *, seed: int | None, size: tuple[int, int] | None,
                    details: dict, extra: dict | None = None, resources: list | None = None) -> str:
    """A1111 infotext: the (enhanced) prompt is the primary one, the user's own wording goes into a custom field."""
    # Civitai's parser only recognises a details line that starts with "Steps: ".
    head = {k: details.get(k) for k in ("Steps", "Sampler", "Schedule type", "CFG scale")}
    rest = {k: v for k, v in details.items() if k not in head}
    fields = {**head, "Seed": seed, "Size": f"{size[0]}x{size[1]}" if size else None, **rest, **(extra or {})}
    if original and original != prompt:
        fields["Original prompt"] = original
    line = ", ".join(f"{k}: {_quote(str(v))}" for k, v in fields.items() if v not in (None, ""))
    if resources:
        line += f", Civitai resources: {json.dumps(civitai_resources(resources), separators=(',', ':'))}"
    return f"{prompt}\n{line}" if line else prompt


def _png_chunks(data: bytes):
    i = 8
    while i + 8 <= len(data):  # a truncated file just ends the walk
        n, = struct.unpack(">I", data[i:i + 4])
        yield data[i + 4:i + 8], data[i + 8:i + 8 + n], i, i + 12 + n
        i += 12 + n


def png_info(data: bytes) -> tuple[tuple[int, int], dict | None]:
    """(width, height) and the embedded ComfyUI prompt graph, if any."""
    size, graph = (0, 0), None
    for t, body, _, _ in _png_chunks(data):
        if t == b"IHDR":
            size = struct.unpack(">II", body[:8])
        elif t == b"tEXt" and body.startswith(b"prompt\x00"):
            try:
                graph = json.loads(body[7:].decode("latin-1"))
            except ValueError:
                pass
    return size, graph


def closest_aspect(width: int, height: int, labels: list[str]) -> str | None:
    """Pick the ResolutionSelector label whose W:H ratio is closest to width/height."""
    if width <= 0 or height <= 0 or not labels:
        return None
    target = width / height
    best, best_d = None, float("inf")
    for label in labels:
        m = re.match(r"^(\d+):(\d+)", label)
        if not m:
            continue
        aw, ah = int(m[1]), int(m[2])
        d = abs(aw / ah - target)
        if d < best_d:
            best, best_d = label, d
    return best


def _chunk(t: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body))


def _text_chunk(key: str, text: str) -> bytes:
    """tEXt when Latin-1 fits; iTXt keeps other prompts (e.g. Japanese) intact."""
    try:
        return _chunk(b"tEXt", key.encode() + b"\x00" + text.encode("latin-1"))
    except UnicodeEncodeError:
        return _chunk(b"iTXt", key.encode() + b"\x00\x00\x00\x00\x00" + text.encode("utf-8"))


def embed_png(data: bytes, text: str, graph: dict | None = None) -> bytes:
    """Set the `parameters` chunk and, if given, replace `prompt` with a compat graph; ComfyUI's workflow chunks are dropped."""
    new = {"parameters": text}
    if graph is not None:
        new["prompt"] = json.dumps(graph, ensure_ascii=False)
    drop = set(new) | {"workflow", "prompt_original"}
    out, done = [data[:8]], False
    for t, body, start, end in _png_chunks(data):
        key = body.split(b"\x00", 1)[0].decode("latin-1") if t in (b"tEXt", b"iTXt") else None
        if key in drop:
            continue
        if t == b"IDAT" and not done:
            out.extend(_text_chunk(k, v) for k, v in new.items())
            done = True
        out.append(data[start:end])
    return b"".join(out)


def compat_graph(prompt: str, *, seed: int | None, size: tuple[int, int] | None, details: dict,
                 resources: list | None = None) -> dict:
    """Minimal standard ComfyUI graph. Civitai prefers the `prompt` graph over `parameters`, and the real
    graph (custom nodes, text from other nodes) can't be resolved, so it carries the facts explicitly.
    Resource AIRs go in as loader names, which is how Civitai links them."""
    graph: dict = {}

    def add(cls: str, inputs: dict) -> list:
        nid = str(len(graph) + 1)
        graph[nid] = {"class_type": cls, "inputs": inputs}
        return [nid, 0]

    res = civitai_resources(resources or [])
    model = add("UNETLoader", {"unet_name": details["Model"], "weight_dtype": "default"}) if details.get("Model") else None
    for r in (r for r in res if r["type"] not in ("lora", "unknown")):
        model = add("UNETLoader", {"unet_name": r["air"], "weight_dtype": "default"})
    loras = [(r["air"], r.get("weight", 1.0)) for r in res if r["type"] in ("lora", "unknown")]
    if not loras:
        for item in filter(None, (details.get("Loras") or "").split(", ")):
            name, _, strength = item.rpartition(":")
            loras.append((name, float(strength) if strength else 1.0))
    for name, strength in loras:
        inputs = {"lora_name": name, "strength_model": strength}
        if model:
            inputs["model"] = model
        model = add("LoraLoaderModelOnly", inputs)
    sampler = {v: k for k, v in SAMPLER_NAMES.items()}.get(details.get("Sampler"), details.get("Sampler") or "euler")
    w, h = size or (512, 512)
    ks = {
        "positive": add("CLIPTextEncode", {"text": prompt}), "negative": add("CLIPTextEncode", {"text": ""}),
        "latent_image": add("EmptyLatentImage", {"width": w, "height": h, "batch_size": 1}),
        "seed": seed or 0, "steps": details.get("Steps") or 20, "cfg": details.get("CFG scale") or 1.0,
        "sampler_name": sampler, "scheduler": details.get("Schedule type") or "simple", "denoise": 1.0,
    }
    if model:
        ks["model"] = model
    add("KSampler", ks)
    return graph


def embed_mp4(path: Path, text: str, graph: dict | None) -> None:
    """Remux (no re-encode) with `parameters` and a compat `prompt` tag (kept as is when graph is None);
    ComfyUI's own workflow tags are dropped."""
    import os

    import av

    tmp = path.with_suffix(".tmp.mp4")
    try:
        with av.open(str(path)) as src, av.open(str(tmp), "w", options={"movflags": "use_metadata_tags+faststart"}) as dst:
            tags = dict(src.metadata)
            tags.pop("workflow", None)
            if graph is not None:
                tags["prompt"] = json.dumps(graph, ensure_ascii=False)
            tags["parameters"] = text
            dst.metadata.update(tags)
            streams = {}
            for s in src.streams:
                o = dst.add_stream_from_template(s, opaque=True)
                o.metadata.update(s.metadata)
                o.disposition = s.disposition
                if s.codec_context is not None:
                    o.codec_context.codec_tag = s.codec_context.codec_tag
                if s.type == "video" and s.average_rate is not None:
                    o.codec_context.framerate = s.average_rate
                streams[s.index] = o
            for pkt in src.demux():
                if pkt.size:
                    pkt.stream = streams[pkt.stream.index]
                    dst.mux(pkt)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def mp4_info(path: Path) -> tuple[tuple[int, int], dict | None]:
    import av

    with av.open(str(path)) as c:
        v = c.streams.video[0]
        try:
            graph = json.loads(c.metadata.get("prompt_original") or c.metadata.get("prompt") or "")
        except ValueError:
            graph = None
        return (v.width, v.height), graph


# ---- refreshing the Civitai resources of an existing file (done on download, so old files get current links)
_RESOURCES_TAIL = re.compile(r", Civitai resources: \[[^\n]*\]\s*$")


def refresh_text(text: str, resources: list) -> str:
    text = _RESOURCES_TAIL.sub("", text.rstrip())
    return f"{text}, Civitai resources: {json.dumps(civitai_resources(resources), separators=(',', ':'))}" if resources else text


def refresh_graph(graph: dict | None, resources: list) -> dict | None:
    """Rebuild the model and LoRA loaders of a compat graph (see compat_graph) from the current resources.
    Graphs that are not compat graphs (real ComfyUI graphs) are returned untouched."""
    if not graph or not all(k.isdigit() for k in graph) or not any(n.get("class_type") == "KSampler" for n in graph.values()):
        return graph
    g = json.loads(json.dumps(graph))
    res = civitai_resources(resources)
    local_loras, drop = [], []
    for nid, n in g.items():
        t, i = n.get("class_type"), n.get("inputs", {})
        if t in LORA_LOADERS:
            drop.append(nid)
            if not str(i.get("lora_name", "")).startswith("urn:air:"):
                local_loras.append((i.get("lora_name"), i.get("strength_model", 1.0)))
        elif t == "UNETLoader" and str(i.get("unet_name", "")).startswith("urn:air:"):
            drop.append(nid)
    for nid in drop:
        del g[nid]
    ids = iter(range(max(map(int, g), default=0) + 1, 10**6))

    def add(cls: str, inputs: dict) -> list:
        nid = str(next(ids))
        g[nid] = {"class_type": cls, "inputs": inputs}
        return [nid, 0]

    model = next(([nid, 0] for nid, n in g.items() if n.get("class_type") in LOADERS), None)
    for r in (r for r in res if r["type"] != "lora"):
        model = add("UNETLoader", {"unet_name": r["air"], "weight_dtype": "default"})
    loras = [(r["air"], r["weight"]) for r in res if r["type"] == "lora"] or local_loras
    for name, strength in loras:
        model = add("LoraLoaderModelOnly", {"lora_name": name, "strength_model": strength, **({"model": model} if model else {})})
    if model:
        next(n for n in g.values() if n.get("class_type") == "KSampler")["inputs"]["model"] = model
    return g


def _png_text(data: bytes, key: str) -> str | None:
    for t, body, _, _ in _png_chunks(data):
        if t == b"tEXt" and body.startswith(key.encode() + b"\x00"):
            return body[len(key) + 1:].decode("latin-1")
        if t == b"iTXt" and body.startswith(key.encode() + b"\x00"):
            return body[len(key) + 1:][2:].split(b"\x00", 2)[2].decode("utf-8")  # skip the compression flag and method
    return None


def refresh_png(data: bytes, resources: list) -> bytes:
    text = _png_text(data, "parameters")
    if text is None:
        return data
    graph = png_info(data)[1]
    new_graph = refresh_graph(graph, resources)
    return embed_png(data, refresh_text(text, resources), new_graph if graph else None)


def refresh_mp4(path: Path, resources: list) -> None:
    """In place; files without our `parameters` tag are left alone."""
    import av

    with av.open(str(path)) as c:
        text = c.metadata.get("parameters")
        try:
            graph = json.loads(c.metadata.get("prompt") or "")
        except ValueError:
            graph = None
    if text:
        embed_mp4(path, refresh_text(text, resources), refresh_graph(graph, resources) if isinstance(graph, dict) else None)
