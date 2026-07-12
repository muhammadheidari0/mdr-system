from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redaction import redact_secrets
from app.db.models import ArchiveFile, SettingsAuditLog, SettingsKV
from app.services.storage import StorageManager
from app.services.storage_policy import (
    DEFAULT_STORAGE_INTEGRATIONS,
    DEFAULT_STORAGE_POLICY,
    get_storage_integrations,
    get_storage_policy,
    resolve_primary_storage_provider,
    set_storage_integrations,
    set_storage_policy,
)
from app.services.storage_sync import resolve_nextcloud_runtime, resolve_openproject_runtime

STORAGE_PATH_MDR_KEY = "mdr_storage_path"
STORAGE_PATH_CORRESPONDENCE_KEY = "correspondence_storage_path"
STORAGE_PATH_SITE_LOG_KEY = "site_log_storage_path"
DEFAULT_MDR_STORAGE_PATH = "./files/technical"
DEFAULT_CORRESPONDENCE_STORAGE_PATH = "./files/correspondence"


def _norm(value: Any) -> str:
    return str(value or "").strip()


def _safe_json_dump(payload: Any) -> str:
    return json.dumps(redact_secrets(payload), ensure_ascii=False, default=str)


def _audit_log(
    db: Session,
    *,
    actor: Any,
    action: str,
    target_type: str,
    target_key: str | None,
    before: Any,
    after: Any,
) -> None:
    db.add(
        SettingsAuditLog(
            action=action,
            target_type=target_type,
            target_key=_norm(target_key) or None,
            actor_user_id=getattr(actor, "id", None),
            actor_email=getattr(actor, "email", None),
            actor_name=getattr(actor, "full_name", None),
            before_json=_safe_json_dump(before),
            after_json=_safe_json_dump(after),
            created_at=datetime.utcnow(),
        )
    )


def _kv_set(db: Session, key: str, value: str) -> None:
    row = db.query(SettingsKV).filter(SettingsKV.key == key).first()
    if row:
        row.value = value
        row.updated_at = datetime.utcnow()
        return
    db.add(SettingsKV(key=key, value=value, updated_at=datetime.utcnow()))


def _kv_get_value(db: Session, key: str, default: str = "") -> str:
    row = db.query(SettingsKV).filter(SettingsKV.key == key).first()
    if not row:
        return default
    value = _norm(row.value)
    return value if value else default


def _storage_integrations_openproject_token_source(integrations: dict[str, Any]) -> str:
    openproject = dict((integrations or {}).get("openproject") or {})
    env_token = _norm(settings.OPENPROJECT_API_TOKEN)
    settings_token = _norm(openproject.get("api_token"))
    if env_token:
        return "env"
    if settings_token:
        return "settings"
    return "none"


def _storage_integrations_nextcloud_credential_source(integrations: dict[str, Any]) -> str:
    nextcloud = dict((integrations or {}).get("nextcloud") or {})
    env_username = _norm(settings.NEXTCLOUD_USERNAME)
    env_password = _norm(settings.NEXTCLOUD_APP_PASSWORD)
    settings_username = _norm(nextcloud.get("username"))
    settings_password = _norm(nextcloud.get("app_password"))
    if env_username and env_password:
        return "env"
    if settings_username and settings_password:
        return "settings"
    return "none"


def _path_under_storage_root(path_value: str, root_value: str) -> bool:
    raw_path = _norm(path_value)
    raw_root = _norm(root_value)
    if not raw_path or not raw_root:
        return False
    return StorageManager._path_is_under_root_value(raw_path, raw_root)


def _path_under_nextcloud_root(path_value: str, root_value: str) -> bool:
    raw_path = _norm(path_value)
    raw_root = _norm(root_value)
    if not raw_path or not raw_root:
        return False
    return StorageManager._is_under_remote_root(raw_path, raw_root)


