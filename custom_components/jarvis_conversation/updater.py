"""Self-update from public GitHub repo. No secrets in repo files."""
from __future__ import annotations
import json, logging, os, tempfile
from pathlib import Path
_LOGGER = logging.getLogger(__name__)
COMPONENT_FILES = ("__init__.py","classifier.py","config_flow.py","const.py","conversation.py","manifest.json","strings.json","updater.py")

def validate_files(files: dict[str, bytes]) -> list[str]:
    errors=[]
    for name in COMPONENT_FILES:
        data=files.get(name)
        if not data:
            errors.append(f"{name}: missing/empty"); continue
        try:
            text=data.decode("utf-8")
        except UnicodeDecodeError as e:
            errors.append(f"{name}: not utf-8 ({e})"); continue
        if name.endswith(".py"):
            try: compile(text, name, "exec")
            except SyntaxError as e: errors.append(f"{name}: syntax error {e}")
        elif name.endswith(".json"):
            try: json.loads(text)
            except json.JSONDecodeError as e: errors.append(f"{name}: bad json {e}")
    return errors

def manifest_version(data: bytes) -> str:
    return str(json.loads(data.decode("utf-8")).get("version",""))

async def async_update_files(hass, raw_base: str, force: bool=False) -> None:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    base=raw_base.rstrip("/")
    comp_dir=Path(__file__).parent
    async def fail(reason: str):
        _LOGGER.error("jarvis_conversation update failed: %s", reason)
        await hass.services.async_call("persistent_notification","create",
            {"title":"Jarvis update failed","message":reason}, blocking=False)
    if "REPLACE_ME" in base:
        await fail("GITHUB_RAW_BASE not configured yet."); return
    session=async_get_clientsession(hass)
    try:
        async with session.get(f"{base}/manifest.json", timeout=20) as r:
            if r.status!=200: await fail(f"manifest fetch HTTP {r.status}"); return
            remote_manifest=await r.read()
        remote_v=manifest_version(remote_manifest)
        local_v=manifest_version((comp_dir/"manifest.json").read_bytes())
        if remote_v==local_v and not force:
            _LOGGER.info("jarvis_conversation already at %s", local_v); return
        files={"manifest.json": remote_manifest}
        for name in COMPONENT_FILES:
            if name=="manifest.json": continue
            async with session.get(f"{base}/{name}", timeout=20) as r:
                if r.status!=200: await fail(f"{name} fetch HTTP {r.status}"); return
                files[name]=await r.read()
    except Exception as e:  # noqa: BLE001
        await fail(f"download error: {e}"); return
    errors=validate_files(files)
    if errors:
        await fail("validation: "+"; ".join(errors)); return
    # All validated: atomic write each file.
    for name,data in files.items():
        fd,tmp=tempfile.mkstemp(dir=comp_dir, prefix=f".{name}.", suffix=".tmp")
        try:
            with os.fdopen(fd,"wb") as f: f.write(data)
            os.replace(tmp, comp_dir/name)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    _LOGGER.info("jarvis_conversation updated %s -> %s, restarting", local_v, remote_v)
    await hass.services.async_call("homeassistant","restart",{},blocking=False)
