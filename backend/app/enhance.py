"""Prompt enhancement: build LLM input, clean output, add the deterministic H3 parts."""

from __future__ import annotations

import json
import re
import struct
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .llm import LlmClient, system_prompt
from .schemas import H3Mode, RefmodRef

H3_KEYS = ("integrated_multimodal_description:", "overall_soundscape:", "non_diegetic_music:")
I2VA_LINE = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."


class EnhanceError(Exception):
    pass


@dataclass
class EnhanceResult:
    prompt: str
    attempts: int
    seed: int  # LLM seed of the successful attempt
    system_hash: str


def _clean(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```\w*\s*\n", "", text)
    text = re.sub(r"\n```\s*$", "", text)
    return text.strip()


def _reject_refusal(text: str) -> None:
    """LLMs sometimes answer with a policy refusal instead of a prompt; retry that."""
    if re.search(r"i cannot fulfill", text, re.IGNORECASE):
        raise EnhanceError("LLM refused the request")


def finalize_image(text: str) -> str:
    text = _clean(text)
    _reject_refusal(text)
    if len(text) < 10:
        raise EnhanceError("empty or too short image prompt")
    return text


def _mention_music(body: str, starts: list[int]) -> str:
    """The model drops the score when there is speech, so repeat it in the soundscape (the music field stays)."""
    _, sound_at, music_at = starts
    sound = body[sound_at + len(H3_KEYS[1]):music_at].strip()
    music = body[music_at + len(H3_KEYS[2]):].strip()
    if not music or music.upper().startswith("N/A"):
        return body
    sound = "" if sound.upper().startswith("N/A") else sound
    merged = f"{sound} Background music stays clearly audible under any speech: {music}".strip()
    return f"{body[:sound_at + len(H3_KEYS[1])]} {merged}\n\n{body[music_at:]}"


def finalize_h3(text: str, mode: H3Mode) -> str:
    """Best-effort cleanup: strip preamble and mention music when keys match. Never reject for format —
    IQ2 models often typo field names, and a near-miss prompt still renders better than a failed job.
    Refusals ("I cannot fulfill…") still raise so enhance can retry."""
    text = _clean(text)
    _reject_refusal(text)
    start = text.find(H3_KEYS[0])
    if start >= 0:
        body = text[start:]
        pos = -1
        starts: list[int] = []
        for key in H3_KEYS:
            found = body.find(key, pos + 1)
            if found < 0:
                starts = []
                break
            starts.append(found)
            pos = found
        if starts and "[Shot 1]" in body:
            body = _mention_music(body, starts)
        text = body
    if mode is H3Mode.I2VA and not text.startswith(I2VA_LINE):
        return f"{I2VA_LINE}\n\n{text}"
    return text


def h3_direct(text: str, mode: H3Mode) -> str:
    """H3 prompt built without the LLM: the given description becomes the single shot."""
    body = f"{H3_KEYS[0]} [Shot 1] {text.strip()}\n\n{H3_KEYS[1]} N/A\n\n{H3_KEYS[2]} N/A"
    return f"{I2VA_LINE}\n\n{body}" if mode is H3Mode.I2VA else body


# Embedded RefMod concept_types that describe action/pose; fold into the prompt, not <Subject N>.
MOTION_CONCEPT_TYPES = frozenset({"pose_motion"})


def refmod_label(name: str) -> str:
    return re.sub(r"_?refmod$", "", name, flags=re.IGNORECASE) or name


def _read_refmod_members(path: Path) -> list[tuple[str, str]]:
    """[(concept_type, description), ...] from a RefMod safetensors header."""
    with path.open("rb") as f:
        size = f.read(8)
        if len(size) != 8:
            raise ValueError("incomplete safetensors header")
        length = struct.unpack("<Q", size)[0]
        if length > 100_000_000:
            raise ValueError("safetensors header is too large")
        header_bytes = f.read(length)
        if len(header_bytes) != length:
            raise ValueError("incomplete safetensors header")
    header = json.loads(header_bytes)
    if not isinstance(header, dict) or not isinstance(header.get("__metadata__", {}), dict):
        raise ValueError("invalid safetensors metadata")
    embedded = header.get("__metadata__", {})
    raw = embedded.get("refmod_meta", embedded.get("audio_refmod_meta"))
    if raw is None:
        raise ValueError("missing embedded refmod metadata")
    meta = json.loads(raw)
    if not isinstance(meta, dict):
        raise ValueError("invalid refmod metadata")
    members = meta.get("members") if meta.get("kind") == "bundle" else [meta]
    if not isinstance(members, list) or not members or not all(isinstance(m, dict) for m in members):
        raise ValueError("invalid refmod members")
    out = []
    for m in members:
        desc = m.get("description")
        if not desc:
            continue
        out.append((str(m.get("concept_type") or "generic"), str(desc)))
    return out


def refmod_members(directory: Path, refmods: list[RefmodRef], *, missing_ok: bool = False,
                   soft: bool = False) -> dict[str, list[tuple[str, str]]]:
    """Per-refmod member list of (concept_type, description).

    soft=True skips unreadable files (empty stubs); otherwise raises like the old hint reader.
    """
    out: dict[str, list[tuple[str, str]]] = {}
    for ref in refmods:
        if ref.strength <= 0:
            continue
        path = directory / f"{ref.name}.safetensors"
        if missing_ok and not path.is_file():
            continue
        try:
            members = _read_refmod_members(path)
        except (OSError, ValueError, TypeError, UnicodeError) as e:
            if soft:
                continue
            raise ValueError(f"Cannot read refmod hint for {ref.name}: {e}") from e
        if members:
            out[ref.name] = members
    return out


def subject_refmod_hints(members: dict[str, list[tuple[str, str]]]) -> dict[str, str]:
    """Identity/voice-style hints for the Comfy <Subject N> block (excludes pose_motion)."""
    hints = {}
    for name, parts in members.items():
        subject = [f"{ctype}: {desc}" for ctype, desc in parts if ctype not in MOTION_CONCEPT_TYPES]
        if subject:
            hints[name] = "; ".join(subject)
    return hints


def motion_refmod_texts(members: dict[str, list[tuple[str, str]]], refmods: list[RefmodRef]) -> list[tuple[str, str]]:
    """(label, description) for pose_motion members, in selection order."""
    texts = []
    for ref in refmods:
        for ctype, desc in members.get(ref.name, []):
            if ctype in MOTION_CONCEPT_TYPES:
                texts.append((refmod_label(ref.name), desc))
    return texts


def embed_motion_inline(prompt: str, motions: list[tuple[str, str]]) -> str:
    """Replace @motion mentions with their description; append any unused motion text."""
    text = prompt
    pending: list[str] = []
    for label, desc in motions:
        pattern = re.compile(rf"(^|\s)@{re.escape(label)}\b", re.ASCII | re.IGNORECASE)
        if pattern.search(text):
            text = pattern.sub(lambda m, d=desc: f"{m.group(1)}{d}", text)
        elif desc not in text:
            pending.append(desc)
    if pending:
        extra = " ".join(pending)
        text = f"{text} {extra}".strip() if text.strip() else extra
    return text


def replace_refmod_mentions(prompt: str, refmods: list[RefmodRef],
                            *, subject_names: set[str] | None = None) -> str:
    """Map @labels to <Subject N> for character RefMods. Motion refs are left for embed_motion_inline."""
    subjects = {}
    index = 0
    for ref in refmods:
        if subject_names is not None and ref.name not in subject_names:
            continue
        index += 1
        subjects.setdefault(refmod_label(ref.name).lower(), f"<Subject {index}>")
    return re.sub(r"(^|\s)@([\w-]+)", lambda m: m.group(1) + subjects.get(m.group(2).lower(), "@" + m.group(2)),
                  prompt, flags=re.ASCII)


def prompt_with_mentions(prompt: str, refmods: list[RefmodRef]) -> str:
    if replace_refmod_mentions(prompt, refmods) != prompt:
        return prompt
    tags = " ".join(f"@{refmod_label(r.name)}" for r in refmods)
    return f"{tags} {prompt}".strip() if tags else prompt


def refmod_hints(directory: Path, refmods: list[RefmodRef], *, missing_ok: bool = False) -> dict[str, str]:
    """Read the descriptions used by the ComfyUI refmod loader without loading tensors."""
    hints = {}
    for name, parts in refmod_members(directory, refmods, missing_ok=missing_ok).items():
        hints[name] = "; ".join(f"{ctype}: {desc}" for ctype, desc in parts)
    return hints


def members_from_inventory(inventory: list | None) -> dict[str, list[tuple[str, str]]]:
    """Build (concept_type, description) maps from render-info / capabilities RefmodInfo rows."""
    out: dict[str, list[tuple[str, str]]] = {}
    if not inventory:
        return out
    for item in inventory:
        name = getattr(item, "name", None) or (item.get("name") if isinstance(item, dict) else None)
        if not name:
            continue
        raw_members = getattr(item, "members", None)
        if raw_members is None and isinstance(item, dict):
            raw_members = item.get("members") or []
        parts = []
        for m in raw_members or []:
            if hasattr(m, "concept_type"):
                ctype, desc = m.concept_type or "generic", m.description or ""
            else:
                ctype, desc = m.get("concept_type") or "generic", m.get("description") or ""
            if desc:
                parts.append((str(ctype), str(desc)))
        if parts:
            out[name] = parts
    return out


def prepare_refmod_prompt(directory: Path, prompt: str, refmods: list[RefmodRef], *,
                          missing_ok: bool = False, require_meta: bool = False,
                          inventory: list | None = None,
                          ) -> tuple[str, dict[str, str], list[RefmodRef]]:
    """Expand mentions, fold pose_motion into the prompt, and return subject-only hints/refs for enhance.

    require_meta=True fails on corrupt local headers when inventory cannot supply the same ref.
    inventory (render-host RefmodInfo list) fills in concept_type/description for web-only setups.
    """
    members = (
        refmod_members(directory, refmods, missing_ok=missing_ok, soft=not require_meta)
        if refmods else {}
    )
    for name, parts in members_from_inventory(inventory).items():
        members.setdefault(name, parts)
    if require_meta:
        for ref in refmods:
            if ref.strength <= 0:
                continue
            if ref.name in members:
                continue
            path = directory / f"{ref.name}.safetensors"
            if missing_ok and not path.is_file():
                # Web-only with no inventory meta: skip hints; Comfy still loads the remote file.
                continue
            # Force the hard error path for a corrupt local file.
            refmod_members(directory, [ref], missing_ok=False, soft=False)
    subject_hints = subject_refmod_hints(members)
    motions = motion_refmod_texts(members, refmods)
    motion_only = {
        name for name, parts in members.items()
        if parts and all(ctype in MOTION_CONCEPT_TYPES for ctype, _ in parts)
    }
    subject_refs = [r for r in refmods if r.strength > 0 and r.name not in motion_only]
    text = replace_refmod_mentions(prompt, refmods, subject_names={r.name for r in subject_refs})
    text = embed_motion_inline(text, motions)
    return text, subject_hints, subject_refs


def _refmod_subjects(refmods: list[RefmodRef], hints: dict[str, str]) -> str:
    return "; ".join(
        f"<Subject {i}> is the reference character '{refmod_label(r.name)}'"
        + (f" ({hints[r.name]})" if r.name in hints else "")
        for i, r in enumerate(refmods, 1)
    )


def h3_user_message(prompt: str, mode: H3Mode, duration: float, refmods: list[RefmodRef], source_prompt: str | None,
                    hints: dict[str, str]) -> str:
    lines = [f"Mode: {mode.value}", f"Duration: {duration:g} seconds"]
    if refmods:
        lines.append(f"Reference characters: {_refmod_subjects(refmods, hints)}")
    if source_prompt:
        lines.append("The first-frame image was generated from this description (any edits applied to it afterwards are listed in "
                     f"order); stay consistent with the result: {source_prompt}")
    return "\n".join(lines) + f"\n\nUser request: {prompt}"


def image_ref_user_message(prompt: str, refmods: list[RefmodRef], hints: dict[str, str]) -> str:
    """Scene description for an image rendered with a character refmod."""
    if len(refmods) > 1:
        return (f"Reference characters: {_refmod_subjects(refmods, hints)}. Their references already define their faces, hair and bodies. "
                "Do not invent or describe those; write only the scene, poses, expressions, outfits, lighting and composition, "
                "using the corresponding <Subject N> labels to distinguish the characters. Use supplied descriptions as context, "
                f"not as visual text to repeat.\n\nUser request: {prompt}")
    names = ", ".join(f"'{refmod_label(ref.name)}'" + (f" ({hints[ref.name]})" if ref.name in hints else "")
                      for ref in refmods)
    return (f"A reference character {names} is supplied separately and already defines the face, hair and body. "
            "Do not invent or describe those; write only the scene, pose, expression, outfit, lighting and composition, "
            "referring to the character as she/he/they. Use any supplied description as context, not as visual text to repeat."
            f"\n\nUser request: {prompt}")


async def enhance(
    llm: LlmClient,
    *,
    kind: str,  # "image" | "video"
    user_message: str,
    seed: int,
    temperature: float,
    finalize: Callable[[str], str],
    on_delta: Callable[[int, str], None] | None = None,
    max_attempts: int = 2,
) -> EnhanceResult:
    system, sys_hash = system_prompt(kind)
    last_error = "no attempts"
    for attempt in range(max_attempts):
        attempt_seed = seed + attempt
        # Trailing cue steers the model to emit the prompt body instead of a short refusal.
        message = (f"{user_message}\n\nFull-length prompt:" if attempt == 0
                   else f"{user_message} prompt: ")
        chunks: list[str] = []
        async for chunk in llm.stream(system, message, attempt_seed, temperature):
            chunks.append(chunk)
            if on_delta:
                on_delta(attempt, chunk)
        try:
            return EnhanceResult(finalize("".join(chunks)), attempt + 1, attempt_seed, sys_hash)
        except EnhanceError as e:
            last_error = str(e)
    raise EnhanceError(f"LLM output invalid after {max_attempts} attempts: {last_error}")
