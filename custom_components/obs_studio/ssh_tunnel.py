"""SSH port-forwarding tunnel for OBS WebSocket access."""

from __future__ import annotations

import asyncio
import logging

import asyncssh
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .exceptions import OBSSSHError

_LOGGER = logging.getLogger(__name__)


def _build_known_hosts(known_hosts_content: str | None):
    """Return an asyncssh known_hosts value from user-supplied content.

    Returns None when the content is empty (skip host-key verification).
    """
    if not known_hosts_content or not known_hosts_content.strip():
        return None
    try:
        return asyncssh.import_known_hosts(known_hosts_content.strip())
    except Exception as err:
        raise OBSSSHError(f"Invalid known_hosts content: {err}") from err


def _build_client_keys(key_path: str | None, key_content: str | None) -> list:
    """Return client keys for asyncssh from either a path or inline content."""
    if key_content and key_content.strip():
        try:
            return [asyncssh.import_private_key(key_content.strip())]
        except Exception as err:
            raise OBSSSHError(f"Invalid SSH private key: {err}") from err
    if key_path and key_path.strip():
        return [key_path.strip()]
    return []


class OBSSSHTunnel:
    """Persistent SSH tunnel that forwards a remote OBS WebSocket port locally.

    Lifecycle:
        1. Call async_start() once to establish the SSH connection and begin
           forwarding. The local port assigned by the OS is available via the
           local_port property.
        2. Call async_ensure_alive() before each OBS request; it restarts the
           tunnel transparently if the SSH connection has dropped.
        3. Call async_stop() when the integration unloads.
    """

    def __init__(
        self,
        ssh_host: str,
        ssh_port: int,
        ssh_username: str,
        ssh_key_path: str | None,
        obs_remote_host: str,
        obs_remote_port: int,
        ssh_key_content: str | None = None,
        ssh_known_hosts: str | None = None,
    ) -> None:
        self._ssh_host = ssh_host
        self._ssh_port = ssh_port
        self._ssh_username = ssh_username
        self._ssh_key_path = ssh_key_path
        self._ssh_key_content = ssh_key_content
        self._ssh_known_hosts = ssh_known_hosts
        self._obs_remote_host = obs_remote_host
        self._obs_remote_port = obs_remote_port

        self._conn: asyncssh.SSHClientConnection | None = None
        self._listener: asyncssh.SSHListener | None = None

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    @property
    def local_port(self) -> int | None:
        """Return the local port the tunnel is listening on, or None."""
        if self._listener is None:
            return None
        try:
            return self._listener.get_port()
        except Exception:
            return None

    @property
    def is_alive(self) -> bool:
        """Return True when the SSH connection is up and forwarding."""
        return self._conn is not None and not self._conn.is_closed() and self._listener is not None

    async def async_start(self) -> int:
        """Connect within a bounded deadline, cleaning partial tunnels on cancellation."""
        try:
            async with asyncio.timeout(20):
                return await self._async_start()
        except TimeoutError as err:
            await self.async_stop()
            raise OBSSSHError("SSH tunnel connection timed out") from err
        except asyncio.CancelledError:
            await self.async_stop()
            raise

    async def _async_start(self) -> int:
        """Establish the SSH tunnel and return the assigned local port."""
        await self.async_stop()
        try:
            client_keys = _build_client_keys(self._ssh_key_path, self._ssh_key_content)
            known_hosts = _build_known_hosts(self._ssh_known_hosts)
            self._conn = await asyncssh.connect(
                self._ssh_host,
                port=self._ssh_port,
                username=self._ssh_username,
                client_keys=client_keys if client_keys else None,
                known_hosts=known_hosts,
            )
            self._listener = await self._conn.forward_local_port(
                "127.0.0.1",
                0,  # OS assigns an available port
                self._obs_remote_host,
                self._obs_remote_port,
            )
            port = self._listener.get_port()
            _LOGGER.debug(
                "SSH tunnel active: 127.0.0.1:%s → %s:%s (via %s)",
                port,
                self._obs_remote_host,
                self._obs_remote_port,
                self._ssh_host,
            )
            return port
        except OBSSSHError:
            await self.async_stop()
            raise
        except (asyncssh.Error, OSError, ValueError) as err:
            await self.async_stop()
            raise OBSSSHError(f"Failed to establish SSH tunnel to {self._ssh_host}: {err}") from err

    async def async_stop(self) -> None:
        """Tear down the SSH connection and tunnel."""
        if self._listener is not None:
            try:
                self._listener.close()
            except Exception:
                pass
            self._listener = None

        if self._conn is not None:
            try:
                self._conn.close()
                await asyncio.wait_for(self._conn.wait_closed(), timeout=5)
            except Exception:
                pass
            self._conn = None

    async def async_ensure_alive(self) -> int:
        """Restart the tunnel if the SSH connection has dropped.

        Returns the current local port (which may change after a restart).
        """
        if not self.is_alive:
            _LOGGER.info("SSH tunnel to %s is down – reconnecting…", self._ssh_host)
            return await self.async_start()
        return self.local_port  # type: ignore[return-value]


