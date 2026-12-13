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


def finalize_image(text: str) -> str:
    text = _clean(text)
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
    IQ2 models often typo field names, and a near-miss prompt still renders better than a failed job."""
    text = _clean(text)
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


def refmod_label(name: str) -> str:
    return re.sub(r"_?refmod$", "", name, flags=re.IGNORECASE) or name


def replace_refmod_mentions(prompt: str, refmods: list[RefmodRef]) -> str:
    subjects = {}
    for i, ref in enumerate(refmods, 1):
        subjects.setdefault(refmod_label(ref.name).lower(), f"<Subject {i}>")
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
    for ref in refmods:
        if ref.strength <= 0:
            continue
        path = directory / f"{ref.name}.safetensors"
        if missing_ok and not path.is_file():
            continue
        try:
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
            parts = [f"{m.get('concept_type') or 'generic'}: {m['description']}"
                     for m in members if m.get("description")]
            if parts:
                hints[ref.name] = "; ".join(parts)
        except (OSError, ValueError, TypeError, UnicodeError) as e:
            raise ValueError(f"Cannot read refmod hint for {ref.name}: {e}") from e
    return hints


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
        # Same seed+offset alone often repeats a bad refusal; nudge the user text on retry.
        message = user_message if attempt == 0 else f"{user_message} prompt: "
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