def storage_primary_runtime_payload(
    db: Session | None,
    integrations: dict[str, Any],
) -> dict[str, Any]:
    selected_provider = resolve_primary_storage_provider(integrations)
    nextcloud_runtime = resolve_nextcloud_runtime(integrations)
    mode = _norm(nextcloud_runtime.get("mode")).lower() or "mount"
    mount_root = _norm(nextcloud_runtime.get("local_mount_root_effective"))
    root_path = _norm(nextcloud_runtime.get("root_path")) or "/"
    nextcloud_ready = bool(
        nextcloud_runtime.get("enabled")
        and _norm(nextcloud_runtime.get("base_url"))
        and _norm(nextcloud_runtime.get("username"))
        and _norm(nextcloud_runtime.get("app_password"))
        and (root_path if mode == "webdav" else mount_root)
    )
    mdr_path = _kv_get_value(db, STORAGE_PATH_MDR_KEY, DEFAULT_MDR_STORAGE_PATH) if db else ""
    corr_path = (
        _kv_get_value(db, STORAGE_PATH_CORRESPONDENCE_KEY, DEFAULT_CORRESPONDENCE_STORAGE_PATH)
        if db
        else ""
    )
    if mode == "webdav":
        mdr_on_target = bool(db and root_path and _path_under_nextcloud_root(mdr_path, root_path))
        corr_on_target = bool(db and root_path and _path_under_nextcloud_root(corr_path, root_path))
    else:
        mdr_on_target = bool(db and mount_root and _path_under_storage_root(mdr_path, mount_root))
        corr_on_target = bool(db and mount_root and _path_under_storage_root(corr_path, mount_root))

    effective_provider = "local"
    status = "local_active"
    status_message = "Primary storage is local filesystem / UNC path."
    if selected_provider == "nextcloud":
        if nextcloud_ready and mdr_on_target and corr_on_target:
            effective_provider = "nextcloud"
            status = "ready"
            status_message = (
                "Primary storage is Nextcloud via direct WebDAV API."
                if mode == "webdav"
                else "Primary storage is Nextcloud via mounted local/UNC path."
            )
        elif not nextcloud_ready:
            status = "misconfigured"
            status_message = (
                "Nextcloud primary storage needs enabled integration, credentials, and Root Path in WebDAV mode."
                if mode == "webdav"
                else "Nextcloud primary storage needs enabled integration, credentials, and Local Mount Root."
            )
        else:
            status = "paths_pending"
            status_message = (
                "Move MDR and Correspondence paths under the Nextcloud Root Path to activate WebDAV primary storage."
                if mode == "webdav"
                else "Move MDR and Correspondence paths under the Nextcloud Local Mount Root to activate primary storage."
            )

    return {
        "provider": selected_provider,
        "effective_provider": effective_provider,
        "status": status,
        "status_message": status_message,
        "nextcloud_mode": mode,
        "nextcloud_ready": nextcloud_ready,
        "nextcloud_root_path": root_path,
        "local_mount_root_effective": mount_root,
        "local_mount_root_source": str(nextcloud_runtime.get("local_mount_root_source") or "none"),
        "mdr_path_under_mount": mdr_on_target if mode != "webdav" else False,
        "correspondence_path_under_mount": corr_on_target if mode != "webdav" else False,
        "mdr_path_under_root": mdr_on_target if mode == "webdav" else False,
        "correspondence_path_under_root": corr_on_target if mode == "webdav" else False,
    }


