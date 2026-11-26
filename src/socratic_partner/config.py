"""Environment-based application configuration."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_VALID_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})


class ConfigurationError(ValueError):
    """Raised when deployment configuration is missing or unsafe."""


@dataclass(frozen=True, slots=True)
class Settings:
    discord_channel_id: int
    discord_allowed_user_id: int
    hub_url: str
    hub_token: str
    callback_host: str
    callback_port: int
    callback_url: str
    avatar_url: str | None
    test_mode: bool
    test_controls_enabled: bool
    log_level: str
    database_path: Path
    test_database_path: Path
    default_interval_seconds: int
    pi_executable: str
    pi_session_directory: Path
    pi_model: str | None
    pi_timeout_seconds: int
    automatic_scheduler_enabled: bool
    database_url: str = "sqlite:///data/socratic_partner.sqlite3"
    test_database_url: str = "sqlite:///data/socratic_partner.test.sqlite3"
    personal_context_url: str | None = None
    personal_context_token: str | None = None
    decisions_forum_channel_id: int | None = None
    reviews_forum_channel_id: int | None = None
    decisions_loop_enabled: bool = False
    reviews_loop_enabled: bool = False
    reviews_timezone: str = "America/Chicago"
    lab_channel_id: int | None = None
    lab_forum_channel_id: int | None = None

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
        *,
        env_file: Path | str | None = ".env",
    ) -> Settings:
        if environment is None:
            if env_file is not None:
                load_dotenv(dotenv_path=env_file, override=False)
            environment = os.environ

        channel_id = _required_positive_int(environment, "DISCORD_CHANNEL_ID")
        user_id = _required_positive_int(environment, "DISCORD_ALLOWED_USER_ID")
        hub_url = environment.get("SOCRATIC_PARTNER_HUB_URL", "http://localhost:8100").strip()
        hub_token = _required_text(environment, "SOCRATIC_PARTNER_HUB_TOKEN")
        callback_host = environment.get(
            "SOCRATIC_PARTNER_CALLBACK_HOST", "127.0.0.1"
        ).strip()
        callback_port = _positive_int_with_default(
            environment, "SOCRATIC_PARTNER_CALLBACK_PORT", default=9100
        )
        callback_url = environment.get("SOCRATIC_PARTNER_CALLBACK_URL", "").strip()
        if not callback_url:
            callback_url = f"http://localhost:{callback_port}/discord"
        avatar_url = environment.get("SOCRATIC_PARTNER_AVATAR_URL", "").strip() or None
        test_mode = _parse_bool(environment.get("SOCRATIC_PARTNER_TEST_MODE", "true"))
        test_controls_enabled = _parse_bool(
            environment.get("SOCRATIC_PARTNER_TEST_CONTROLS_ENABLED", "false")
        )
        log_level = environment.get("SOCRATIC_PARTNER_LOG_LEVEL", "INFO").strip().upper()
        database_path_value = environment.get(
            "SOCRATIC_PARTNER_DATABASE_PATH", "data/socratic_partner.sqlite3"
        ).strip()
        database_path = Path(database_path_value)
        database_url = environment.get(
            "SOCRATIC_PARTNER_DATABASE_URL", f"sqlite:///{database_path.as_posix()}"
        ).strip()
        test_database_path = Path(
            environment.get(
                "SOCRATIC_PARTNER_TEST_DATABASE_PATH",
                "data/socratic_partner.test.sqlite3",
            ).strip()
        )
        test_database_url = environment.get(
            "SOCRATIC_PARTNER_TEST_DATABASE_URL",
            f"sqlite:///{test_database_path.as_posix()}",
        ).strip()
        default_interval_hours = _positive_int_with_default(
            environment, "SOCRATIC_PARTNER_DEFAULT_INTERVAL_HOURS", default=24
        )
        pi_executable = environment.get("SOCRATIC_PARTNER_PI_EXECUTABLE", "pi").strip()
        pi_session_directory_value = environment.get(
            "SOCRATIC_PARTNER_PI_SESSION_DIRECTORY", "data/pi-sessions"
        ).strip()
        pi_model = environment.get("SOCRATIC_PARTNER_PI_MODEL", "").strip() or None
        pi_timeout_seconds = _positive_int_with_default(
            environment, "SOCRATIC_PARTNER_PI_TIMEOUT_SECONDS", default=120
        )
        automatic_scheduler_enabled = _parse_bool(
            environment.get("SOCRATIC_PARTNER_AUTOMATIC_SCHEDULER_ENABLED", "false")
        )
        personal_context_url = (
            environment.get("SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL", "").strip() or None
        )
        personal_context_token = (
            environment.get("SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN", "").strip()
            or None
        )
        decisions_forum_channel_id = _optional_positive_int(
            environment, "SOCRATIC_PARTNER_DECISIONS_FORUM_CHANNEL_ID"
        )
        reviews_forum_channel_id = _optional_positive_int(
            environment, "SOCRATIC_PARTNER_REVIEWS_FORUM_CHANNEL_ID"
        )
        decisions_loop_enabled = _parse_bool(
            environment.get("SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED", "false")
        )
        reviews_loop_enabled = _parse_bool(
            environment.get("SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED", "false")
        )
        reviews_timezone = (
            environment.get("SOCRATIC_PARTNER_REVIEWS_TIMEZONE", "America/Chicago")
            .strip()
            or "America/Chicago"
        )
        lab_channel_id = _optional_positive_int(
            environment, "SOCRATIC_PARTNER_LAB_CHANNEL_ID"
        )
        lab_forum_channel_id = _optional_positive_int(
            environment, "SOCRATIC_PARTNER_LAB_FORUM_CHANNEL_ID"
        )

        if not test_mode:
            raise ConfigurationError(
                "The first development increment requires SOCRATIC_PARTNER_TEST_MODE=true."
            )
        if log_level not in _VALID_LOG_LEVELS:
            raise ConfigurationError(
                f"SOCRATIC_PARTNER_LOG_LEVEL must be one of {sorted(_VALID_LOG_LEVELS)}."
            )
        if not database_path_value:
            raise ConfigurationError("SOCRATIC_PARTNER_DATABASE_PATH cannot be empty.")
        if not database_url:
            raise ConfigurationError("SOCRATIC_PARTNER_DATABASE_URL cannot be empty.")
        if not test_database_url:
            raise ConfigurationError("SOCRATIC_PARTNER_TEST_DATABASE_URL cannot be empty.")
        if test_database_url == database_url:
            raise ConfigurationError(
                "SOCRATIC_PARTNER_TEST_DATABASE_URL must differ from "
                "SOCRATIC_PARTNER_DATABASE_URL; the test store exists to isolate "
                "test data from live data."
            )
        if not pi_executable:
            raise ConfigurationError("SOCRATIC_PARTNER_PI_EXECUTABLE cannot be empty.")
        if not pi_session_directory_value:
            raise ConfigurationError("SOCRATIC_PARTNER_PI_SESSION_DIRECTORY cannot be empty.")
        if bool(personal_context_url) != bool(personal_context_token):
            raise ConfigurationError(
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL and "
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN must either both be set "
                "or both be unset."
            )
        try:
            ZoneInfo(reviews_timezone)
        except ZoneInfoNotFoundError as exc:
            raise ConfigurationError(
                f"SOCRATIC_PARTNER_REVIEWS_TIMEZONE is not a valid IANA timezone: "
                f"{reviews_timezone!r}."
            ) from exc
        if decisions_loop_enabled and not personal_context_url:
            raise ConfigurationError(
                "SOCRATIC_PARTNER_DECISIONS_LOOP_ENABLED requires "
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL and "
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN."
            )
        if reviews_loop_enabled and (
            not personal_context_url or reviews_forum_channel_id is None
        ):
            raise ConfigurationError(
                "SOCRATIC_PARTNER_REVIEWS_LOOP_ENABLED requires "
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_URL, "
                "SOCRATIC_PARTNER_PERSONAL_CONTEXT_TOKEN, and "
                "SOCRATIC_PARTNER_REVIEWS_FORUM_CHANNEL_ID."
            )

        return cls(
            discord_channel_id=channel_id,
            discord_allowed_user_id=user_id,
            hub_url=hub_url,
            hub_token=hub_token,
            callback_host=callback_host,
            callback_port=callback_port,
            callback_url=callback_url,
            avatar_url=avatar_url,
            test_mode=test_mode,
            test_controls_enabled=test_controls_enabled,
            log_level=log_level,
            database_path=database_path,
            test_database_path=test_database_path,
            database_url=database_url,
            test_database_url=test_database_url,
            default_interval_seconds=default_interval_hours * 60 * 60,
            pi_executable=pi_executable,
            pi_session_directory=Path(pi_session_directory_value),
            pi_model=pi_model,
            pi_timeout_seconds=pi_timeout_seconds,
            automatic_scheduler_enabled=automatic_scheduler_enabled,
            personal_context_url=personal_context_url,
            personal_context_token=personal_context_token,
            decisions_forum_channel_id=decisions_forum_channel_id,
            reviews_forum_channel_id=reviews_forum_channel_id,
            decisions_loop_enabled=decisions_loop_enabled,
            reviews_loop_enabled=reviews_loop_enabled,
            reviews_timezone=reviews_timezone,
            lab_channel_id=lab_channel_id,
            lab_forum_channel_id=lab_forum_channel_id,
        )


def _required_text(environment: Mapping[str, str], name: str) -> str:
    value = environment.get(name, "").strip()
    if not value:
        raise ConfigurationError(f"{name} is required.")
    return value


def _required_positive_int(environment: Mapping[str, str], name: str) -> int:
    raw_value = _required_text(environment, name)
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer.") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be positive.")
    return value


def _positive_int_with_default(
    environment: Mapping[str, str], name: str, *, default: int
) -> int:
    raw_value = environment.get(name)
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer.") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be positive.")
    return value


def _optional_positive_int(environment: Mapping[str, str], name: str) -> int | None:
    raw_value = environment.get(name)
    if raw_value is None or not raw_value.strip():
        return None
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ConfigurationError(f"{name} must be an integer.") from exc
    if value <= 0:
        raise ConfigurationError(f"{name} must be positive.")
    return value


def _parse_bool(raw_value: str) -> bool:
    return raw_value.strip().lower() in _TRUE_VALUES