class SshHostTunnel:
    """Tunnel through a shared SSH Host device (the ssh_host integration).

    Same interface as OBSSSHTunnel. The SSH connection belongs to the SSH Host
    entry; this class only owns a managed port forward, which ssh_host reopens
    after a reconnect and lists in its forwards sensor. Nothing is imported
    from ssh_host, so OBS Studio also works without it.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        ssh_host_entry_id: str,
        obs_remote_host: str,
        obs_remote_port: int,
        owner: str = "OBS Studio",
    ) -> None:
        self._hass = hass
        self._entry_id = ssh_host_entry_id
        self._obs_remote_host = obs_remote_host
        self._obs_remote_port = obs_remote_port
        self._owner = owner
        self._forward = None
        self._host = None

    def _resolve(self):
        entry = self._hass.config_entries.async_get_entry(self._entry_id)
        if entry is None or entry.domain != "ssh_host":
            raise OBSSSHError("The selected SSH host no longer exists")
        if entry.state is not ConfigEntryState.LOADED:
            raise OBSSSHError(f"SSH host {entry.title} is not loaded")
        return entry.runtime_data

    def _current_host(self):
        try:
            return self._resolve()
        except OBSSSHError:
            return None

    @property
    def local_port(self) -> int | None:
        """Return the local port of the forward, or None."""
        return self._forward.port if self._forward is not None else None

    @property
    def is_alive(self) -> bool:
        """Return True while the forward is up on the current SSH host."""
        return (
            self._forward is not None
            and self._forward.is_active
            and self._host is self._current_host()
        )

    async def async_start(self) -> int:
        """Forward a local port through the SSH host."""
        await self.async_stop()
        host = self._resolve()
        try:
            async with asyncio.timeout(20):
                self._forward = await host.async_open_forward(
                    "local", self._obs_remote_host, self._obs_remote_port, owner=self._owner
                )
        except TimeoutError as err:
            raise OBSSSHError(f"SSH tunnel through {host.label} timed out") from err
        except HomeAssistantError as err:
            raise OBSSSHError(f"SSH tunnel through {host.label} failed: {err}") from err
        self._host = host
        _LOGGER.debug("SSH tunnel active: %s", self._forward.description)
        return self._forward.port

    async def async_stop(self) -> None:
        """Close the port forward; the shared connection stays open."""
        forward, self._forward = self._forward, None
        self._host = None
        if forward is not None:
            await forward.async_close()

    async def async_ensure_alive(self) -> int:
        """Reopen the forward when it is down; start over if the host was reloaded."""
        if self._forward is not None and self._host is self._current_host():
            try:
                return await self._forward.async_ensure()
            except HomeAssistantError as err:
                raise OBSSSHError(f"SSH tunnel through {self._host.label} failed: {err}") from err
        _LOGGER.info("SSH tunnel via SSH host is down – reconnecting…")
        return await self.async_start()


def build_tunnel(
    hass: HomeAssistant, data: dict, ws_host: str, ws_port: int, owner: str = "OBS Studio"
) -> OBSSSHTunnel | SshHostTunnel | None:
    """Return the tunnel configured in ``data``, or None for a direct connection."""
    from .const import (
        CONF_OBS_REMOTE_HOST,
        CONF_SSH_ENABLED,
        CONF_SSH_HOST,
        CONF_SSH_HOST_ENTRY,
        CONF_SSH_KEY_CONTENT,
        CONF_SSH_KEY_PATH,
        CONF_SSH_KNOWN_HOSTS,
        CONF_SSH_PORT,
        CONF_SSH_USERNAME,
        DEFAULT_OBS_REMOTE_HOST,
        DEFAULT_SSH_ENABLED,
        DEFAULT_SSH_KEY_PATH,
        DEFAULT_SSH_PORT,
        DEFAULT_SSH_USERNAME,
    )

    if not data.get(CONF_SSH_ENABLED, DEFAULT_SSH_ENABLED):
        return None
    remote_host = data.get(CONF_OBS_REMOTE_HOST, DEFAULT_OBS_REMOTE_HOST)
    if data.get(CONF_SSH_HOST_ENTRY):
        return SshHostTunnel(hass, data[CONF_SSH_HOST_ENTRY], remote_host, ws_port, owner)
    return OBSSSHTunnel(
        ssh_host=data.get(CONF_SSH_HOST) or ws_host,
        ssh_port=int(data.get(CONF_SSH_PORT, DEFAULT_SSH_PORT)),
        ssh_username=data.get(CONF_SSH_USERNAME, DEFAULT_SSH_USERNAME),
        ssh_key_path=data.get(CONF_SSH_KEY_PATH) or DEFAULT_SSH_KEY_PATH,
        ssh_key_content=data.get(CONF_SSH_KEY_CONTENT) or None,
        ssh_known_hosts=data.get(CONF_SSH_KNOWN_HOSTS) or None,
        obs_remote_host=remote_host,
        obs_remote_port=ws_port,
    )