def masked_storage_integrations_payload(
    integrations: dict[str, Any],
    db: Session | None = None,
) -> dict[str, Any]:
    masked = dict(integrations or {})
    masked["primary"] = storage_primary_runtime_payload(db, integrations)

    openproject = dict(masked.get("openproject", {}))
    if not _norm(openproject.get("default_work_package_id")):
        openproject["default_work_package_id"] = _norm(openproject.get("default_project_id"))
    openproject.pop("default_project_id", None)
    runtime = resolve_openproject_runtime(integrations)
    token_source = _storage_integrations_openproject_token_source(integrations)
    openproject["token_source"] = token_source
    openproject["api_token_configured"] = token_source in {"env", "settings"}
    openproject["skip_ssl_verify"] = bool(runtime.get("skip_ssl_verify_effective"))
    openproject["ssl_source"] = str(runtime.get("ssl_source") or "env_default")
    openproject["ssl_force_active"] = bool(runtime.get("ssl_force_active"))
    openproject.pop("api_token", None)
    masked["openproject"] = openproject

    gdrive = dict(masked.get("google_drive", {}))
    oauth_client_id = _norm(gdrive.get("oauth_client_id"))
    oauth_client_secret = _norm(gdrive.get("oauth_client_secret"))
    oauth_refresh_token = _norm(gdrive.get("oauth_refresh_token"))
    gdrive["oauth_configured"] = bool(oauth_client_id and oauth_client_secret and oauth_refresh_token)
    if _norm(settings.GDRIVE_SERVICE_ACCOUNT_JSON):
        gdrive["service_account_configured"] = True
    gdrive.pop("oauth_client_secret", None)
    gdrive.pop("oauth_refresh_token", None)
    masked["google_drive"] = gdrive

    mirror = dict(masked.get("mirror") or {})
    provider = _norm(mirror.get("provider")).lower()
    if provider not in {"none", "google_drive", "nextcloud"}:
        provider = "none"
    mirror["provider"] = provider
    masked["mirror"] = mirror

    nextcloud = dict(masked.get("nextcloud") or {})
    nextcloud_runtime = resolve_nextcloud_runtime(integrations)
    credential_source = _storage_integrations_nextcloud_credential_source(integrations)
    nextcloud["credential_source"] = credential_source
    nextcloud["credentials_configured"] = credential_source in {"env", "settings"}
    nextcloud["skip_ssl_verify"] = bool(nextcloud_runtime.get("skip_ssl_verify_effective"))
    nextcloud["ssl_source"] = str(nextcloud_runtime.get("ssl_source") or "env_default")
    nextcloud["ssl_force_active"] = bool(nextcloud_runtime.get("ssl_force_active"))
    nextcloud["local_mount_root"] = str(nextcloud_runtime.get("local_mount_root_effective") or "")
    nextcloud["local_mount_root_source"] = str(nextcloud_runtime.get("local_mount_root_source") or "none")
    nextcloud["local_mount_root_configured"] = bool(nextcloud_runtime.get("local_mount_root_configured"))
    nextcloud["public_share_password_configured"] = bool(
        _norm((integrations.get("nextcloud") or {}).get("public_share_password"))
    )
    nextcloud["public_share_password_required"] = bool(
        (integrations.get("nextcloud") or {}).get("public_share_password_required", True)
    )
    nextcloud.pop("app_password", None)
    nextcloud.pop("public_share_password", None)
    masked["nextcloud"] = nextcloud

    return redact_secrets(masked)


def get_storage_paths_settings(db: Session) -> dict[str, Any]:
    correspondence_path = _kv_get_value(
        db,
        STORAGE_PATH_CORRESPONDENCE_KEY,
        DEFAULT_CORRESPONDENCE_STORAGE_PATH,
    )
    site_log_path = _kv_get_value(db, STORAGE_PATH_SITE_LOG_KEY, "")
    return {
        "ok": True,
        "mdr_storage_path": _kv_get_value(db, STORAGE_PATH_MDR_KEY, DEFAULT_MDR_STORAGE_PATH),
        "correspondence_storage_path": correspondence_path,
        "site_log_storage_path": site_log_path,
        "site_log_storage_path_effective": site_log_path or correspondence_path,
    }


def save_storage_paths_settings(
    db: Session,
    payload: dict[str, Any],
    *,
    actor: Any,
) -> dict[str, Any]:
    mdr_storage_path = _norm(payload.get("mdr_storage_path"))
    correspondence_storage_path = _norm(payload.get("correspondence_storage_path"))
    site_log_present = "site_log_storage_path" in payload
    site_log_storage_path = _norm(payload.get("site_log_storage_path"))
    before_site_log = _kv_get_value(db, STORAGE_PATH_SITE_LOG_KEY, "")
    integrations = get_storage_integrations(db)
    primary_provider = resolve_primary_storage_provider(integrations)
    nextcloud_runtime = resolve_nextcloud_runtime(integrations)
    use_nextcloud_webdav = primary_provider == "nextcloud" and bool(nextcloud_runtime.get("mode_is_webdav"))
    remote_root = _norm(nextcloud_runtime.get("root_path")) or "/"
    errors: list[dict[str, str]] = []
    normalized_mdr, mdr_errors = StorageManager.validate_storage_path(
        mdr_storage_path,
        field="mdr_storage_path",
        network_username=payload.get("network_username"),
        network_password=payload.get("network_password"),
        allow_remote_webdav_path=use_nextcloud_webdav,
        remote_root_value=remote_root if use_nextcloud_webdav else None,
    )
    normalized_corr, corr_errors = StorageManager.validate_storage_path(
        correspondence_storage_path,
        field="correspondence_storage_path",
        network_username=payload.get("network_username"),
        network_password=payload.get("network_password"),
        allow_remote_webdav_path=use_nextcloud_webdav,
        remote_root_value=remote_root if use_nextcloud_webdav else None,
    )
    errors.extend(mdr_errors)
    errors.extend(corr_errors)
    normalized_site_log = before_site_log if not site_log_present else ""
    if site_log_present and site_log_storage_path:
        normalized_site_log, site_log_errors = StorageManager.validate_storage_path(
            site_log_storage_path,
            field="site_log_storage_path",
            network_username=payload.get("network_username"),
            network_password=payload.get("network_password"),
            allow_remote_webdav_path=use_nextcloud_webdav,
            remote_root_value=remote_root if use_nextcloud_webdav else None,
        )
        errors.extend(site_log_errors)
    if errors:
        raise HTTPException(status_code=422, detail=errors)

    before = {
        "mdr_storage_path": _kv_get_value(db, STORAGE_PATH_MDR_KEY, DEFAULT_MDR_STORAGE_PATH),
        "correspondence_storage_path": _kv_get_value(
            db,
            STORAGE_PATH_CORRESPONDENCE_KEY,
            DEFAULT_CORRESPONDENCE_STORAGE_PATH,
        ),
        "site_log_storage_path": before_site_log,
    }
    after = {
        "mdr_storage_path": normalized_mdr,
        "correspondence_storage_path": normalized_corr,
        "site_log_storage_path": normalized_site_log,
        "site_log_storage_path_effective": normalized_site_log or normalized_corr,
    }

    _kv_set(db, STORAGE_PATH_MDR_KEY, normalized_mdr)
    _kv_set(db, STORAGE_PATH_CORRESPONDENCE_KEY, normalized_corr)
    if site_log_present:
        _kv_set(db, STORAGE_PATH_SITE_LOG_KEY, normalized_site_log)
    _audit_log(
        db,
        actor=actor,
        action="storage_paths.update",
        target_type="storage_paths",
        target_key=None,
        before=before,
        after=after,
    )
    db.commit()
    return {"ok": True, "message": "Storage paths updated", **after}


def get_storage_policy_settings(db: Session) -> dict[str, Any]:
    return {
        "ok": True,
        "policy": get_storage_policy(db),
        "defaults": DEFAULT_STORAGE_POLICY,
    }


def save_storage_policy_settings(
    db: Session,
    payload: dict[str, Any],
    *,
    actor: Any,
) -> dict[str, Any]:
    before = get_storage_policy(db)
    merged = dict(before)
    merged.update(payload)
    policy = set_storage_policy(db, merged)
    _audit_log(
        db,
        actor=actor,
        action="storage_policy.update",
        target_type="storage_policy",
        target_key=None,
        before=before,
        after=policy,
    )
    db.commit()
    return {"ok": True, "policy": policy}


def get_storage_integrations_settings(db: Session) -> dict[str, Any]:
    integrations = get_storage_integrations(db)
    return {
        "ok": True,
        "integrations": masked_storage_integrations_payload(integrations, db),
        "defaults": DEFAULT_STORAGE_INTEGRATIONS,
    }


def save_storage_integrations_settings(
    db: Session,
    payload: dict[str, Any],
    *,
    actor: Any,
) -> dict[str, Any]:
    before = get_storage_integrations(db)
    incoming = dict(payload or {})

    gdrive_incoming = incoming.get("google_drive")
    if isinstance(gdrive_incoming, dict):
        before_google = dict(before.get("google_drive") or {})
        if "oauth_client_secret" in gdrive_incoming and not _norm(gdrive_incoming.get("oauth_client_secret")):
            gdrive_incoming["oauth_client_secret"] = _norm(before_google.get("oauth_client_secret"))
        if "oauth_refresh_token" in gdrive_incoming and not _norm(gdrive_incoming.get("oauth_refresh_token")):
            gdrive_incoming["oauth_refresh_token"] = _norm(before_google.get("oauth_refresh_token"))

    openproject_incoming = incoming.get("openproject")
    if isinstance(openproject_incoming, dict):
        raw_default_wp = _norm(
            openproject_incoming.get("default_work_package_id")
            or openproject_incoming.get("default_project_id")
        )
        openproject_incoming["default_work_package_id"] = raw_default_wp
        openproject_incoming.pop("default_project_id", None)
        if "api_token" in openproject_incoming and not _norm(openproject_incoming.get("api_token")):
            openproject_incoming["api_token"] = _norm((before.get("openproject") or {}).get("api_token"))

    nextcloud_incoming = incoming.get("nextcloud")
    if isinstance(nextcloud_incoming, dict):
        if "app_password" in nextcloud_incoming and not _norm(nextcloud_incoming.get("app_password")):
            nextcloud_incoming["app_password"] = _norm((before.get("nextcloud") or {}).get("app_password"))
        if "public_share_password" in nextcloud_incoming and not _norm(
            nextcloud_incoming.get("public_share_password")
        ):
            nextcloud_incoming["public_share_password"] = _norm(
                (before.get("nextcloud") or {}).get("public_share_password")
            )

        if "root_path" in nextcloud_incoming:
            old_root = _norm((before.get("nextcloud") or {}).get("root_path"))
            new_root = _norm(nextcloud_incoming.get("root_path"))

            if old_root and new_root and old_root != new_root:
                webdav_count = (
                    db.query(ArchiveFile)
                    .filter(ArchiveFile.stored_path.like("webdav://%"))
                    .count()
                )

                if webdav_count > 0:
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"Cannot change Nextcloud Root Path from '{old_root}' to '{new_root}' "
                            f"because {webdav_count} WebDAV file(s) exist in the database. "
                            "Changing the root path will break access to existing files. "
                            "If you must change it, you need to: "
                            "1) Backup your database, "
                            "2) Run a migration script to update stored_path for all WebDAV files, "
                            "3) Move files on Nextcloud to match the new structure."
                        ),
                    )

    merged = dict(before)
    for key in ("primary", "mirror", "google_drive", "openproject", "nextcloud", "local_cache"):
        if isinstance(incoming.get(key), dict):
            current = dict(merged.get(key) or {})
            current.update(incoming.get(key) or {})
            merged[key] = current

    primary_status = storage_primary_runtime_payload(db, merged)
    if (
        str(primary_status.get("effective_provider") or "") == "nextcloud"
        and _norm(((merged.get("mirror") or {}).get("provider"))).lower() == "nextcloud"
    ):
        raise HTTPException(
            status_code=400,
            detail="Nextcloud mirror cannot be enabled when Nextcloud is already the effective primary storage.",
        )

    integrations = set_storage_integrations(db, merged)
    masked = masked_storage_integrations_payload(integrations, db)
    _audit_log(
        db,
        actor=actor,
        action="storage_integrations.update",
        target_type="storage_integrations",
        target_key=None,
        before=before,
        after=masked,
    )
    db.commit()
    return {"ok": True, "integrations": masked}


def clear_storage_openproject_token_settings(db: Session, *, actor: Any) -> dict[str, Any]:
    before = get_storage_integrations(db)
    merged = dict(before)
    openproject = dict(merged.get("openproject") or {})
    openproject["api_token"] = ""
    merged["openproject"] = openproject
    integrations = set_storage_integrations(db, merged)
    masked = masked_storage_integrations_payload(integrations, db)
    _audit_log(
        db,
        actor=actor,
        action="storage_integrations.openproject.clear_token",
        target_type="storage_integrations",
        target_key="openproject",
        before=before,
        after=masked,
    )
    db.commit()
    return {"ok": True, "integrations": masked}
